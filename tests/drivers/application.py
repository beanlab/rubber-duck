"""Drive production application components with real Quest and disposable SQL."""

import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
import re
import signal

from quest import WorkflowManager
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.conversation.threads import SetupConversationThread
from src.duck_orchestrator import DuckOrchestrator
from src.duck_protocols import DuckContext
from src.gen_ai.ai_responses import ResponsesAPI
from src.metrics.feedback_manager import FeedbackManager
from src.main import _build_duck
from src.rubber_duck_app import RubberDuckApp
from src.storage.serializer import workflow_serializer
from src.storage.sql_conversations import ConversationThreadModel, SQLConversationStore
from src.storage.sql_metrics import SQLMetricsHandler
from src.storage.sql_quest import QuestRecordBase, SqlBlobStorage, create_sql_manager
from src.utils.persistent_queue import PersistentQueue
from .messages import MemoryMessages
from .provider import RecordedResponses

STARTED = "*A new conversation has started.*"
ENDED = "*This conversation has ended.*"


@dataclass
class ConversationResult:
    context: DuckContext
    workflow_id: str
    turns: list[list[dict]] = field(default_factory=list)
    calls: list[dict] = field(default_factory=list)
    notices: list[dict] = field(default_factory=list)

    @property
    def deliveries(self):
        return [event for turn in self.turns for event in turn]

    @property
    def successful_calls(self):
        return [call for call in self.calls if "response" in call]


@dataclass
class Application:
    config: dict
    messages: MemoryMessages
    provider: RecordedResponses
    responses_api: ResponsesAPI
    session: Session
    metrics: SQLMetricsHandler
    conversations: SQLConversationStore
    feedback: FeedbackManager
    manager: WorkflowManager
    router: RubberDuckApp
    ducks: dict
    containers: dict
    channel_configs: dict

    def message(self, channel_id, content, *, author_id=3):
        return {
            "guild_id": 1, "channel_id": channel_id, "channel_name": "test",
            "author_id": author_id, "author_name": "student",
            "author_mention": f"<@{author_id}>", "content": content,
            "message_id": next(self.messages.ids), "files": [],
        }


@asynccontextmanager
async def open_environment(config, directory, *, client, containers=None, channel_configs=None):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    config = deepcopy(config)
    config["sql"] = {"db_type": "sqlite", "database": str(directory / "application.sqlite")}
    if channel_configs is None:
        channel_configs = {10: {"channel_id": 10, "timeout": 0.5}}
    engine = create_engine(f"sqlite:///{config['sql']['database']}")
    previous_handler = signal.getsignal(signal.SIGINT)
    try:
        with Session(engine) as session:
            messages = MemoryMessages()
            provider = RecordedResponses(client)
            api = ResponsesAPI(config["ai_completion_retry_protocol"], provider)
            metrics = SQLMetricsHandler(session)
            conversations = SQLConversationStore(session)
            QuestRecordBase.metadata.create_all(session.connection())
            with PersistentQueue("10", SqlBlobStorage("conversation-queues", session)) as review_queue:
                feedback = FeedbackManager({10: review_queue})
                ducks = {}
                orchestrator = DuckOrchestrator(
                    SetupConversationThread(messages.create_thread, messages.send_text, conversations),
                    messages.send_text, messages.add_reaction, ducks,
                    feedback.remember_conversation,
                )
                workflows = {"duck-orchestrator": orchestrator}
                async with create_sql_manager(
                    "test", workflows.__getitem__, session, serializer=workflow_serializer,
                ) as manager:
                    app = Application(
                        config=config, messages=messages, provider=provider,
                        responses_api=api, session=session, metrics=metrics,
                        conversations=conversations, feedback=feedback, manager=manager,
                        router=RubberDuckApp(99, channel_configs, manager, conversations),
                        ducks=ducks, containers=containers or {}, channel_configs=channel_configs,
                    )
                    try:
                        yield app
                    finally:
                        async with asyncio.timeout(10):
                            for thread_id in session.scalars(select(ConversationThreadModel.thread_id)).all():
                                if manager.has_workflow(str(thread_id)):
                                    await orchestrator.stop_conversation(thread_id)
                            # Let Quest's completion callbacks finish before disposing SQL.
                            while manager.get_workflow_metrics():
                                await asyncio.sleep(0)
    finally:
        signal.signal(signal.SIGINT, previous_handler)
        engine.dispose()


