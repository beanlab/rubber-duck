"""Review queues reopen after context exit; crash durability is a known app gap."""

import pytest
from sqlalchemy.orm import Session

from src.storage.sql_quest import SqlBlobStorage
from src.utils.persistent_queue import PersistentQueue

pytestmark = pytest.mark.anyio


async def test_queue_reopens_after_a_clean_exit(test_app):
    storage = SqlBlobStorage("review-test", test_app.session)
    with PersistentQueue("10", storage) as queue:
        assert not queue
        queue.put({"conversation_id": 1})
        queue.put({"conversation_id": 2})
        assert len(queue) == 2
        assert queue.pop() == {"conversation_id": 1}
    with Session(test_app.session.get_bind()) as reopened:
        with PersistentQueue("10", SqlBlobStorage("review-test", reopened)) as queue:
            assert queue.pop() == {"conversation_id": 2}
            assert not queue
    with Session(test_app.session.get_bind()) as reopened:
        assert SqlBlobStorage("review-test", reopened).read_blob("10") == []


@pytest.mark.parametrize("operation", ["put", "pop"])
@pytest.mark.xfail(strict=True, reason="Production PersistentQueue checkpoints only on context exit; src changes are prohibited.")
async def test_queue_changes_are_durable_before_context_exit(test_app, operation):
    storage = SqlBlobStorage("durability-test", test_app.session)
    storage.write_blob("10", [1] if operation == "pop" else [])
    with PersistentQueue("10", storage) as queue:
        if operation == "pop":
            queue.pop()
        else:
            queue.put(1)
        with Session(test_app.session.get_bind()) as observer:
            persisted = SqlBlobStorage("durability-test", observer).read_blob("10")
        assert persisted == ([] if operation == "pop" else [1])
