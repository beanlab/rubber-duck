"""Contract checks for captured application deliveries."""

import pytest

from .messages import MemoryMessages

pytestmark = pytest.mark.anyio


async def test_message_delivery():
    messages = MemoryMessages()
    await messages.send_text(10, "hello")
    header, rows = ["value"], [["140"]]
    await messages.send_table(10, header, rows)
    await messages.send_image(10, "plot.png", b"image bytes")
    await messages.send_attachment(10, "result.csv", b"value\n140\n")
    header.clear()
    rows[0].clear()
    assert [event["kind"] for event in messages.events] == ["text", "table", "image", "attachment"]
    assert messages.events[1]["header"] == ["value"]
    assert messages.events[1]["rows"] == [["140"]]
    assert messages.events[2]["data"] == b"image bytes"
    assert messages.events[3]["data"] == b"value\n140\n"
    assert {event["channel_id"] for event in messages.events} == {10}


async def test_thread_routing():
    messages = MemoryMessages()
    thread = await messages.create_thread(10, "Conversation")
    marker = await messages.send_text(thread, "started")
    await messages.add_reaction(thread, marker, "🦆")
    assert messages.events[0] == {"kind": "thread", "channel_id": 10, "id": thread, "title": "Conversation"}
    assert messages.events[1]["channel_id"] == thread
    assert messages.events[2]["message_id"] == marker
    assert len({event["id"] for event in messages.events}) == 3


@pytest.mark.parametrize("fail", [False, True])
async def test_typing_context(fail):
    messages = MemoryMessages()
    try:
        async with messages.typing(10):
            assert messages.typing_channels == {10}
            if fail:
                raise ValueError("keep the workflow exception")
    except ValueError as error:
        assert fail and str(error) == "keep the workflow exception"
    else:
        assert not fail
    assert not messages.typing_channels
    assert [event["kind"] for event in messages.events] == ["typing_start", "typing_end"]