def build_duck(app, name, *, channel_id=10):
    definition = app.config["ducks"][name]
    duck = _build_duck(
        name, deepcopy(definition), app.config, message_handler=app.messages,
        metrics_handler=app.metrics, responses_api=app.responses_api,
        containers=app.containers, sql_session=app.session,
        feedback_manager=app.feedback,
    )
    app.ducks[channel_id] = duck
    return duck


def verify_candidate(expected, observed):
    for name, value in expected.items():
        if name not in observed or observed[name] != value:
            raise AssertionError(f"Candidate {name}: expected {value!r}, observed {observed.get(name)!r}")


async def wait_for_turn(app, workflow_id, *, after_event, channel_id=None, queue_name="messages", timeout=120):
    async with asyncio.timeout(timeout):
        while True:
            events = app.messages.events[after_event:]
            if channel_id is not None:
                events = [event for event in events if event["channel_id"] == channel_id]
            errors = [event for event in events if event["kind"] == "text" and "😵 **Error code" in event["text"]]
            if errors:
                raise AssertionError(f"Application workflow failed: {errors}")
            if not app.manager.has_workflow(workflow_id):
                raise AssertionError("Conversation ended before becoming ready for another turn")
            resources = await app.manager.get_resources(workflow_id, None)
            typing = app.messages.typing_channels if channel_id is None else channel_id in app.messages.typing_channels
            if events and (queue_name, None) in resources and not typing:
                return [event for event in events if event["kind"] in {"text", "table", "image", "attachment"}]
            await asyncio.sleep(0.001)


async def start_conversation(app, duck, *, channel_id=10, author_id=3, ready_queue="messages"):
    app.ducks[channel_id] = duck
    opener = app.message(channel_id, "hello duck", author_id=author_id)
    workflow_id = f"duck-{channel_id}-{opener['message_id']}"
    cursor = len(app.messages.events)
    await app.router.route_message(opener)
    async with asyncio.timeout(10):
        while (mapping := app.conversations.get(1, author_id, channel_id)) is None:
            await asyncio.sleep(0.001)
    await wait_for_turn(app, workflow_id, after_event=cursor, channel_id=mapping.thread_id, queue_name=ready_queue)
    marker = next(event for event in app.messages.events[cursor:]
                  if event.get("text") == STARTED and event["channel_id"] == mapping.thread_id)
    result = ConversationResult(
        DuckContext(1, channel_id, author_id, opener["author_mention"], opener["content"], marker["id"], mapping.thread_id,
                    app.channel_configs[channel_id].get("timeout", 60)),
        workflow_id,
    )
    return result


async def wait_for_completion(app, result):
    async with asyncio.timeout(3):
        while app.manager.has_workflow(result.workflow_id):
            await asyncio.sleep(0.001)


async def send_turn(app, result, text):
    cursor = len(app.messages.events)
    call_cursor = len(app.provider.calls)
    await app.router.route_message(app.message(result.context.thread_id, text, author_id=result.context.author_id))
    deliveries = await wait_for_turn(app, result.workflow_id, after_event=cursor, channel_id=result.context.thread_id)
    calls = app.provider.calls[call_cursor:]
    notices = []
    if any("error" in call for call in calls):
        notices = [event for event in deliveries if event["kind"] == "text" and re.fullmatch(
            r"I hit a temporary connection issue with an upstream server\. Retrying in \d+ seconds\.\.\.",
            event["text"],
        )]
    result.notices.extend(notices)
    deliveries = [event for event in deliveries if event not in notices]
    result.turns.append(deliveries)
    result.calls.extend(calls)
    return deliveries


async def run_conversation(app, duck, turns):
    result = await start_conversation(app, duck)
    for text in turns:
        await send_turn(app, result, text)
    return result
