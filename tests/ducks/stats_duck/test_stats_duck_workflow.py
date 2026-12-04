"""Complete Stats journeys through routing, real Quest, SQL, and code execution."""

import io
import json

from PIL import Image
import pytest
from sqlalchemy import select

from src.storage.sql_metrics import MessagesModel, UsageModel
from tests.drivers.application import run_conversation
from tests.drivers.provider import PROVIDERS, response
from .assertions import read_scalar
from .fakes import analysis_responses, decision

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("provider_client", PROVIDERS, indirect=True)
@pytest.mark.parametrize("operation, expected_value", [("mean", 140), ("median", 120)])
@pytest.mark.docker
async def test_analysis_workflow(
    test_app, stats_duck, sandbox, model_responses, mean_order, mean_code, operation, expected_value, record_property,
    review_generated_code,
):
    record_property("evaluation.Scenario", f"Calculate {operation} calories from the known cereal dataset")
    record_property("evaluation.Expected", expected_value)
    order = {**mean_order, "analysis": operation}
    code = mean_code.replace(".mean()", f".{operation}()")
    model_responses.extend(analysis_responses(order, code))
    question = f"Calculate the {operation} calories in the cereal dataset."
    result = await run_conversation(test_app, stats_duck, [question])
    observed = read_scalar(result.deliveries)
    record_property("evaluation.Observed", observed)
    assert observed == pytest.approx(expected_value)
    assert 1 <= len(sandbox.executions) <= 2
    assert all(event["channel_id"] == result.context.thread_id for event in result.deliveries)
    assert not test_app.messages.typing_channels
    calls = result.successful_calls
    assert 3 <= len(calls) <= 4
    assert calls[0]["request"]["instructions"] == stats_duck._decision_agent.prompt
    assert calls[1]["request"]["instructions"] == stats_duck._order_agent.prompt
    assert all(call["request"]["instructions"] == stats_duck._coder_agent.prompt for call in calls[2:])
    assert operation in calls[2]["request"]["input"][0]["content"]
    await review_generated_code(question, sandbox.executions[-1]["code"])


@pytest.mark.parametrize("provider_client", PROVIDERS, indirect=True)
@pytest.mark.parametrize("question, order, expected", [
    ("What datasets are available?", {"action": "list_datasets", "data": None}, "Available datasets:\n- Cereal Nutrition Data\n- Restaurant Nutrition Data"),
    ("Describe the cereal dataset.", {"action": "describe_dataset", "data": "cereal.csv"}, None),
])
async def test_dataset_workflow(test_app, stats_duck, sandbox, model_responses, question, order, expected):
    model_responses.extend([response(decision(question)), response(order)])
    result = await run_conversation(test_app, stats_duck, [question])
    assert [event["text"] for event in result.deliveries] == [expected or sandbox.describe_dataset("cereal.csv")]
    assert not sandbox.executions
    assert len(result.successful_calls) == 2


@pytest.mark.parametrize("empty_inventory, filename", [(True, None), (False, "missing.csv")])
async def test_unavailable_dataset(test_app, stats_duck, sandbox, model_responses, empty_inventory, filename):
    if empty_inventory:
        sandbox.datasets.clear()
    order = {"action": "describe_dataset" if filename else "list_datasets", "data": filename}
    model_responses.extend([response(decision("Describe available data")), response(order)])
    result = await run_conversation(test_app, stats_duck, ["Show the requested dataset."])
    expected = "No datasets are currently available." if empty_inventory else "Dataset 'missing.csv' was not found."
    assert [event["text"] for event in result.deliveries] == [expected]
    assert not sandbox.executions


@pytest.mark.parametrize("provider_client", PROVIDERS, indirect=True)
@pytest.mark.docker
async def test_clarification_workflow(
    test_app, stats_duck, sandbox, model_responses, mean_order, mean_code, review_generated_code,
):
    model_responses.extend([
        response(decision(missing="dataset and variable")),
        response("Which dataset and variable should I use?"),
        *analysis_responses(mean_order, mean_code),
    ])
    result = await run_conversation(test_app, stats_duck, [
        "Calculate the mean.", "Use the cereal dataset and the calories variable.",
    ])
    assert "?" in result.turns[0][0]["text"]
    assert read_scalar(result.turns[1]) == pytest.approx(140)
    assert 1 <= len(sandbox.executions) <= 2
    second_decision = [call["request"]["input"] for call in result.successful_calls
                       if call["request"]["instructions"] == stats_duck._decision_agent.prompt][1]
    assert second_decision[0]["content"] == "Calculate the mean."
    assert "dataset" in str(second_decision[1]).lower()
    assert second_decision[-1]["content"] == "Use the cereal dataset and the calories variable."
    assert len(test_app.session.scalars(select(UsageModel)).all()) == len(result.successful_calls)
    await review_generated_code(
        "Calculate the mean calories in the cereal dataset.", sandbox.executions[-1]["code"],
    )


