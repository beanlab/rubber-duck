"""Lifecycle contracts shared by production Standard and Stats ducks."""

import asyncio

import httpx
from openai import InternalServerError
import pytest
from sqlalchemy import select

from src.storage.sql_conversations import ConversationThreadModel
from src.storage.sql_metrics import MessagesModel, UsageModel
from tests.drivers.provider import response
from tests.drivers.application import (
    ENDED, STARTED, run_conversation, send_turn, start_conversation, wait_for_completion,
)

pytestmark = pytest.mark.anyio



async def test_conversation_start(test_app, duck):
    result = await start_conversation(test_app, duck)
    mapping, = test_app.session.scalars(select(ConversationThreadModel)).all()
    assert (mapping.guild_id, mapping.entry_channel_id, mapping.user_id) == (1, 10, 3)
    assert mapping.thread_id == result.context.thread_id
    texts = [event for event in test_app.messages.events if event["kind"] == "text"]
    assert f"<#{mapping.thread_id}>" in texts[1]["text"]
    marker = next(event for event in texts if event["text"] == STARTED)
    assert marker["id"] == result.context.conversation_id
    assert marker["channel_id"] == mapping.thread_id
    assert texts[-1]["text"] == getattr(duck, "_introduction", "Hello! How can I help you today?")
    assert not test_app.provider.calls
    assert ("messages", None) in await test_app.manager.get_resources(result.workflow_id, None)


async def test_conversation_turns(test_app, duck, model_responses, reply_script):
    model_responses.extend(reply_script() + reply_script())
    result = await run_conversation(test_app, duck, ["List datasets.", "Show that again."])
    assert len(result.turns) == 2
    assert all(turn for turn in result.turns)
    assert all(event["channel_id"] == result.context.thread_id for event in result.deliveries)
    decision_or_turn_calls = [call for call in result.calls if call["request"]["input"][-1]["content"] == "Show that again."]
    assert len(decision_or_turn_calls) == 1
    assert "List datasets." in str(decision_or_turn_calls[0]["request"]["input"])


async def test_conversation_restart(test_app, duck, model_responses, reply_script):
    model_responses.extend(reply_script() + reply_script())
    first = await run_conversation(test_app, duck, ["List datasets."])
    cursor = len(test_app.messages.events)
    second = await run_conversation(test_app, duck, ["Fresh question."])
    assert first.context.thread_id == second.context.thread_id
    assert first.context.conversation_id != second.context.conversation_id
    assert not test_app.manager.has_workflow(first.workflow_id)
    texts = [event["text"] for event in test_app.messages.events[cursor:] if event["kind"] == "text"]
    assert texts.index(ENDED) < texts.index(STARTED)
    assert "List datasets." not in str(second.calls[0]["request"]["input"])
    assert len(test_app.session.scalars(select(ConversationThreadModel)).all()) == 1


async def test_conversation_completion(test_app, duck):
    result = await start_conversation(test_app, duck)
    await wait_for_completion(test_app, result)
    assert not test_app.manager.has_workflow(str(result.context.thread_id))
    assert test_app.messages.events[-1]["text"] == ENDED
    record = await test_app.feedback.get_conversation(10)
    assert record["conversation_id"] == result.context.conversation_id
    assert record["conversation_thread_id"] == result.context.thread_id
    assert record["conversation_id_is_thread_message"] is True
    assert record["user_id"] == 3
    assert test_app.feedback.get_length(10) == 0


@pytest.mark.parametrize("has_usage", [True, False])
async def test_conversation_records(test_app, duck, model_responses, has_usage, reply_script):
    model_responses.extend(reply_script(usage=has_usage))
    result = await run_conversation(test_app, duck, ["List datasets."])
    messages = test_app.session.scalars(select(MessagesModel)).all()
    usage = test_app.session.scalars(select(UsageModel)).all()
    assert {row.conversation_id for row in messages} == {result.context.conversation_id}
    assert {row.user_id for row in messages} == {3}
    assert [row.output for row in messages if row.type == "message"] == ['"List datasets."']
    assert any(row.type == "assistant" for row in messages)
    assert len(usage) == (len(result.calls) if has_usage else 0)
    for row in usage:
        assert row.conversation_id == result.context.conversation_id
        assert (row.user_id, row.parent_channel_id) == (3, 10)
        assert (int(row.input_tokens), int(row.output_tokens)) == (10, 5)
        assert int(row.reasoning_tokens) == 1


@pytest.mark.parametrize("rejection", ["wrong-owner", "unknown-thread", "inactive-thread"])
async def test_rejected_thread_message(test_app, duck, rejection):
    result = await start_conversation(test_app, duck)
    channel_id = result.context.thread_id
    author_id = 3
    if rejection == "wrong-owner":
        author_id = 4
    elif rejection == "unknown-thread":
        channel_id += 100
    else:
        await wait_for_completion(test_app, result)
    cursor = len(test_app.messages.events)
    await test_app.router.route_message(test_app.message(channel_id, "Must be ignored.", author_id=author_id))
    assert not test_app.provider.calls
    assert test_app.messages.events[cursor:] == []


