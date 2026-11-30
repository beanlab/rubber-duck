"""Supported Standard and Stats journeys through the real Discord application."""

import io
import json
from pathlib import Path

import pytest
from PIL import Image

from evaluation.grading import PostConversationAssessment, assess_conversation
from src.gen_ai.gen_ai import Agent
from tests.drivers.quest import run_in_workflow
from .usage import conversation_cost_report

TEST_ROOT = Path(__file__).resolve().parent


def assert_closed_without_error(history):
    text = "\n".join(str(item) for item in history)
    assert "*This conversation has ended.*" in text, "Conversation did not reach the duck close message."
    assert "😵 **Error code" not in text, "Conversation hit the duck orchestrator error path."


def assert_delivered_plot(testerbot):
    images = [
        item for item in testerbot.discord_io.attachments
        if item["channel_id"] == testerbot.last_context.thread_id
        and item["filename"].lower().endswith(".png")
    ]
    assert images, "Stats did not deliver a PNG to the conversation thread."
    for image in images:
        with Image.open(io.BytesIO(image["data"])) as decoded:
            assert decoded.width > 0 and decoded.height > 0
            decoded.verify()


def load_assessor(kind):
    path = TEST_ROOT / "assessors" / f"{kind}_assessor.md"
    prompt = path.read_text(encoding="utf-8").replace(
        "{{output_contract}}", json.dumps(PostConversationAssessment.model_json_schema(), indent=2),
    )
    return Agent(name=path.stem, prompt=prompt, model="gpt-5.6-luna", tools=[])


@pytest.mark.anyio
@pytest.mark.parametrize("duck_name, kind, max_turns, idle_timeout", [
    pytest.param("standard-rubber-duck", "standard", 2, 30, id="standard-rubber-duck"),
    pytest.param("stats-duck", "stats", 4, 60, id="stats-duck"),
    pytest.param("cs-stats-duck", "stats", 4, 60, id="cs-stats-duck"),
])
async def test_duck_conversation(
    testerbot, duck_channel_id, rubber_duck_config, duck_name, kind, max_turns, idle_timeout,
):
    history = await run_in_workflow(
        testerbot.run_conversation,
        timeout=600,
        channel_id=duck_channel_id(duck_name),
        thread_opener=f"Dry run: {duck_name.upper()}",
        base_prompt=(TEST_ROOT / "scenarios" / f"{kind}_duck.md").read_text(),
        max_turns=max_turns,
        idle_timeout_seconds=idle_timeout,
    )
    assert testerbot.last_context is not None, "TesterBot did not create a conversation context."
    assert_closed_without_error(history)
    if kind == "stats":
        assert_delivered_plot(testerbot)
    conversation_cost_report(testerbot, rubber_duck_config)
    assessment = await run_in_workflow(
        assess_conversation,
        ai_client=testerbot.ai_client,
        ctx=testerbot.last_context,
        history=history,
        assessor=load_assessor(kind),
    )
    assert assessment.status == "pass", assessment.reasoning
