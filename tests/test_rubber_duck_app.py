"""Admin and reaction routing complement the shared conversation journeys."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.rubber_duck_app import RubberDuckApp

pytestmark = pytest.mark.anyio


async def test_admin_messages_start_the_command_workflow():
    manager = SimpleNamespace(start_workflow=Mock(), send_event=AsyncMock())
    app = RubberDuckApp(99, {}, manager, SimpleNamespace(get_by_thread=Mock()))
    message = {"channel_id": 99, "message_id": 12, "content": "!help"}
    await app.route_message(message)
    manager.start_workflow.assert_called_once_with("command", "command-99-12", message)
    manager.send_event.assert_not_awaited()


@pytest.mark.parametrize("known", [False, True])
async def test_reactions_only_reach_known_workflow_aliases(known):
    manager = SimpleNamespace(has_workflow=Mock(return_value=known), send_event=AsyncMock())
    app = RubberDuckApp(99, {}, manager, None)
    await app.route_reaction("5️⃣", 123, 4)
    manager.has_workflow.assert_called_once_with("123")
    if known:
        manager.send_event.assert_awaited_once_with("123", "feedback", None, "put", ("5️⃣", 4))
    else:
        manager.send_event.assert_not_awaited()
