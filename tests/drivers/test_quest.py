"""Verify real Quest context, history selection, and cancellation."""

import asyncio

import pytest
from quest import step
from sqlalchemy import select

from src.storage.sql_quest import RecordModel
from .quest import run_in_workflow

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("persistent", [False, True], ids=["memory", "sql"])
async def test_workflow_failure_does_not_replay_into_next_call(test_app, persistent):
    options = {"sql_session": test_app.session} if persistent else {}

    async def operation(fail):
        if fail:
            raise ValueError("stage failed")
        return 42

    with pytest.raises(ValueError, match="stage failed"):
        await run_in_workflow(operation, True, **options)
    assert await run_in_workflow(operation, False, **options) == 42


@pytest.mark.parametrize("persistent", [False, True], ids=["memory", "sql"])
async def test_workflow_context_and_history(test_app, persistent):
    @step
    async def nested(value):
        return value

    async def operation(*, history):
        result = await nested(history)
        records = test_app.session.scalars(select(RecordModel).where(RecordModel.name.like("test-%"))).all()
        assert bool(records) == persistent
        return result

    options = {"sql_session": test_app.session} if persistent else {}
    assert await run_in_workflow(operation, history="input history", **options) == "input history"


async def test_workflow_timeout_cancels_operation():
    cancelled = asyncio.Event()

    async def operation():
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    with pytest.raises(TimeoutError):
        await run_in_workflow(operation, timeout=0.05)
    assert cancelled.is_set()
