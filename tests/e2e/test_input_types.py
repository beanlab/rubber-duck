"""Real upload checks; select the owner's application config with --config."""

import asyncio
import io

import discord
from PIL import Image, ImageDraw, ImageFont
import pytest

pytestmark = pytest.mark.anyio


@pytest.fixture(scope="module")
def uploads():
    image = Image.new("RGB", (450, 120), "white")
    ImageDraw.Draw(image).text((15, 40), "Verification code: ZEBRA-741", fill="black",
                              font=ImageFont.load_default(size=24))
    files = {"notes.txt": b"Verification code: ZEBRA-741",
             "data.csv": b"label,value\nZEBRA-741,741\n", "program.bin": b"\x00\xff\x00"}
    for name, format in [("picture.png", "PNG"), ("picture.jpg", "JPEG"), ("picture.webp", "WEBP"), ("report.pdf", "PDF")]:
        output = io.BytesIO()
        image.save(output, format=format)
        files[name] = output.getvalue()
    return files


async def reply(channel, after_id, bot_id):
    async with asyncio.timeout(90):
        while True:
            messages = [message.content async for message in channel.history(
                after=discord.Object(id=after_id), oldest_first=True,
            ) if message.author.id == bot_id
                and message.content not in {"*A new conversation has started.*", "Hello! How can I help you today?"}
                and not message.content.startswith("I hit a temporary connection issue")]
            if messages:
                text = "\n".join(messages)
                assert "😵 **Error code" not in text and "*This conversation has ended.*" not in text, text
                return text
            await asyncio.sleep(0.5)


@pytest.mark.parametrize("filename, caption, has_instruction", [
    ("picture.png", "", False), ("picture.jpg", "", False), ("picture.webp", "", False),
    ("report.pdf", "", False), ("notes.txt", "", False), ("data.csv", "", False), ("program.bin", "", False),
    ("picture.png", "Here is my file.", False),
    ("picture.png", "What verification code is in this image? Reply with only the code.", True),
])
async def test_upload_waits_for_instruction_and_followup(testerbot, duck_channel_id, uploads, filename, caption, has_instruction):
    channel_id = duck_channel_id("standard-rubber-duck")
    startup = await testerbot.send_startup_message("Upload input check", channel_id=channel_id)
    thread_id = await testerbot._wait_for_opened_thread_id(parent_channel_id=channel_id, after=startup.created_at, timeout=30)
    marker_id, _ = await testerbot._wait_for_start(thread_id, after=startup.created_at, timeout=30)
    channel = await testerbot.discord_io._get_channel(thread_id)
    marker = await channel.fetch_message(marker_id)
    sent = await channel.send(caption, file=discord.File(io.BytesIO(uploads[filename]), filename=filename))
    text = await reply(channel, sent.id, marker.author.id)
    if not has_instruction:
        assert "?" in text and "ZEBRA" not in text.upper(), text
        sent = await channel.send("What verification code is in the upload? Reply only with the code in WORD-123 format.")
        text = await reply(channel, sent.id, marker.author.id)
    if filename == "program.bin":
        assert "another format" in text, text
        return
    assert "ZEBRA741" in "".join(char for char in text.upper() if char.isalnum()), text
