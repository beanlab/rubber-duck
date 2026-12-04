from quest import queue
from ..utils.protocols import Message
import asyncio
import base64
import io
import json
import mimetypes
from urllib.parse import urlsplit

import httpx
from PIL import Image, UnidentifiedImageError


async def wait_for_message(timeout=300) -> Message | None:
    async with queue('messages', None) as messages:
        try:
            message: Message = await asyncio.wait_for(messages.get(), timeout)
            return message
        except asyncio.TimeoutError:  # Close the thread if the conversation has closed
            return None


def _image_content(data: bytes) -> str:
    with Image.open(io.BytesIO(data)) as image:
        if image.width * image.height > 20_000_000:
            raise ValueError("Please resize images to at most 20 million pixels.")
        if getattr(image, "is_animated", False):
            raise ValueError("Please upload a still image from the animation.")
        output = io.BytesIO()
        image.convert("RGB").save(output, format="PNG")
        if output.tell() > 10 * 1024 * 1024:
            raise ValueError("Please resize the image to less than 10 MiB after decoding.")
        return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode()


async def prepare_message(message: Message, history=()) -> str | list[dict]:
    """Keep text callers compatible and prepare uploaded files for model history."""
    files = message.get("files", [])
    if not files:
        return message["content"]
    parts = [{"type": "input_text", "text": message["content"]}] if message["content"] else []
    total_bytes = 0
    async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
        for attachment in files:
            url = urlsplit(attachment["url"])
            if (url.scheme != "https" or url.hostname not in {"cdn.discordapp.com", "media.discordapp.net"}
                    or url.port not in (None, 443) or url.username or url.password
                    or not url.path.startswith("/attachments/")):
                raise ValueError("Please upload the file directly to Discord.")
            if not 0 < attachment["size"] <= 10 * 1024 * 1024:
                raise ValueError("Please upload nonempty files of at most 10 MiB each.")
            try:
                async with client.stream("GET", attachment["url"]) as response:
                    response.raise_for_status()
                    data = bytearray()
                    async for chunk in response.aiter_bytes(chunk_size=64 * 1024):
                        data.extend(chunk)
                        total_bytes += len(chunk)
                        if len(data) > 10 * 1024 * 1024 or total_bytes > 20 * 1024 * 1024:
                            raise ValueError("Uploads must be at most 10 MiB each and 20 MiB per message.")
            except httpx.HTTPError as error:
                raise ValueError("I couldn't download that upload. Please attach it again.") from error
            if not data:
                raise ValueError("That upload is empty. Please attach a file with contents.")
            filename = attachment["filename"]
            mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
            if mime == "application/octet-stream":
                try:
                    text = data.decode("utf-8-sig")
                    if all(ord(char) >= 32 or char in "\n\r\t\f" for char in text):
                        mime = "text/plain"
                except UnicodeError:
                    pass
            parts.append({"type": "input_text", "text": f"Uploaded file: {filename}"})
            if mime.startswith("image/") and mime != "image/svg+xml":
                try:
                    image_url = await asyncio.to_thread(_image_content, bytes(data))
                except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as error:
                    raise ValueError("I couldn't read that image. Please upload another image.") from error
                parts.append({"type": "input_image", "image_url": image_url, "detail": "auto"})
            elif mime.startswith("text/") or mime in {"application/json", "application/xml", "image/svg+xml"}:
                try:
                    text = data.decode("utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
                except UnicodeError as error:
                    raise ValueError("Please export that text file as UTF-8 or UTF-16 and upload it again.") from error
                if len(text) > 100_000:
                    raise ValueError("Please keep text uploads under 100,000 characters.")
                parts.append({"type": "input_text", "text": text})
            else:
                parts.append({"type": "input_file", "filename": filename,
                              "file_data": f"data:{mime};base64," + base64.b64encode(data).decode()})
    if len(json.dumps(history)) + len(json.dumps(parts)) > 32 * 1024 * 1024:
        raise ValueError("This conversation has reached its upload limit. Please start a new conversation.")
    return parts