async def test_empty_clarification(test_app, stats_duck, model_responses):
    model_responses.extend([
        response(decision(missing="dataset and variable")), response(""),
        response("Which dataset and variable should I use?"),
    ])
    result = await run_conversation(test_app, stats_duck, ["Make a histogram."])
    assert len(result.deliveries) == 1
    assert result.deliveries[0]["text"] == "Which dataset and variable should I use?"
    assert "no user-facing text" in result.calls[-1]["request"]["input"][-1]["content"]
    assert len(test_app.session.scalars(select(UsageModel)).all()) == len(result.calls)


@pytest.mark.parametrize("provider_client", PROVIDERS, indirect=True)
@pytest.mark.parametrize("kind", ["table", "image"])
@pytest.mark.docker
async def test_artifact_workflow(test_app, stats_duck, sandbox, model_responses, mean_order, kind, review_generated_code):
    path = sandbox.get_dataset_inventory()[0]["path"]
    if kind == "table":
        order = {**mean_order, "analysis": "head", "args": {"n": 3}}
        question = "Show all three rows of the cereal dataset as a table."
        code = f"import pandas as pd\npd.read_csv({path!r}).to_csv('result.csv', index=False)\nprint('result.csv')"
    else:
        order = {"plot": "seaborn.histplot", "data": "cereal.csv", "args": {"x": "calories"}}
        question = "Make a histogram of cereal calories with labeled axes."
        code = (f"import matplotlib\nmatplotlib.use('Agg')\nimport matplotlib.pyplot as plt\n"
                f"import pandas as pd\nimport seaborn as sns\n"
                f"sns.histplot(data=pd.read_csv({path!r}), x='calories')\n"
                "plt.xlabel('Calories')\nplt.ylabel('Count')\nplt.savefig('result.png')\nprint('result.png')")
    model_responses.extend(analysis_responses(order, code))
    result = await run_conversation(test_app, stats_duck, [question])
    assert all(event["channel_id"] == result.context.thread_id for event in result.deliveries)
    if kind == "table":
        table, = result.deliveries
        assert table["kind"] == "table"
        assert table["header"] == ["cereal", "calories"]
        assert table["rows"] == [["A", "100"], ["B", "120"], ["C", "200"]]
        expected_record = {"type": "table", "header": table["header"], "rows": table["rows"]}
    else:
        image, = [event for event in result.deliveries if event["kind"] == "image"]
        assert image["filename"].endswith(".png")
        with Image.open(io.BytesIO(image["data"])) as decoded:
            decoded.verify()
        expected_record = {"type": "image", "filename": image["filename"], "format": "png"}
    assert not any(event.get("text") in {"result.csv", "result.png"} for event in result.deliveries)
    rows = test_app.session.scalars(select(MessagesModel).where(MessagesModel.conversation_id == result.context.conversation_id)).all()
    assert expected_record in [json.loads(row.output) for row in rows if row.type == "assistant"]
    await review_generated_code(question, sandbox.executions[-1]["code"])


async def test_multiple_artifacts(test_app, stats_duck, model_responses, mean_order):
    code = (
        "from PIL import Image\n"
        "print('Mean calories: 140')\n"
        "open('result.csv', 'w').write('calories\\n140\\n')\n"
        "Image.new('RGB', (2, 2)).save('result.png')\n"
        "print('result.csv')\nprint('result.png')"
    )
    model_responses.extend(analysis_responses(mean_order, code))
    result = await run_conversation(test_app, stats_duck, ["Return the requested artifacts."])
    assert sorted(event["kind"] for event in result.deliveries) == ["image", "table", "text"]
    assert read_scalar(result.deliveries) == pytest.approx(140)
    table, = [event for event in result.deliveries if event["kind"] == "table"]
    image, = [event for event in result.deliveries if event["kind"] == "image"]
    assert table["rows"] == [["140"]]
    with Image.open(io.BytesIO(image["data"])) as decoded:
        decoded.verify()


async def test_follow_up_workflow(test_app, stats_duck, model_responses, mean_order, mean_code):
    model_responses.extend([
        *analysis_responses(mean_order, mean_code),
        *analysis_responses({**mean_order, "analysis": "median"}, mean_code.replace(".mean()", ".median()")),
    ])
    result = await run_conversation(test_app, stats_duck, [
        "Calculate the mean calories in the cereal dataset.", "Now calculate the median instead.",
    ])
    assert [read_scalar(turn) for turn in result.turns] == pytest.approx([140, 120])
    assert all(event["channel_id"] == result.context.thread_id for event in result.deliveries)
    follow_up = result.calls[3]["request"]["input"]
    assert follow_up[0]["content"].startswith("Calculate the mean")
    assert "140" in follow_up[1]["content"]
    assert follow_up[2]["content"] == "Now calculate the median instead."


