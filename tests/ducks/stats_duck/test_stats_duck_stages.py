"""Live prompt capabilities and deterministic stage-output validation."""

import ast

import pytest
from pydantic import ValidationError

from src.duck_protocols import DuckContext
from src.gen_ai.ai_responses import GenAIException
from tests.drivers.quest import run_in_workflow
from tests.drivers.provider import response
from .assertions import read_scalar
from .fakes import decision

pytestmark = pytest.mark.anyio


@pytest.fixture
def context():
    return DuckContext(1, 10, 3, "<@3>", "", 4, 5, 1)


@pytest.mark.prompt_eval
@pytest.mark.parametrize("provider_client", ["live"], indirect=True)
@pytest.mark.parametrize("turns, expected", [
    pytest.param([{"role": "user", "content": "Make a histogram of calories from the cereal dataset."}],
                 decision("histogram calories cereal"), id="ready-histogram"),
    pytest.param([{"role": "user", "content": "Make a histogram."}],
                 decision(missing="dataset variable"), id="missing-dataset"),
    pytest.param([
        {"role": "user", "content": "Calculate the mean from the cereal dataset."},
        {"role": "assistant", "content": "Which variable should I use?"},
        {"role": "user", "content": "Calories."},
    ], decision("mean calories cereal"), id="follow-up-history"),
])
async def test_decision(test_app, stats_duck, context, turns, expected):
    result = await run_in_workflow(stats_duck._decide, context, turns, sql_session=test_app.session)
    assert result["analysis_requested"] == expected["analysis_requested"]
    field = "analysis_description" if expected["analysis_requested"] else "missing_information"
    for word in expected[field].split():
        assert word.casefold() in (result[field] or "").casefold()
    assert test_app.provider.calls[0]["request"]["input"] == turns


@pytest.mark.prompt_eval
@pytest.mark.parametrize("provider_client", ["live"], indirect=True)
@pytest.mark.parametrize("description, expected_order", [
    ("Create a histogram of calories from the cereal dataset.",
     {"plot": "seaborn.histplot", "data": "cereal.csv", "args": {"x": "calories"}}),
    ("List the available datasets.", {"action": "list_datasets", "data": None}),
])
async def test_order(test_app, stats_duck, context, description, expected_order):
    result = await run_in_workflow(stats_duck._order_from_menu, context, description, sql_session=test_app.session)
    assert result == expected_order


@pytest.mark.prompt_eval
@pytest.mark.parametrize("provider_client", ["live"], indirect=True)
async def test_generated_code(test_app, stats_duck, context, mean_order, review_generated_code):
    code = await run_in_workflow(stats_duck._generate_code, context, mean_order, sql_session=test_app.session)
    ast.parse(code)
    for term in ["cereal.csv", "calories", "mean", "print"]:
        assert term in code.casefold()
    assert "```" not in code
    assert not test_app.containers["stats-python-sandbox"].executions
    await review_generated_code("Calculate the mean calories in the cereal dataset.", code)


@pytest.mark.prompt_eval
@pytest.mark.parametrize("provider_client", ["live"], indirect=True)
@pytest.mark.docker
async def test_coder(test_app, stats_duck, sandbox, context, mean_order, review_generated_code):
    artifacts = await run_in_workflow(stats_duck._handle_code_execution_order, context, mean_order, sql_session=test_app.session)
    deliveries = [{"kind": artifact["type"], "text": artifact["content"]} for artifact in artifacts]
    assert read_scalar(deliveries) == pytest.approx(140)
    assert 1 <= len(sandbox.executions) <= 2
    await review_generated_code(
        "Calculate the mean calories in the cereal dataset.", sandbox.executions[-1]["code"],
    )


@pytest.mark.prompt_eval
@pytest.mark.parametrize("provider_client", ["live"], indirect=True)
async def test_clarification_prompt(test_app, stats_duck, context):
    history = [{"role": "user", "content": "Make a histogram."}]
    result = await run_in_workflow(
        stats_duck._help_user_towards_a_decision,
        context, history, "Ask for the dataset and variable.",
        sql_session=test_app.session,
    )
    assert "dataset" in result["result"].casefold()
    assert "variable" in result["result"].casefold()
    assert "?" in result["result"]
    request = test_app.provider.calls[0]["request"]
    assert request["input"][0] == history[0]
    assert "dataset and variable" in request["input"][-1]["content"]
    assert test_app.messages.events[-1]["text"] == result["result"]


@pytest.mark.parametrize("text", ["no result", "mean 140; median 120", "NaN", "1e309"])
def test_scalar_rejects_missing_or_ambiguous_results(text):
    with pytest.raises(AssertionError):
        read_scalar([{"kind": "text", "text": text}])


@pytest.mark.parametrize("operation, args, invalid_result, expected_error", [
    ("_decide", [[]], {"analysis_requested": "yes", "analysis_description": "mean", "missing_information": None}, GenAIException),
    ("_order_from_menu", ["Find the mean"], '{"action":"unsupported","data":null}', ValidationError),
    ("_generate_code", [{"data": "cereal.csv", "analysis": "mean", "args": {}}], "", ValueError),
])
async def test_invalid_stage_output(test_app, stats_duck, model_responses, context, operation, args, invalid_result, expected_error):
    model_responses.append(response(invalid_result))
    with pytest.raises(expected_error):
        await run_in_workflow(getattr(stats_duck, operation), context, *args, sql_session=test_app.session)


@pytest.mark.parametrize("status", ["pass", "fail", None])
async def test_code_review_requires_passing_verdict(status):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock
    from .conftest import CodeReview, review_generated_code

    verdict = CodeReview(rationale="Review explanation", status=status) if status else None
    client = SimpleNamespace(responses=SimpleNamespace(
        parse=AsyncMock(return_value=SimpleNamespace(output_parsed=verdict)),
    ))
    sandbox = Mock()
    sandbox.get_dataset_inventory.return_value = []
    review = review_generated_code.__wrapped__(client, sandbox, Mock())
    if status == "pass":
        await review("Calculate mean calories.", "candidate code")
    else:
        with pytest.raises(AssertionError, match="LLM code review"):
            await review("Calculate mean calories.", "candidate code")
