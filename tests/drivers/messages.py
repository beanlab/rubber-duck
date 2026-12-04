"""In-memory implementation of the application's messaging interface."""

from contextlib import asynccontextmanager
from itertools import count


class MemoryMessages:
    def __init__(self, report=None):
        self.report = report or (lambda name, value: None)
        self.conversation_channels = set()
        self.events = []
        self.ids = count(1000)
        self.typing_channels = set()

    def record(self, kind, channel_id, **content):
        message_id = next(self.ids)
        self.events.append(dict(kind=kind, channel_id=channel_id, id=message_id, **content))
        speaker = "Duck" if channel_id in self.conversation_channels else "Setup"
        if kind == "text":
            self.report(f"evaluation.{speaker}", content["text"])
        elif kind == "table":
            table = "\n".join(" | ".join(map(str, row)) for row in [content["header"], *content["rows"]])
            self.report(f"evaluation.{speaker} table", table)
        elif kind in {"image", "attachment"}:
            self.report(f"evaluation.{speaker} artifact", f"{content['filename']} ({len(content['data'])} bytes)")
        return message_id

    async def create_thread(self, parent_channel_id, title):
        return self.record("thread", parent_channel_id, title=title)

    async def send_text(self, channel_id, text):
        return self.record("text", channel_id, text=text)

    async def send_image(self, channel_id, filename, image_data):
        self.record("image", channel_id, filename=filename, data=bytes(image_data))

    async def send_attachment(self, channel_id, filename, file_data):
        self.record("attachment", channel_id, filename=filename, data=bytes(file_data))

    async def send_table(self, channel_id, header, rows):
        self.record("table", channel_id, header=list(header), rows=[list(row) for row in rows])

    async def add_reaction(self, channel_id, message_id, emoji):
        self.record("reaction", channel_id, message_id=message_id, emoji=emoji)

    @asynccontextmanager
    async def typing(self, channel_id):
        self.typing_channels.add(channel_id)
        self.record("typing_start", channel_id)
        try:
            yield
        finally:
            self.typing_channels.remove(channel_id)
            self.record("typing_end", channel_id)
