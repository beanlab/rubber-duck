import asyncio
import mimetypes
import time
from contextlib import asynccontextmanager
from typing import Any
from quest import queue, state, step

from .config_types import HistoryType
from .protocols import Message


# shortcut: follow-up typing must arrive within this window; use explicit submission if certainty is required.
DEBOUNCE_SECONDS = 2.5
# shortcut: expire an unsent draft after 10 seconds without typing updates; tune with client measurements.
TYPING_TIMEOUT_SECONDS = 10


async def wait_for_message(timeout=300) -> Message | None:
    async with queue('messages', None) as messages:
        try:
            message: Message = await asyncio.wait_for(messages.get(), timeout)
            return message
        except asyncio.TimeoutError:  # Close the thread if the conversation has closed
            return None


@step
async def _now() -> float:
    # Record expiry decisions so Quest replays the same control flow.
    return time.time()


@asynccontextmanager
async def user_turns(timeout=300):
    """Keep input queued during AI work and collect bursts before each turn."""
    async with queue('messages', None) as messages, state('typing', None, 0) as typing:
        @step
        async def receive() -> list[Message]:
            try:
                batch = [await asyncio.wait_for(messages.get(), timeout)]
            except asyncio.TimeoutError:
                return []

            delay = DEBOUNCE_SECONDS
            while True:
                try:
                    batch.append(await asyncio.wait_for(messages.get(), delay))
                    delay = DEBOUNCE_SECONDS
                except asyncio.TimeoutError:
                    delay = await typing.get() + TYPING_TIMEOUT_SECONDS - await _now()
                    if delay <= 0:
                        return batch

        yield receive


def prepare_user_turn(messages: list[Message]) -> str | list[dict[str, Any]]:
    """Combine a batch into one AI message, referencing uploads by URL."""
    content = "\n\n".join(message["content"] for message in messages if message["content"])
    files = [file for message in messages for file in message.get("files", [])]
    if not files:
        return content
    parts: list[dict[str, Any]] = [{"type": "input_text", "text": content}] if content else []
    # shortcut: Discord URLs expire; refresh from message IDs for long-lived conversations.
    for attachment in files:
        filename = attachment["filename"]
        mime = mimetypes.guess_type(filename)[0] or ""
        parts.append({"type": "input_text", "text": f"Uploaded file: {filename}"})
        if mime.startswith("image/"):
            parts.append({"type": "input_image", "image_url": attachment["url"], "detail": "auto"})
        else:
            parts.append({"type": "input_file", "file_url": attachment["url"]})
    return parts


def remove_file_inputs(history: list[HistoryType]) -> bool:
    """Keep captions and filenames when the provider rejects uploaded contents."""
    removed = False
    for index, message in enumerate(history):
        content = message.get("content")
        if message.get("role") == "user" and isinstance(content, list):
            text = [part for part in content if part.get("type") == "input_text"]
            if len(text) != len(content):
                history[index] = {"role": "user", "content": text, "type": "message"}
                removed = True
    return removed

