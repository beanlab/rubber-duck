"""Offline checks of the simulated Discord learner."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from .learner import TesterBot as DiscordActor


@pytest.mark.anyio
async def test_discord_driver_waits_for_closure_after_last_question():
    ai_client = SimpleNamespace(
        _record_message=AsyncMock(),
        _run_agent=AsyncMock(return_value=("One question", [], False)),
    )
    bot = DiscordActor(admin_channel_id=99, debounce_seconds=0, agent=SimpleNamespace(), ai_client=ai_client)
    bot.send_startup_message = AsyncMock(return_value=SimpleNamespace(
        id=100, content="opener", channel=SimpleNamespace(id=10), guild=SimpleNamespace(id=1),
        author=SimpleNamespace(id=3, mention="<@3>"), created_at=datetime.now(timezone.utc),
    ))
    bot._wait_for_opened_thread_id = AsyncMock(return_value=20)
    bot._wait_for_start = AsyncMock(return_value=(200, "*A new conversation has started.*\nHello"))
    bot.discord_io = SimpleNamespace(
        collect_debounced_input=AsyncMock(side_effect=[
            (20, "Actual analysis result"), (20, "*This conversation has ended.*"),
        ]),
        send_message=AsyncMock(),
    )
    async with bot:
        history = await bot.run_conversation(channel_id=10, max_turns=1)
    assert bot.last_context.conversation_id == 200
    assert bot.last_context.thread_id == 20
    ai_client._run_agent.assert_awaited_once()
    bot.discord_io.send_message.assert_awaited_once_with(20, "One question")
    assert [item["content"] for item in history][-2:] == ["Actual analysis result", "*This conversation has ended.*"]
    assert all(call.kwargs["channel_id"] == 20 for call in bot.discord_io.collect_debounced_input.await_args_list)


@pytest.mark.anyio
async def test_missing_thread_does_not_listen_elsewhere():
    ai_client = SimpleNamespace(_run_agent=AsyncMock())
    bot = DiscordActor(admin_channel_id=99, debounce_seconds=0, agent=SimpleNamespace(), ai_client=ai_client)
    bot.send_startup_message = AsyncMock(return_value=SimpleNamespace(
        id=100, content="opener", channel=SimpleNamespace(id=10), guild=SimpleNamespace(id=1),
        author=SimpleNamespace(id=3, mention="<@3>"), created_at=datetime.now(timezone.utc),
    ))
    bot._wait_for_opened_thread_id = AsyncMock(return_value=None)
    bot.discord_io = SimpleNamespace(collect_debounced_input=AsyncMock())
    async with bot:
        with pytest.raises(TimeoutError, match="did not open"):
            await bot.run_conversation(channel_id=10)
    bot.discord_io.collect_debounced_input.assert_not_awaited()
    ai_client._run_agent.assert_not_awaited()
