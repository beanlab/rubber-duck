"""Shared input preparation and the two configured conversation ducks."""

import io
import json
import base64

import httpx
from openai import BadRequestError
from PIL import Image, ImageDraw
import pytest
from sqlalchemy import select

from src.storage.sql_metrics import MessagesModel
from src.duck_protocols import DuckContext
from src.utils import message_utils
from tests.drivers.application import start_conversation, wait_for_turn
from tests.drivers.provider import response
from tests.drivers.quest import run_in_workflow
from tests.ducks.stats_duck.fakes import decision

pytestmark = pytest.mark.anyio


@pytest.fixture
def upload():
    def attach(name):
        return {"filename": name, "url": f"https://cdn.discordapp.com/attachments/1/2/{name}?ex=abc&hm=signature", "size": 100}
    return attach


@pytest.mark.parametrize("name, kind, url_key", [
    ("notes.txt", "input_file", "file_url"), ("notes.unknown", "input_file", "file_url"),
    ("table.csv", "input_file", "file_url"), ("report.pdf", "input_file", "file_url"),
    ("document.docx", "input_file", "file_url"), ("program.bin", "input_file", "file_url"),
    ("picture.png", "input_image", "image_url"), ("picture.jpg", "input_image", "image_url"),
    ("picture.webp", "input_image", "image_url"),
])
def test_uploads_use_discord_references(upload, name, kind, url_key):
    attachment = upload(name)
    reference = {"type": kind, url_key: attachment["url"]}
    if kind == "input_image":
        reference["detail"] = "auto"
    parts = message_utils.prepare_message({"content": "Read this", "files": [attachment]})
    assert parts == [
        {"type": "input_text", "text": "Read this"},
        {"type": "input_text", "text": f"Uploaded file: {name}"},
        reference,
    ]


def test_multiple_attachments(upload):
    image, file = upload("picture.png"), upload("notes.txt")
    parts = message_utils.prepare_message({"content": "", "files": [image, file]})
    assert parts[1] == {"type": "input_image", "image_url": image["url"], "detail": "auto"}
    assert parts[-1] == {"type": "input_file", "file_url": file["url"]}


async def test_text_receiver_contract_and_timeout():
    assert message_utils.prepare_message({"content": "Hello"}) == "Hello"
    assert await run_in_workflow(message_utils.wait_for_message, 0.01) is None


@pytest.mark.prompt_eval
@pytest.mark.parametrize("provider_client", ["live"], indirect=True)
async def test_stats_upload_caption_does_not_invent_a_task(test_app, stats_duck):
    image = Image.new("RGB", (450, 100), "white")
    ImageDraw.Draw(image).text((10, 40), "Plot a histogram of cereal calories.", fill="black")
    output = io.BytesIO()
    image.save(output, format="PNG")
    history = [{"role": "user", "content": [
        {"type": "input_text", "text": "Here is my file. Uploaded file: histogram.png"},
        {"type": "input_image", "image_url": "data:image/png;base64," + base64.b64encode(output.getvalue()).decode()},
    ]}]
    context = DuckContext(1, 10, 3, "<@3>", "", 4, 5, 1)
    decision = await run_in_workflow(stats_duck._decide, context, history, sql_session=test_app.session)
    assert not decision["analysis_requested"]
    assert decision["missing_information"]
    clarification = await run_in_workflow(
        stats_duck._help_user_towards_a_decision, context, history, decision["missing_information"],
        sql_session=test_app.session,
    )
    assert "?" in clarification["result"]
    assert not test_app.containers["stats-python-sandbox"].executions


@pytest.mark.parametrize("caption", ["", " \n "])
async def test_upload_waits_for_instructions_and_recovers_from_rejection(test_app, duck, model_responses, upload, caption):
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

    attachment = upload("notes.txt")
    deliveries = await send(caption, [attachment])
    question = "What would you like me to do with your upload?"
    assert deliveries[-1]["text"] == question
    assert not test_app.provider.calls

    answer()
    await send("Please read the greeting in that file.")
    first = next(item for item in test_app.provider.calls[0]["request"]["input"] if isinstance(item.get("content"), list))
    assert first["content"][-1] == {"type": "input_file", "file_url": attachment["url"]}
    assert question in str(test_app.provider.calls[0]["request"]["input"])
    answer()
    await send("What did my file say?")
    assert first in test_app.provider.calls[-1]["request"]["input"]
    call_count = len(test_app.provider.calls)
    deliveries = await send("", [upload("program.bin")])
    assert deliveries[-1]["text"] == question
    assert len(test_app.provider.calls) == call_count
    model_responses.append(BadRequestError("Unsupported upload", response=httpx.Response(400,
        request=httpx.Request("POST", "https://api.openai.com/v1/responses")), body={}))
    deliveries = await send("Please read the new upload.")
    assert "another format" in deliveries[-1]["text"]
    answer()
    await send("Hello again")
    assert "input_file" not in str(test_app.provider.calls[-1]["request"]["input"])
    answer()
    await send("Please read this file.", [upload("new-notes.txt")])
    assert "input_file" in str(test_app.provider.calls[-1]["request"]["input"])
    records = test_app.session.scalars(select(MessagesModel).where(MessagesModel.type == "message")).all()
    assert json.loads(records[0].output)["files"][0]["filename"] == "notes.txt"
    assert all("base64," not in record.output for record in records)
