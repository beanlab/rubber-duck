"""Production Discord filtering and delivery, with only the network mocked."""

import asyncio
import csv
import io
import logging
from queue import Queue
import sqlite3
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.bot.discord_bot import DiscordBot
from src.utils.logger import DiscordQueueHandler, format_error_message, log_queue_watcher

pytestmark = pytest.mark.anyio


@pytest.fixture
async def bot():
    async with DiscordBot(bot_friend_ids={4}) as client:
        client._connection.user = SimpleNamespace(id=1, name="duck")
        client.set_duck_app(SimpleNamespace(route_message=AsyncMock(), route_reaction=AsyncMock()), 99)
        yield client


@pytest.mark.parametrize("author_id, is_bot, content, accepted", [
    (1, True, "self", False), (2, True, "other bot", False),
    (3, False, "// ignored", False), (3, False, "A question", True),
    (4, True, "Approved actor", True),
])
async def test_message_filter_and_conversion(bot, author_id, is_bot, content, accepted):
    attachment = SimpleNamespace(
        id=7, description="data", filename="data.csv", size=10, url="https://example.test/data.csv",
    )
    message = SimpleNamespace(
        id=5, guild=SimpleNamespace(id=6), channel=SimpleNamespace(id=10, name="duck"),
        author=SimpleNamespace(id=author_id, bot=is_bot, name="student", mention=f"<@{author_id}>"),
        content=content, attachments=[attachment],
    )
    await bot.on_message(message)
    if accepted:
        bot._rubber_duck.route_message.assert_awaited_once_with({
            "guild_id": 6, "channel_id": 10, "channel_name": "duck", "message_id": 5,
            "author_id": author_id, "author_name": "student", "author_mention": f"<@{author_id}>",
            "content": content, "files": [{
                "attachment_id": 7, "description": "data", "filename": "data.csv",
                "size": 10, "url": attachment.url,
            }],
        })
    else:
        bot._rubber_duck.route_message.assert_not_awaited()


@pytest.mark.parametrize("author_id, is_bot, accepted", [
    (1, True, False), (2, True, False), (3, False, True), (4, True, True),
])
async def test_reaction_filter(bot, author_id, is_bot, accepted):
    await bot.on_reaction_add(
        SimpleNamespace(emoji="5️⃣", message=SimpleNamespace(id=8)),
        SimpleNamespace(id=author_id, bot=is_bot),
    )
    if accepted:
        bot._rubber_duck.route_reaction.assert_awaited_once_with("5️⃣", 8, author_id)
    else:
        bot._rubber_duck.route_reaction.assert_not_awaited()


async def test_readiness_announces_online(bot, monkeypatch):
    send = AsyncMock()
    monkeypatch.setattr(bot, "send_text", send)
    await bot.on_ready()
    send.assert_awaited_once_with(99, "Duck online")


async def test_text_and_csv_are_delivered_to_the_requested_channel(bot, monkeypatch):
    channel = SimpleNamespace(send=AsyncMock(return_value=SimpleNamespace(id=12)))
    monkeypatch.setattr(bot, "get_channel", Mock(return_value=channel))
    text = "\n".join(f"Line {number}: " + "x" * 70 for number in range(80))
    assert await bot.send_text(10, text) == 12
    chunks = [call.args[0] for call in channel.send.await_args_list]
    assert len(chunks) > 1 and all(len(chunk) <= 2000 for chunk in chunks)
    assert "\n".join(chunks) == text
    channel.send.reset_mock()
    await bot.send_table(10, ["name", "value"], [["quoted, name", "140"]])
    delivered = channel.send.await_args.args[0]
    assert delivered.startswith("```csv\n") and delivered.endswith("```")
    csv_text = delivered.removeprefix("```csv\n").removesuffix("```")
    assert list(csv.reader(io.StringIO(csv_text))) == [["name", "value"], ["quoted, name", "140"]]


async def test_images_are_sent_as_real_discord_files(bot, monkeypatch):
    channel = SimpleNamespace(send=AsyncMock(return_value=SimpleNamespace(id=12)))
    monkeypatch.setattr(bot, "get_channel", Mock(return_value=None))
    fetch = AsyncMock(return_value=channel)
    monkeypatch.setattr(bot, "fetch_channel", fetch)
    await bot.send_image(10, "plot.png", b"image bytes")
    fetch.assert_awaited_once_with(10)
    file, = channel.send.await_args.kwargs["files"]
    try:
        assert file.filename == "plot.png" and file.fp.read() == b"image bytes"
    finally:
        file.close()


async def test_admin_error_summary_and_traceback_attachment(bot, monkeypatch):
    try:
        raise RuntimeError("database write failed") from sqlite3.OperationalError(
            "table messages has no column named conversation_id"
        )
    except RuntimeError:
        record = logging.LogRecord(
            "duck", logging.ERROR, "/app/src/storage/sql_metrics.py", 98,
            "Failed to record %s metrics", ("message",), sys.exc_info(),
        )
    record.thread_id, record.task = 123, "duck-123-456.main"
    queue = Queue()
    DiscordQueueHandler(queue).handle(record)
    prepared = queue.get_nowait()
    assert prepared is not record and prepared.exc_info == record.exc_info
    monkeypatch.setattr(asyncio.get_running_loop(), "run_in_executor", AsyncMock(
        side_effect=[prepared, asyncio.CancelledError()],
    ))
    channel = SimpleNamespace(send=AsyncMock(return_value=SimpleNamespace(id=12)))
    monkeypatch.setattr(bot, "get_channel", Mock(return_value=channel))
    with pytest.raises(asyncio.CancelledError):
        await log_queue_watcher(bot.send_text, 99, queue)

    summary = channel.send.await_args_list[0].args[0]
    assert summary.startswith("**ERROR:** Failed to record message metrics")
    assert "sqlite3.OperationalError: table messages has no column named conversation_id" in summary
    assert "sql_metrics.py:98" in summary and "`123`" in summary
    assert "Traceback" not in summary and "<#" not in summary
    file, = channel.send.await_args_list[1].kwargs["files"]
    try:
        content = file.fp.read()
        assert file.filename == "traceback.txt"
        assert b"Traceback" in content and b"database write failed" in content
        assert b"no column named conversation_id" in content
    finally:
        file.close()


async def test_admin_warning_without_thread_stays_short():
    record = logging.LogRecord("quest", logging.WARNING, "/app/test.py", 10, "%s", ("x" * 5000,), None)
    summary = format_error_message(record)
    assert summary.startswith("**WARNING:** " + "x" * 500)
    assert "Thread" not in summary and "Cause" not in summary
    assert len(summary) < 2000
