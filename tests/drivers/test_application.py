"""Check the shared driver independently of either duck's workflow assertions."""

import asyncio
from copy import deepcopy
import json
import signal
import sqlite3
from types import SimpleNamespace

import pytest

from src.utils.message_utils import wait_for_message
from .application import (
    build_duck, open_environment, send_turn, start_conversation, verify_candidate, wait_for_turn,
)
from .provider import ScriptedClient, response

pytestmark = pytest.mark.anyio


async def test_application_config_uses_selected_file(tmp_path):
    from .fixtures import application_config

    path = tmp_path / "candidate.yaml"
    path.write_text("ducks: {}\nai_completion_retry_protocol: {max_retries: 5}\n")
    config = application_config.__wrapped__(SimpleNamespace(getoption=lambda name: str(path)))
    assert config["ducks"] == {}
    assert config["ai_completion_retry_protocol"] == {"max_retries": 1, "delay": 0, "backoff": 1}


async def test_production_builder(test_app, monkeypatch):
    received = {}

    def builder(name, settings, **services):
        received.update(name=name, settings=deepcopy(settings), **services)
        settings.clear()
        return SimpleNamespace(name=name)

    monkeypatch.setattr("src.workflows.standard_duck.standard_duck_workflow.build", builder)
    definition = deepcopy(test_app.config["ducks"]["standard-rubber-duck"])
    duck = build_duck(test_app, "standard-rubber-duck")
    assert test_app.ducks[10] is duck
    assert received["settings"] == definition["settings"]
    assert received["message_handler"] is test_app.messages
    assert received["metrics_handler"] is test_app.metrics
    assert received["responses_api"] is test_app.responses_api
    assert received["sql_session"] is test_app.session
    assert received["feedback_manager"] is test_app.feedback
    assert test_app.config["ducks"]["standard-rubber-duck"] == definition


async def test_evaluation_isolation(application_config, tmp_path):
    client = ScriptedClient([])
    async with open_environment(application_config, tmp_path / "first", client=client) as first:
        await start_conversation(first, build_duck(first, "standard-rubber-duck"))
    async with open_environment(application_config, tmp_path / "second", client=client) as second:
        assert second.conversations.get(1, 3, 10) is None
        assert not second.messages.events
        assert second.feedback.get_length(10) == 0
        assert not second.manager.get_workflow_metrics()
        assert second.session.get_bind().url != first.session.get_bind().url


@pytest.mark.parametrize("fail_during_setup", [False, True])
async def test_environment_cleanup(application_config, tmp_path, fail_during_setup):
    previous_handler = signal.getsignal(signal.SIGINT)
    if fail_during_setup:
        application_config.pop("ai_completion_retry_protocol")
        with pytest.raises(KeyError):
            async with open_environment(application_config, tmp_path, client=ScriptedClient([])):
                pytest.fail("Setup should not have succeeded")
    else:
        with pytest.raises(ValueError, match="test failure"):
            async with open_environment(application_config, tmp_path, client=ScriptedClient([])) as app:
                result = await start_conversation(app, build_duck(app, "standard-rubber-duck"))
                raise ValueError("test failure")
        assert not app.manager.has_workflow(result.workflow_id)
        assert not app.manager.has_workflow(str(result.context.thread_id))
        with sqlite3.connect(tmp_path / "application.sqlite") as database:
            blob, = database.execute(
                "SELECT blob FROM records WHERE name = 'conversation-queues' AND key = '10'"
            ).fetchone()
        assert json.loads(blob)[0]["conversation_id"] == result.context.conversation_id
    assert signal.getsignal(signal.SIGINT) == previous_handler


@pytest.mark.parametrize("observed, fails", [({"model": "candidate"}, False), ({}, True), ({"model": "wrong"}, True)])
async def test_candidate_verification(observed, fails):
    if fails:
        with pytest.raises(AssertionError, match="Candidate model"):
            verify_candidate({"model": "candidate"}, observed)
    else:
        verify_candidate({"model": "candidate"}, observed)


async def test_turn_readiness(test_app):
    first_sent, release = asyncio.Event(), asyncio.Event()

    class MultiPartDuck:
        name = "multipart"

        async def __call__(self, context):
            await test_app.messages.send_text(context.thread_id, "Ready")
            await wait_for_message(context.timeout)
            async with test_app.messages.typing(context.thread_id):
                await test_app.messages.send_text(context.thread_id, "Part one")
                first_sent.set()
                await release.wait()
                await test_app.messages.send_image(context.thread_id, "plot.png", b"bytes")
            await wait_for_message(context.timeout)

    result = await start_conversation(test_app, MultiPartDuck())
    task = asyncio.create_task(send_turn(test_app, result, "question"))
    try:
        async with asyncio.timeout(3):
            await first_sent.wait()
        assert not task.done()
        release.set()
        deliveries = await task
        assert [event["kind"] for event in deliveries] == ["text", "image"]
    finally:
        release.set()
        if not task.done():
            await task


async def test_readiness_timeout(test_app):
    result = await start_conversation(test_app, build_duck(test_app, "standard-rubber-duck"))
    with pytest.raises(TimeoutError):
        await wait_for_turn(test_app, result.workflow_id, after_event=len(test_app.messages.events), timeout=0.01)


async def test_retry_like_answer_is_not_hidden_without_a_provider_error(test_app, model_responses):
    from .application import run_conversation

    text = "I hit a temporary connection issue with an upstream server. Retrying in 0 seconds..."
    model_responses.append(response(text))
    result = await run_conversation(test_app, build_duck(test_app, "standard-rubber-duck"), ["Repeat this text."])
    assert not result.notices
    assert [event["text"] for event in result.deliveries] == [text]
