"""Isolated production-stage checks using scripted and live provider clients."""

import ast

import pytest
from pydantic import ValidationError

from src.duck_protocols import DuckContext
from src.gen_ai.ai_responses import GenAIException
from tests.drivers.quest import run_in_workflow
from tests.drivers.provider import PROVIDERS, response
from .assertions import assert_text, read_scalar
from .fakes import decision

pytestmark = pytest.mark.anyio


@pytest.fixture
def context():
    return DuckContext(1, 10, 3, "<@3>", "", 4, 5, 1)


@pytest.mark.parametrize("provider_client", PROVIDERS, indirect=True)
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
async def test_decision(test_app, stats_duck, model_responses, context, turns, expected):
    model_responses.append(response(expected))
    result = await run_in_workflow(stats_duck._decide, context, turns, sql_session=test_app.session)
    assert result["analysis_requested"] == expected["analysis_requested"]
    field = "analysis_description" if expected["analysis_requested"] else "missing_information"
    assert_text(result[field] or "", {"contains_all": expected[field].split()})
    assert test_app.provider.calls[0]["request"]["input"] == turns


@pytest.mark.parametrize("provider_client", PROVIDERS, indirect=True)
@pytest.mark.parametrize("description, expected_order", [
    ("Create a histogram of calories from the cereal dataset.",
     {"plot": "seaborn.histplot", "data": "cereal.csv", "args": {"x": "calories"}}),
    ("List the available datasets.", {"action": "list_datasets", "data": None}),
])
async def test_order(test_app, stats_duck, model_responses, context, description, expected_order):
    model_responses.append(response(expected_order))
    result = await run_in_workflow(stats_duck._order_from_menu, context, description, sql_session=test_app.session)
    assert result == expected_order


@pytest.mark.parametrize("provider_client", PROVIDERS, indirect=True)
async def test_generated_code(test_app, stats_duck, model_responses, context, mean_order, mean_code):
    model_responses.append(response(mean_code))
    code = await run_in_workflow(stats_duck._generate_code, context, mean_order, sql_session=test_app.session)
    ast.parse(code)
    assert_text(code, {"contains_all": ["cereal.csv", "calories", "mean", "print"], "excludes": ["```"]})
    assert not test_app.containers["stats-python-sandbox"].executions


@pytest.mark.parametrize("provider_client", PROVIDERS, indirect=True)
@pytest.mark.docker
async def test_coder(test_app, stats_duck, sandbox, model_responses, context, mean_order, mean_code):
    model_responses.append(response(mean_code))
    artifacts = await run_in_workflow(stats_duck._handle_code_execution_order, context, mean_order, sql_session=test_app.session)
    deliveries = [{"kind": artifact["type"], "text": artifact["content"]} for artifact in artifacts]
    assert read_scalar(deliveries) == pytest.approx(140)
    assert 1 <= len(sandbox.executions) <= 2


@pytest.mark.parametrize("provider_client", PROVIDERS, indirect=True)
async def test_clarification_prompt(test_app, stats_duck, model_responses, context):
    model_responses.append(response("Which dataset and variable should I use?"))
    history = [{"role": "user", "content": "Make a histogram."}]
    result = await run_in_workflow(
        stats_duck._help_user_towards_a_decision,
        context, history, "Ask for the dataset and variable.",
        sql_session=test_app.session,
    )
    assert_text(result["result"], {"contains_all": ["dataset", "variable"], "question": True})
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
