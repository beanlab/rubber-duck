"""Stats cache export uses real SQL events and sends a parseable CSV file."""

import csv
import io
from unittest.mock import AsyncMock

import pytest

from src.commands.bot_commands import BotCommands
from src.commands.command import StatsCacheCommand
from tests.drivers.quest import run_in_workflow

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("has_events", [False, True])
async def test_stats_cache_csv_export(test_app, has_events):
    if has_events:
        await test_app.metrics.record_stats_cache_event(123, '["mean","calories"]', False)
        await test_app.metrics.record_stats_cache_event(124, '["mean","calories"]', True)
    send = AsyncMock()
    dispatcher = BotCommands([StatsCacheCommand(send, test_app.metrics)], send)
    await run_in_workflow(dispatcher, {"channel_id": 99, "content": "!stats-cache"})
    if not has_events:
        send.assert_awaited_once_with(99, "No stats cache events found.")
    else:
        assert send.await_args.args == (99,)
        file = send.await_args.kwargs["file"]
        assert file["filename"].startswith("stats_cache_") and file["filename"].endswith(".csv")
        rows = list(csv.DictReader(io.StringIO(file["bytes"].decode("utf-8"))))
        assert list(rows[0]) == ["timestamp", "conversation_id", "cache_key", "hit"]
        assert [(row["conversation_id"], row["cache_key"], row["hit"]) for row in rows] == [
            ("123", '["mean","calories"]', "f"), ("124", '["mean","calories"]', "t"),
        ]
        assert all(row["timestamp"] for row in rows)
