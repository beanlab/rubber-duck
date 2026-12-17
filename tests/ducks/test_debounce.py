"""Typing holds a message burst until a follow-up arrives or activity expires."""

import asyncio

import pytest

from src.utils import message_utils
from tests.drivers.application import start_conversation, wait_for_turn

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize('follow_up', [False, True])
async def test_debounce(test_app, duck, model_responses, reply_script, monkeypatch, follow_up):
    monkeypatch.setattr(message_utils, 'DEBOUNCE_SECONDS', 0.15)
    monkeypatch.setattr(message_utils, 'TYPING_TIMEOUT_SECONDS', 1.2)
    result = await start_conversation(test_app, duck)
    model_responses.extend(reply_script())
    cursor = len(test_app.messages.events)
    message = test_app.message(result.context.thread_id, 'Read my file.')
    message['files'] = [{'filename': 'notes.txt', 'url': 'https://example.test/notes.txt'}]
    await test_app.router.route_message(message)
    await asyncio.sleep(0.08)
    await test_app.router.route_typing(result.context.thread_id, result.context.author_id)
    await asyncio.sleep(0.18)
    assert not test_app.provider.calls
    if follow_up:
        await test_app.router.route_message(test_app.message(result.context.thread_id, 'More context.'))
    # A submitted follow-up must release the typing hold; only abandoned drafts expire.
    async with asyncio.timeout(0.6 if follow_up else 3):
        await wait_for_turn(test_app, result.workflow_id, after_event=cursor, channel_id=result.context.thread_id)
    inputs = test_app.provider.calls[0]['request']['input']
    if duck.name == 'standard-rubber-duck':
        inputs = inputs[2:]
    user_message, = inputs
    assert user_message['role'] == 'user'
    assert user_message['content'][0]['text'] == ('Read my file.\n\nMore context.' if follow_up else 'Read my file.')
    assert user_message['content'][-1]['type'] == 'input_file'
