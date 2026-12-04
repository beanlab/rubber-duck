"""Run isolated calls with real Quest execution and optional SQL history."""

import asyncio
from uuid import uuid4

from quest import Historian, PersistentHistory

from src.storage.serializer import workflow_serializer
from src.storage.sql_quest import SqlBlobStorage


async def run_in_workflow(operation, *args, sql_session=None, timeout=120, **kwargs):
    """Run an async operation inside Quest; SQL history is opt-in."""
    # Keep arbitrary operation results out of SQL; individual production steps persist normally.
    result = None
    failure = None

    async def execute():
        nonlocal result, failure
        try:
            result = await operation(*args, **kwargs)
        except Exception as error:
            # Quest leaves an unobserved fatal future when its root workflow raises.
            failure = error

    workflow_id = f"test-{uuid4().hex}"
    history = PersistentHistory(workflow_id, SqlBlobStorage(workflow_id, sql_session)) if sql_session is not None else []
    historian = Historian(workflow_id, execute, history, serializer=workflow_serializer)
    async with asyncio.timeout(timeout):
        await historian.run()
    if failure is not None:
        raise failure
    return result
