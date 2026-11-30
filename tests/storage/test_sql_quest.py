"""Production SQL manager and serializer resume a suspended message queue."""

import asyncio
import signal

from quest import alias, queue, step
import pytest
from sqlalchemy.orm import Session

from src.main import create_workflow_manager

pytestmark = pytest.mark.anyio


async def test_sql_manager_resumes_a_suspended_workflow(test_app):
    executed = []

    @step
    async def prepare():
        executed.append("prepare")
        return "saved value"

    async def workflow():
        value = await prepare()
        async with alias("saved-thread"), queue("messages", None) as messages:
            return value, await messages.get()

    previous_handler = signal.getsignal(signal.SIGINT)
    try:
        for reopening in [False, True]:
            with Session(test_app.session.get_bind()) as session:
                async with create_workflow_manager(session, {"resume-test": workflow}) as manager:
                    if not reopening:
                        manager.start_workflow("resume-test", "saved-workflow")
                    async with asyncio.timeout(3):
                        while ("messages", None) not in await manager.get_resources("saved-workflow", None):
                            await asyncio.sleep(0.001)
                    assert manager.has_workflow("saved-thread")
                    if reopening:
                        await manager.send_event("saved-thread", "messages", None, "put", "continue")
                        async with asyncio.timeout(3):
                            assert await manager.get_workflow_result("saved-workflow") == ("saved value", "continue")
                            while manager.get_workflow_metrics():
                                await asyncio.sleep(0.001)
        assert executed == ["prepare"]
    finally:
        signal.signal(signal.SIGINT, previous_handler)
