"""Completed student conversations connect to real review queues and SQL feedback."""

import pytest
from sqlalchemy import select

from src.main import CONVERSATION_REVIEW_FACTORY_NAME
from src.storage.sql_metrics import FeedbackModel
from tests.drivers.application import build_duck, start_conversation, wait_for_completion, wait_for_turn
from tests.drivers.quest import run_in_workflow

pytestmark = pytest.mark.anyio


@pytest.fixture
def review_duck(test_app):
    test_app.config["ducks"]["review"] = {
        "duck-factory": CONVERSATION_REVIEW_FACTORY_NAME,
        "settings": {"target_channel_ids": [10]},
    }
    test_app.channel_configs[20] = {"channel_id": 20, "timeout": 0.5}
    return build_duck(test_app, "review", channel_id=20)


@pytest.mark.parametrize("emoji, explanation, score", [
    ("5️⃣", "Helpful explanation", 5), ("3️⃣", "-", 3), ("⏭️", None, "nan"),
])
async def test_completed_conversation_can_be_reviewed(
    test_app, standard_duck, review_duck, emoji, explanation, score,
):
    student = await start_conversation(test_app, standard_duck)
    await wait_for_completion(test_app, student)
    review = await start_conversation(test_app, review_duck, channel_id=20, author_id=4, ready_queue="feedback")
    prompt = next(
        event for event in test_app.messages.events
        if event.get("text", "").startswith("Student conversation:")
    )
    assert f"/1/{student.context.thread_id}/{student.context.conversation_id}" in prompt["text"]
    assert test_app.feedback.get_length(10) == 0
    cursor = len(test_app.messages.events)
    await test_app.router.route_reaction(emoji, prompt["id"], 4)
    if explanation is not None:
        await wait_for_turn(test_app, review.workflow_id, after_event=cursor, channel_id=review.context.thread_id)
        await test_app.router.route_message(test_app.message(review.context.thread_id, explanation, author_id=4))
    await wait_for_completion(test_app, review)
    row, = test_app.session.scalars(select(FeedbackModel)).all()
    assert (row.conversation_id, row.user_id, row.reviewer_role_id) == (student.context.conversation_id, 3, 4)
    assert (row.workflow_type, row.parent_channel_id) == (standard_duck.name, 10)
    assert str(row.feedback_score) == str(score)
    assert row.written_feedback == (explanation or "-")
    assert test_app.feedback.get_length(10) == 0
    assert not test_app.manager.has_workflow(str(prompt["id"]))
    assert any(event.get("text") == "No more conversations to review." for event in test_app.messages.events)


async def test_rating_timeout_requeues_the_student_conversation(test_app, standard_duck, review_duck):
    student = await start_conversation(test_app, standard_duck)
    await wait_for_completion(test_app, student)
    test_app.channel_configs[20]["timeout"] = 0.1
    review = await start_conversation(test_app, review_duck, channel_id=20, author_id=4, ready_queue="feedback")
    await wait_for_completion(test_app, review)
    data = await test_app.feedback.get_conversation(10)
    assert data["conversation_id"] == student.context.conversation_id
    assert data["user_id"] == 3
    assert test_app.session.scalars(select(FeedbackModel)).all() == []
    assert any(event.get("emoji") == "❌" for event in test_app.messages.events)
    assert any(event.get("text") == "*This conversation has timed out.*" for event in test_app.messages.events)


@pytest.mark.parametrize("location", ["thread", "opener", "missing-id"])
async def test_review_links_and_records_support_older_identifiers(test_app, review_duck, location):
    data = dict(
        duck_type="standard", guild_id=1, parent_channel_id=10, user_id=3,
        conversation_thread_id=50, conversation_id=100,
        conversation_id_is_thread_message=location == "thread",
    )
    if location == "missing-id":
        del data["conversation_id"]
    await run_in_workflow(review_duck._send_review_prompt, 60, data)
    text = test_app.messages.events[-1]["text"]
    expected = {"thread": "/1/50/100", "opener": "/1/10/100", "missing-id": "<#50>"}[location]
    assert expected in text
    await run_in_workflow(review_duck._record_review, data, 4, 5, "Useful")
    row, = test_app.session.scalars(select(FeedbackModel)).all()
    assert row.conversation_id == (50 if location == "missing-id" else 100)
