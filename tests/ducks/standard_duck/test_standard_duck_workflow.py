"""Production Standard turns, including parity with response evaluations."""

import json
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from tests.ducks.standard_duck.responses import build_tutor_history
from src.duck_protocols import DuckContext
from src.storage.sql_metrics import MessagesModel
from tests.drivers.application import run_conversation
from tests.drivers.provider import response
from tests.drivers.quest import run_in_workflow

pytestmark = pytest.mark.anyio


async def test_prompt_evaluation_matches_production_history(test_app, standard_duck, model_responses):
    model_responses.extend([response("A variable binds a name to a value."), response("Yes.")])
    result = await run_conversation(test_app, standard_duck, ["Explain variables.", "Can the value change?"])
    assert len(result.turns) == 2 and all(result.turns)
    assert all(event["channel_id"] == result.context.thread_id for event in result.deliveries)
    first = result.calls[0]["request"]
    assert first["input"] == build_tutor_history([{"role": "student", "message": "Explain variables."}])
    assert first["tools"] == []
    assert first["instructions"] == standard_duck._agent.prompt
    follow_up = result.calls[1]["request"]["input"]
    assert follow_up[:3] == first["input"]
    assert follow_up[3]["role"] == "assistant"
    assert follow_up[3]["content"][0]["text"] == "A variable binds a name to a value."
    assert follow_up[4]["role"] == "user" and follow_up[4]["content"] == "Can the value change?"
    assert all(item["type"] == "message" for item in follow_up)


@pytest.mark.parametrize("answer", ["", "A useful reply."])
async def test_returned_history_and_empty_result(test_app, standard_duck, model_responses, monkeypatch, answer):
    model_responses.append(response(answer))

    @asynccontextmanager
    async def receive_turns(timeout):
        yield AsyncMock(side_effect=[[{"content": "A question."}], []])

    monkeypatch.setattr('src.workflows.standard_duck.standard_duck_workflow.user_turns', receive_turns)
    context = DuckContext(1, 10, 3, "<@3>", "Opener is not a question", 4, 5, 0.5)
    history = await run_in_workflow(standard_duck, context, sql_session=test_app.session)
    assert [item["role"] for item in history] == ["user", "assistant", "user", "assistant"]
    assert history[-1]["content"][0]["text"] == answer
    texts = [event["text"] for event in test_app.messages.events if event["kind"] == "text"]
    assert texts == ["Hello! How can I help you today?"] + ([answer] if answer else [])
    records = test_app.session.scalars(select(MessagesModel)).all()
    assert [(row.type, json.loads(row.output)) for row in records] == [
        ("message", "A question."), ("assistant", history[-1]["content"]),
    ]
