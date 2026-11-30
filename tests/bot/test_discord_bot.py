"""Production Discord filtering and delivery, with only the network mocked."""

import csv
import io
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.bot.discord_bot import DiscordBot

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
