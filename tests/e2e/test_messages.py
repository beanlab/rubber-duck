"""Discord learner input retains files even when no text accompanies them."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from .messages import DiscordIORouter

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("caption", ["", "Here is the plot."])
async def test_attachment_is_collected_with_its_bytes(caption):
    attachment = SimpleNamespace(
        filename="plot.png", content_type="image/png", read=AsyncMock(return_value=b"png-data"),
    )
    message = SimpleNamespace(
        id=100, author=SimpleNamespace(id=2), channel=SimpleNamespace(id=10),
        content=caption, attachments=[attachment],
    )
    pending = [message]

    async def wait_for(event, *, check, timeout):
        if pending:
            candidate = pending.pop(0)
            assert check(candidate)
            return candidate
        raise asyncio.TimeoutError

    router = DiscordIORouter(SimpleNamespace(user=SimpleNamespace(id=1), wait_for=wait_for))
    channel, text = await router.collect_debounced_input(channel_id=10, debounce_seconds=0, timeout=1)
    assert channel == 10 and "[Attachment: plot.png, 8 bytes]" in text
    assert text == "\n".join(part for part in [caption, "[Attachment: plot.png, 8 bytes]"] if part)
    assert router.attachments == [{
        "channel_id": 10, "message_id": 100, "filename": "plot.png",
        "content_type": "image/png", "data": b"png-data",
    }]
    attachment.read.assert_awaited_once()


async def test_message_filter_rejects_self_wrong_channel_and_empty():
    async def wait_for(event, *, check, timeout):
        for author, channel, content in [(1, 10, "self"), (2, 20, "elsewhere"), (2, 10, "")]:
            message = SimpleNamespace(
                author=SimpleNamespace(id=author), channel=SimpleNamespace(id=channel),
                content=content, attachments=[],
            )
            assert not check(message)
        raise asyncio.TimeoutError

    router = DiscordIORouter(SimpleNamespace(user=SimpleNamespace(id=1), wait_for=wait_for))
    assert await router.wait_for_message(channel_id=10, timeout=0) is None