async def test_provider_retry(test_app, duck, model_responses, reply_script):
    overload = InternalServerError(
        "overloaded", response=httpx.Response(503, request=httpx.Request("POST", "https://provider.test")),
        body={"error": {"code": "server_is_overloaded"}},
    )
    model_responses.extend([overload, *reply_script()])
    result = await run_conversation(test_app, duck, ["List datasets."])
    notices = result.notices
    assert len(notices) == 1
    assert notices[0]["channel_id"] == result.context.thread_id
    assert result.deliveries
    assert result.calls[0]["error"] is overload
    assert len(test_app.session.scalars(select(UsageModel)).all()) == len(result.calls) - 1


async def test_cached_token_records(test_app, duck, model_responses, reply_script):
    model_responses.extend(reply_script())
    await run_conversation(test_app, duck, ["List datasets."])
    usage = test_app.session.scalars(select(UsageModel)).all()
    assert usage and all(int(row.cached_tokens) == 2 for row in usage)


async def test_workflow_error(test_app, duck, model_responses):
    result = await start_conversation(test_app, duck)
    model_responses.append(ValueError("provider failed"))
    with pytest.raises(AssertionError, match="Application workflow failed"):
        await send_turn(test_app, result, "Trigger the provider failure.")
    await wait_for_completion(test_app, result)
    assert test_app.messages.events[-1]["text"] == ENDED
    assert test_app.feedback.get_length(10) == 1


async def test_two_ducks_and_two_owners_share_the_application(test_app, standard_duck, stats_duck, model_responses):
    from tests.ducks.stats_duck.fakes import dataset_responses

    test_app.channel_configs[10]["timeout"] = 5
    test_app.channel_configs[20] = {"channel_id": 20, "timeout": 5}
    alice, bob, stats = await asyncio.gather(
        start_conversation(test_app, standard_duck, author_id=3),
        start_conversation(test_app, standard_duck, author_id=4),
        start_conversation(test_app, stats_duck, channel_id=20, author_id=3),
    )
    assert len({result.context.thread_id for result in [alice, bob, stats]}) == 3
    model_responses.extend([response("Alice's answer"), response("Bob's answer"), *dataset_responses(), response("Alice's follow-up")])
    await send_turn(test_app, alice, "Alice's private question")
    await send_turn(test_app, bob, "Bob's private question")
    await send_turn(test_app, stats, "List available datasets")
    await send_turn(test_app, alice, "Explain my earlier question")
    assert "Bob's private question" not in str(alice.calls)
    assert "Alice's private question" not in str(bob.calls)
    assert "Alice's private question" in str(alice.calls[-1]["request"]["input"])
    assert "private question" not in str(stats.calls)
    assert "Cereal Nutrition Data" in stats.deliveries[0]["text"]
    for result in [alice, bob, stats]:
        assert all(event["channel_id"] == result.context.thread_id for event in result.deliveries)
        rows = test_app.session.scalars(select(MessagesModel).where(MessagesModel.conversation_id == result.context.conversation_id)).all()
        assert rows and {row.user_id for row in rows} == {result.context.author_id}


async def test_restart_cancels_an_in_progress_turn(test_app, duck, model_responses, reply_script, monkeypatch):
    started, cancelled = asyncio.Event(), asyncio.Event()
    client = test_app.provider.client
    create = client.create

    async def blocked_completion(**request):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    monkeypatch.setattr(client, "create", blocked_completion)
    first = await start_conversation(test_app, duck)
    await test_app.router.route_message(test_app.message(first.context.thread_id, "Pending old question"))
    async with asyncio.timeout(3):
        await started.wait()
    cursor = len(test_app.messages.events)
    second = await start_conversation(test_app, duck)
    assert cancelled.is_set()
    await wait_for_completion(test_app, first)
    assert not test_app.manager.has_workflow(first.workflow_id)
    assert first.context.thread_id == second.context.thread_id
    texts = [event.get("text") for event in test_app.messages.events[cursor:]]
    assert texts.index(ENDED) < texts.index(STARTED)
    monkeypatch.setattr(client, "create", create)
    model_responses.extend(reply_script())
    await send_turn(test_app, second, "A new question")
    assert "Pending old question" not in str(second.calls[0]["request"]["input"])


async def test_concurrent_openers_leave_one_active_conversation(test_app, duck):
    first, second = test_app.message(10, "hello duck"), test_app.message(10, "hello duck")
    await asyncio.gather(test_app.router.route_message(first), test_app.router.route_message(second))
    async with asyncio.timeout(3):
        while sum(event.get("text") == STARTED for event in test_app.messages.events) < 2:
            await asyncio.sleep(0.001)
    mapping = test_app.conversations.get(1, 3, 10)
    async with asyncio.timeout(3):
        while sum(test_app.manager.has_workflow(f"duck-10-{message['message_id']}") for message in [first, second]) != 1:
            await asyncio.sleep(0.001)
    assert len(test_app.session.scalars(select(ConversationThreadModel)).all()) == 1
    texts = [event.get("text") for event in test_app.messages.events if event["channel_id"] == mapping.thread_id]
    assert texts.index(STARTED) < texts.index(ENDED) < len(texts) - 1
    assert test_app.manager.has_workflow(str(mapping.thread_id))
    assert sum(test_app.manager.has_workflow(f"duck-10-{message['message_id']}") for message in [first, second]) == 1
