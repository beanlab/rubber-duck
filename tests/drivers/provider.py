"""Script the provider boundary while retaining the real ResponsesAPI loop."""

from copy import deepcopy
import json

from openai.types.responses import Response
import pytest

PROVIDERS = [
    pytest.param("scripted", id="scripted"),
    pytest.param("live", id="live", marks=pytest.mark.prompt_eval),
]


def response(result, *, usage=True):
    """Build a real SDK response, including the structured-output wire format."""
    return Response.model_validate({
        "id": "resp-test", "object": "response", "created_at": 0,
        "model": "test-model", "parallel_tool_calls": False,
        "tool_choice": "auto", "tools": [],
        "output": [{
            "id": "msg-test", "type": "message", "role": "assistant",
            "status": "completed", "content": [{
                "type": "output_text", "annotations": [],
                "text": json.dumps(result) if isinstance(result, dict) else result,
            }],
        }],
        "usage": {
            "input_tokens": 10, "output_tokens": 5, "total_tokens": 15,
            "input_tokens_details": {"cached_tokens": 2},
            "output_tokens_details": {"reasoning_tokens": 1},
        } if usage else None,
    })


class ScriptedClient:
    def __init__(self, responses):
        self.responses = self
        self.script = responses
        self.position = 0

    async def create(self, **request):
        assert self.position < len(self.script), f"Unexpected provider request: {request}"
        result = self.script[self.position]
        self.position += 1
        if isinstance(result, BaseException):
            raise result
        return result

    def assert_complete(self):
        assert self.position == len(self.script), "Not all scripted provider responses were consumed"


class RecordedResponses:
    def __init__(self, client):
        self.responses = self
        self.client = client
        self.calls = []

    async def create(self, **request):
        call = {"request": deepcopy(request)}
        self.calls.append(call)
        try:
            result = await self.client.responses.create(**request)
        except Exception as error:
            call["error"] = error
            raise
        call["response"] = result
        return result
