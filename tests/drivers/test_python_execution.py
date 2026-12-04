"""Check the boundary between trusted local code and live-generated code."""

import pytest

from .python_execution import LocalPython

pytestmark = pytest.mark.anyio


async def test_live_code_cannot_execute_locally(tmp_path):
    sandbox = LocalPython(tmp_path, [], allow_execution=False)
    with pytest.raises(AssertionError, match="Live model-generated code requires"):
        await sandbox.run_code("raise RuntimeError('must not execute')")
    assert not sandbox.executions
