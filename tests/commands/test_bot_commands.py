"""Configured commands, help and errors use the production dispatcher."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.commands.bot_commands import BotCommands

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("content", ["!help", "!unknown", "!echo a value"])
async def test_command_dispatch(content):
    send = AsyncMock()
    command = SimpleNamespace(name="!echo", help_msg="Echo a value", execute=AsyncMock())
    message = {"channel_id": 99, "content": content}
    await BotCommands([command], send)(message)
    if content.startswith("!echo"):
        command.execute.assert_awaited_once_with(message)
        send.assert_not_awaited()
    else:
        command.execute.assert_not_awaited()
        channel, reply = send.await_args.args
        assert channel == 99
        if content == "!help":
            assert "!echo - Echo a value" in reply
        else:
            assert reply == "Unknown command. Try !help"


async def test_handler_failure_gets_an_error_reply():
    send = AsyncMock()
    command = SimpleNamespace(name="!broken", execute=AsyncMock(side_effect=ValueError("failed")))
    await BotCommands([command], send)({"channel_id": 99, "content": "!broken"})
    send.assert_awaited_once_with(99, "An unexpected error occurred while running that command.")
