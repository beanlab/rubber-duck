import asyncio
from contextlib import asynccontextmanager
from typing import Any


class DiscordIORouter:
    def __init__(self, client: Any):
        self._client = client
        self.attachments: list[dict] = []

    @asynccontextmanager
    async def typing(self, channel_id: int):
        channel = await self._get_channel(channel_id)
        async with channel.typing():
            yield

    async def _get_channel(self, channel_id: int) -> Any:
        channel = self._client.get_channel(channel_id)
        if channel is None:
            channel = await self._client.fetch_channel(channel_id)
        return channel

    async def send_message(self, channel_id: int, content: str | None = None, **kwargs: Any) -> Any:
        channel = await self._get_channel(channel_id)
        return await channel.send(content, **kwargs)

    async def wait_for_message(
        self,
        *,
        channel_id: int | None = None,
        timeout: float | None = None,
    ) -> Any | None:
        def message_check(message: Any) -> bool:
            if self._is_self_user(message.author):
                return False

            if channel_id is not None and int(message.channel.id) != int(channel_id):
                return False

            if not getattr(message, "content", "").strip() and not getattr(message, "attachments", []):
                return False

            return True

        try:
            return await self._client.wait_for(
                "message",
                check=message_check,
                timeout=timeout,
            )
        except asyncio.TimeoutError:
            return None

    async def collect_debounced_input(
        self,
        *,
        first_message: Any | None = None,
        channel_id: int | None = None,
        debounce_seconds: float,
        timeout: float | None = None,
    ) -> tuple[int, str]:
        if first_message is None:
            first_message = await self.wait_for_message(
                channel_id=channel_id,
                timeout=timeout,
            )
        if first_message is None:
            raise TimeoutError("No initial message was received.")

        messages = [await self._message_text(first_message)]
        reply_channel_id = int(first_message.channel.id)

        while True:
            message = await self.wait_for_message(
                channel_id=channel_id,
                timeout=debounce_seconds,
            )
            if message is None:
                return reply_channel_id, "\n".join(messages)

            content = await self._message_text(message)
            if content:
                messages.append(content)
                reply_channel_id = int(message.channel.id)

    async def _message_text(self, message: Any) -> str:
        parts = [getattr(message, "content", "").strip()]
        for attachment in getattr(message, "attachments", []):
            data = await attachment.read()
            self.attachments.append({
                "channel_id": int(message.channel.id), "message_id": int(message.id),
                "filename": attachment.filename, "content_type": attachment.content_type,
                "data": data,
            })
            parts.append(f"[Attachment: {attachment.filename}, {len(data)} bytes]")
        return "\n".join(part for part in parts if part)

    def _is_self_user(self, user: Any) -> bool:
        return bool(
            self._client.user
            and int(user.id) == int(self._client.user.id)
        )
