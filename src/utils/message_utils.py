import asyncio
import mimetypes
from typing import Any
from quest import queue

from .config_types import HistoryType
from .protocols import Message


async def wait_for_message(timeout=300) -> Message | None:
    async with queue('messages', None) as messages:
        try:
            message: Message = await asyncio.wait_for(messages.get(), timeout)
            return message
        except asyncio.TimeoutError:  # Close the thread if the conversation has closed
            return None


def prepare_message(message: Message) -> str | list[dict[str, Any]]:
    """Reference Discord uploads without downloading or copying their contents."""
    files = message.get("files", [])
    if not files:
        return message["content"]
    parts: list[dict[str, Any]] = [{"type": "input_text", "text": message["content"]}] if message["content"] else []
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

