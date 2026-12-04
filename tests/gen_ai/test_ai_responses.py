"""The response engine used by production Standard and Stats ducks."""

import json

from openai.types.responses import ResponseFunctionToolCall
from pydantic import BaseModel
import pytest

from src.armory.tools import ToolBox
from src.gen_ai.ai_responses import Agent, GenAIException
from tests.drivers.provider import response
from tests.drivers.quest import run_in_workflow

pytestmark = pytest.mark.anyio


async def test_tool_loop_executes_all_calls_and_preserves_history(test_app, model_responses):
    tools, calls = ToolBox(), []

    @tools.tool
    def double(value: int) -> int:
        calls.append(("double", value))
        return value * 2

    @tools.tool
    async def increment(value: int) -> int:
        calls.append(("increment", value))
        return value + 1

    tool_calls = [
        ResponseFunctionToolCall(
            type="function_call", name=name, call_id=f"call-{index}",
            arguments=json.dumps({"value": value}),
        )
        for index, (name, value) in enumerate([("double", 3), ("increment", 6)])
    ]
    model_responses.extend([
        response("").model_copy(update={"output": tool_calls}), response("The result is seven."),
    ])
    agent = Agent("tools", "test-model", tools=tools)
    history = [{"role": "user", "content": "Double three, then increment six."}]
    result = await run_in_workflow(test_app.responses_api.run_agent_turn, agent, history)
    assert calls == [("double", 3), ("increment", 6)]
    assert result["result"] == "The result is seven."
    assert [item["type"] for item in result["outputs"]] == [
        "function_call", "function_call", "function_call_output", "function_call_output", "message",
    ]
    assert [(item["call_id"], item["output"]) for item in result["outputs"][2:4]] == [
        ("call-0", "6"), ("call-1", "7"),
    ]
    assert test_app.provider.calls[1]["request"]["input"] == history + result["outputs"][:-1]
    assert {tool["name"] for tool in test_app.provider.calls[0]["request"]["tools"]} == {"double", "increment"}
    assert result["usage"] == {
        "model": "test-model", "reasoning": None, "input_tokens": 20,
        "output_tokens": 10, "cached_tokens": 4, "reasoning_tokens": 2,
    }
    assert history == [{"role": "user", "content": "Double three, then increment six."}]


@pytest.mark.parametrize("fatal", [False, True])
async def test_tool_failure_is_reported_or_propagated(test_app, model_responses, fatal):
    tools = ToolBox()

    @tools.tool
    def broken() -> str:
        if fatal:
            raise GenAIException(ValueError("fatal"), "cannot continue")
        raise ValueError("dataset missing")

    call = ResponseFunctionToolCall(type="function_call", name="broken", call_id="broken-call", arguments="{}")
    model_responses.append(response("").model_copy(update={"output": [call]}))
    agent = Agent("tools", "test-model", tools=tools)
    if fatal:
        with pytest.raises(GenAIException, match="fatal"):
            await run_in_workflow(test_app.responses_api.run_agent_turn, agent, [])
    else:
        model_responses.append(response("The dataset could not be read."))
        result = await run_in_workflow(test_app.responses_api.run_agent_turn, agent, [])
        output = result["outputs"][1]
        assert output["call_id"] == "broken-call" and "dataset missing" in output["output"]
        assert test_app.provider.calls[1]["request"]["input"][1] == output
        assert result["result"] == "The dataset could not be read."


@pytest.mark.parametrize("usage_flags, expected", [([False, True], 10), ([True, False], 10), ([False, False], None)])
async def test_usage_can_be_missing_in_some_completions(test_app, model_responses, usage_flags, expected):
    tools = ToolBox()

    @tools.tool
    def value() -> int:
        return 1

    call = ResponseFunctionToolCall(type="function_call", name="value", call_id="one", arguments="{}")
    model_responses.extend([
        response("", usage=usage_flags[0]).model_copy(update={"output": [call]}),
        response("One", usage=usage_flags[1]),
    ])
    result = await run_in_workflow(test_app.responses_api.run_agent_turn, Agent("tools", "test-model", tools=tools), [])
    if expected is None:
        assert result["usage"] is None
    else:
        assert result["usage"]["input_tokens"] == expected
        assert result["usage"]["cached_tokens"] == 2


@pytest.mark.parametrize("valid", [True, False])
async def test_structured_output_uses_and_validates_the_schema(test_app, model_responses, valid):
    class Answer(BaseModel):
        answer: str

    model_responses.append(response({"answer": "Yes"} if valid else {"different": "field"}))
    agent = Agent("structured", "test-model", output_format=Answer)
    if valid:
        result = await run_in_workflow(test_app.responses_api.run_agent_turn, agent, [])
        assert result["result"] == {"answer": "Yes"}
    else:
        with pytest.raises(GenAIException, match="answer"):
            await run_in_workflow(test_app.responses_api.run_agent_turn, agent, [])
    schema = test_app.provider.calls[0]["request"]["text"]["format"]
    assert schema["type"] == "json_schema" and schema["strict"] is True
    assert schema["schema"]["required"] == ["answer"]