async def test_cache_reuse(test_app, stats_duck, sandbox, model_responses, mean_order, mean_code):
    reordered = dict(reversed(list(mean_order.items())))
    model_responses.extend([
        *analysis_responses(mean_order, mean_code),
        response(decision("Repeat mean calories")), response(reordered),
        *analysis_responses({**mean_order, "analysis": "median"}, mean_code.replace(".mean()", ".median()")),
        response(decision("Repeat mean in a new conversation")), response(mean_order),
    ])
    result = await run_conversation(test_app, stats_duck, ["Find the mean.", "Repeat the mean.", "Find the median."])
    assert [read_scalar(turn) for turn in result.turns] == pytest.approx([140, 140, 120])
    restarted = await run_conversation(test_app, stats_duck, ["Find the mean again."])
    assert read_scalar(restarted.deliveries) == pytest.approx(140)
    assert result.context.conversation_id != restarted.context.conversation_id
    assert len(sandbox.executions) == 2
    events = test_app.metrics.get_stats_cache_events()
    assert [event["hit"] for event in events] == ["f", "t", "f", "t"]
    assert events[0]["cache_key"] == events[1]["cache_key"] != events[2]["cache_key"]
    assert {event["conversation_id"] for event in events[:3]} == {str(result.context.conversation_id)}
    assert events[-1]["conversation_id"] == str(restarted.context.conversation_id)


@pytest.mark.parametrize("first_code, repair_succeeds", [
    ("raise ValueError('broken')", True),
    ("pass", True),
    ("open('unsupported.bin','wb').write(b'ignored')", True),
    ("raise ValueError('broken')", False),
])
async def test_code_repair(test_app, stats_duck, sandbox, model_responses, mean_order, mean_code, first_code, repair_succeeds):
    model_responses.extend(analysis_responses(mean_order, first_code))
    model_responses.append(response(mean_code if repair_succeeds else "raise ValueError('still broken')"))
    result = await run_conversation(test_app, stats_duck, ["Find the mean calories in cereal."])
    assert len(sandbox.executions) == 2
    repair_request = result.calls[-1]["request"]["input"][0]["content"]
    assert first_code in repair_request
    assert "Execution error to correct" in repair_request
    assert len(test_app.session.scalars(select(UsageModel)).all()) == len(result.calls)
    if repair_succeeds:
        assert read_scalar(result.deliveries) == pytest.approx(140)
    else:
        assert "I couldn't complete the analysis:" in result.deliveries[0]["text"]
        assert "still broken" in result.deliveries[0]["text"]


@pytest.mark.parametrize("kind", ["table", "image"])
async def test_artifact_history(test_app, stats_duck, model_responses, mean_order, kind):
    if kind == "table":
        code = "open('result.csv', 'w').write('calories\\n140\\n')\nprint('result.csv')"
    else:
        code = "from PIL import Image\nImage.new('RGB', (2,2)).save('result.png')\nprint('result.png')"
    model_responses.extend([
        *analysis_responses(mean_order, code),
        response(decision("List available datasets")),
        response({"action": "list_datasets", "data": None}),
    ])
    result = await run_conversation(test_app, stats_duck, ["Produce the requested artifact.", "What datasets are available now?"])
    history = result.calls[3]["request"]["input"]
    context = history[1]["content"]
    if kind == "table":
        assert "delivered_table" in context and '"140"' in context
    else:
        assert context == "Sent image result.png (png format) to the user."
    assert "Cereal Nutrition Data" in result.turns[1][0]["text"]


@pytest.mark.parametrize("retry_stage", [0, 1, 2])
async def test_analysis_retry(test_app, stats_duck, model_responses, mean_order, mean_code, retry_stage):
    import httpx
    from openai import InternalServerError

    responses = analysis_responses(mean_order, mean_code)
    responses.insert(retry_stage, InternalServerError(
        "overloaded", response=httpx.Response(503, request=httpx.Request("POST", "https://provider.test")),
        body={"error": {"code": "server_is_overloaded"}},
    ))
    model_responses.extend(responses)
    result = await run_conversation(test_app, stats_duck, ["Calculate the mean calories in cereal."])
    assert read_scalar(result.deliveries) == pytest.approx(140)
    assert len(result.notices) == 1
    assert "Retrying in 0 seconds" in result.notices[0]["text"]
    assert len(result.calls) == 4
    assert len(result.successful_calls) == 3
    assert len(test_app.session.scalars(select(UsageModel)).all()) == 3
    assert result.notices[0] in test_app.messages.events
    assert result.notices[0]["channel_id"] == result.context.thread_id
