"""Shared input preparation and the two configured conversation ducks."""

import io
import json

import httpx
from openai import BadRequestError
from PIL import Image
import pytest
from sqlalchemy import select

from src.storage.sql_metrics import MessagesModel
from src.utils import message_utils
from tests.drivers.application import start_conversation, wait_for_turn
from tests.drivers.provider import response
from tests.drivers.quest import run_in_workflow
from tests.ducks.stats_duck.fakes import decision

pytestmark = pytest.mark.anyio


@pytest.fixture
def upload(monkeypatch):
    contents = {}
    client = httpx.AsyncClient
    monkeypatch.setattr(message_utils.httpx, "AsyncClient", lambda **kwargs: client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, content=contents[request.url.path])), **kwargs))

    def attach(name, data):
        path = f"/attachments/1/{len(contents)}/{name}"
        contents[path] = data
        return {"filename": name, "url": f"https://cdn.discordapp.com{path}", "size": len(data)}

    return attach


@pytest.mark.parametrize("name, data, part_type", [
    ("notes.txt", b"hello", "input_text"), ("notes.unknown", b"hello", "input_text"),
    ("table.csv", b"value\n7\n", "input_text"), ("report.pdf", b"%PDF-1.7", "input_file"),
    ("document.docx", b"PK\x00\xff", "input_file"), ("program.bin", b"\x00\xff", "input_file"),
])
async def test_file_contents_and_caption(upload, name, data, part_type):
    parts = await message_utils.prepare_message({"content": "Read this", "files": [upload(name, data)]})
    assert parts[0] == {"type": "input_text", "text": "Read this"}
    assert parts[-1]["type"] == part_type
    assert "data:" in parts[-1]["file_data"] if part_type == "input_file" else data.decode() in parts[-1]["text"]


@pytest.mark.parametrize("format", ["PNG", "BMP", "TIFF", "WEBP", "JPEG"])
async def test_images_and_multiple_attachments(upload, format):
    output = io.BytesIO()
    Image.new("RGB", (10, 10), "red").save(output, format=format)
    parts = await message_utils.prepare_message({"content": "", "files": [
        upload(f"picture.{format.lower()}", output.getvalue()), upload("notes.txt", b"caption"),
    ]})
    assert parts[1]["type"] == "input_image" and parts[1]["image_url"].startswith("data:image/png;base64,")
    assert parts[-1]["text"] == "caption"


@pytest.mark.parametrize("url,size", [
    ("https://localhost/private", 10), ("https://cdn.discordapp.com.evil.test/attachments/1/2/file", 10),
    ("https://cdn.discordapp.com/attachments/1/2/file", 11 * 1024 * 1024),
    ("https://cdn.discordapp.com/attachments/1/2/file", 0),
])
async def test_invalid_uploads_are_rejected_before_download(url, size):
    with pytest.raises(ValueError):
        await message_utils.prepare_message({"content": "", "files": [{"url": url, "filename": "file", "size": size}]})


async def test_download_checks_actual_size(upload):
    attachment = upload("large.txt", b"x" * (10 * 1024 * 1024 + 1))
    attachment["size"] = 1
    with pytest.raises(ValueError, match="10 MiB"):
        await message_utils.prepare_message({"content": "", "files": [attachment]})


async def test_text_receiver_contract_and_timeout():
    assert await message_utils.prepare_message({"content": "Hello"}) == "Hello"
    assert await run_in_workflow(message_utils.wait_for_message, 0.01) is None


async def test_upload_followup_and_provider_rejection(test_app, duck, model_responses, upload):
    result = await start_conversation(test_app, duck)

    async def send(text, files=()):
        cursor = len(test_app.messages.events)
        message = test_app.message(result.context.thread_id, text)
        message["files"] = list(files)
        await test_app.router.route_message(message)
        return await wait_for_turn(test_app, result.workflow_id, after_event=cursor, channel_id=result.context.thread_id)

    def answer():
        if duck.name == "stats-duck":
            model_responses.append(response(decision(missing="Describe the uploaded contents.")))
        model_responses.append(response("The file says hello."))

    answer()
    await send("", [upload("notes.txt", b"hello")])
    first = next(item for item in test_app.provider.calls[0]["request"]["input"] if isinstance(item.get("content"), list))
    answer()
    await send("What did my file say?")
    assert first in test_app.provider.calls[-1]["request"]["input"]
    model_responses.append(BadRequestError("Unsupported upload", response=httpx.Response(400,
        request=httpx.Request("POST", "https://api.openai.com/v1/responses")), body={}))
    deliveries = await send("", [upload("program.bin", b"\x00\xff")])
    assert "another format" in deliveries[-1]["text"]
    answer()
    await send("Hello again")
    assert "program.bin" not in str(test_app.provider.calls[-1]["request"]["input"])
    records = test_app.session.scalars(select(MessagesModel).where(MessagesModel.type == "message")).all()
    assert json.loads(records[0].output)["files"][0]["filename"] == "notes.txt"
    assert all("base64," not in record.output for record in records)
