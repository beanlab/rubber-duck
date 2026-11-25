"""Check provider request, response, and failure recording."""

import pytest

from .provider import RecordedResponses, ScriptedClient, response

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("fail", [False, True])
async def test_provider_recording(fail):
    result = ValueError("provider error") if fail else response("answer")
    provider = RecordedResponses(ScriptedClient([result]))
    request = {"model": "candidate", "input": [{"role": "user", "content": "question"}]}
    if fail:
        with pytest.raises(ValueError) as caught:
            await provider.create(**request)
        assert caught.value is result
        assert provider.calls[0]["error"] is result
    else:
        assert await provider.create(**request) is result
        assert provider.calls[0]["response"] is result
    request["input"].clear()
    assert provider.calls[0]["request"]["input"] == [{"role": "user", "content": "question"}]
