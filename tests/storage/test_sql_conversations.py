"""Thread mappings survive a new SQL session and preserve ownership."""

import pytest
from sqlalchemy.orm import Session

from src.conversation.conversations import ConversationThread
from src.storage.sql_conversations import SQLConversationStore

pytestmark = pytest.mark.anyio


async def test_thread_mapping_survives_reopen(test_app):
    expected = ConversationThread(1, 3, 10, 100)
    test_app.conversations.add(expected)
    with Session(test_app.session.get_bind()) as reopened:
        store = SQLConversationStore(reopened)
        assert store.get(1, 3, 10) == expected
        assert store.get_by_thread(100) == expected
        assert store.get(1, 4, 10) is None
        assert store.get(1, 3, 20) is None
        assert store.get(2, 3, 10) is None
