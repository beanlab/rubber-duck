import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from openai import BadRequestError
from openai.types.responses import EasyInputMessage
from quest import step

from ...gen_ai.ai_responses import AIResponse, Agent, GenAIException, ResponsesAPI
from ...duck_protocols import DuckContext, DuckConversation, MessageHandler, MetricsHandler
from ...utils.config_types import HistoryType
from ...utils.message_utils import prepare_user_turn, remove_file_inputs, user_turns

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from ...metrics.feedback_manager import FeedbackManager
    from ...utils.python_exec_container import PythonExecContainer


def build_standard_agent(settings: dict[str, Any]) -> Agent:
    prompt = "\n".join(
        Path(prompt_file).read_text(encoding="utf-8")
        for prompt_file in settings["prompt_files"]
    )
    return Agent(
        name=settings["name"],
        model=settings["engine"],
        prompt=prompt,
        reasoning=settings.get("reasoning"),
    )


def build(
        name: str,
        settings: dict,
        *,
        message_handler: MessageHandler,
        metrics_handler: MetricsHandler,
        responses_api: ResponsesAPI,
        containers: dict[str, "PythonExecContainer"],
        sql_session: "Session",
        tool_configs: dict,
        feedback_manager: "FeedbackManager | None" = None,
) -> DuckConversation:
    return StandardDuckWorkflow(
        name=name,
        agent=build_standard_agent(settings["agent"]),
        responses_api=responses_api,
        typing=message_handler.typing,
        record_message=metrics_handler.record_message,
        record_usage=metrics_handler.record_usage,
        send_message=message_handler.send_text,
    )


class StandardDuckWorkflow:
    commands = []

    def __init__(
            self,
            name: str,
            agent: Agent,
            responses_api: ResponsesAPI,
            typing: Callable,
            record_message: Callable,
            record_usage: Callable,
            send_message: Callable,
    ):
        self.name = name
        self.tool_caches = []
        self._agent = agent
        self._responses_api = responses_api
        self._typing = typing
        self._record_message = step(record_message)
        self._record_usage = step(record_usage)
        self._send_message = step(send_message)

    async def _record_response(self, context: DuckContext, response: AIResponse):
        for output in response["outputs"]:
            output_type = output.get("type")
            if output_type == "message":
                await self._record_message(
                    context.guild_id,
                    context.conversation_id,
                    context.author_id,
                    "assistant",
                    json.dumps(output.get("content")),
                )
            elif output_type == "function_call_output":
                await self._record_message(
                    context.guild_id,
                    context.conversation_id,
                    context.author_id,
                    "function_call_output",
                    str(output),
                )

    def _retry_notifier(self, context: DuckContext):
        async def notify(delay_seconds: int):
            await self._send_message(
                context.thread_id,
                "I hit a temporary connection issue with an upstream server. "
                f"Retrying in {delay_seconds} seconds...",
            )

        return notify

    async def __call__(self, context: DuckContext):
        greeting = "Hello! How can I help you today?"
        await self._send_message(context.thread_id, greeting)

        history: list[HistoryType] = [
            EasyInputMessage(
                role="user",
                content="Hi",
                type="message",
            ).model_dump(),
            EasyInputMessage(
                role="assistant",
                content=greeting,
                type="message",
            ).model_dump()
        ]

        notify_retry = self._retry_notifier(context)
        async with user_turns(context.timeout) as receive:
            while True:
                messages = await receive()
                if not messages:
                    return history

                for message in messages:
                    await self._record_message(
                        context.guild_id,
                        context.conversation_id,
                        context.author_id,
                        "message",
                        json.dumps(message if message.get("files") else message["content"]),
                    )

                history.append(
                    EasyInputMessage.model_validate(
                        {"role": "user", "content": prepare_user_turn(messages), "type": "message"}
                    ).model_dump(exclude_none=True)
                )

                if any(message.get("files") for message in messages) and not any(
                    message["content"].strip() for message in messages
                ):
                    question = "What would you like me to do with your upload?"
                    await self._send_message(context.thread_id, question)
                    history.append(EasyInputMessage(role="assistant", content=question, type="message").model_dump())
                    await self._record_message(context.guild_id, context.conversation_id, context.author_id,
                                               "assistant", json.dumps(question))
                    continue

                async with self._typing(context.thread_id):
                    try:
                        response = await self._responses_api.run_agent_turn(self._agent, history, notify_retry)
                    except GenAIException as error:
                        if not isinstance(error.exception, BadRequestError) or not remove_file_inputs(history):
                            raise
                        await self._send_message(context.thread_id,
                            "I couldn't process that upload. Please try another format or paste its relevant contents.")
                        continue

                await self._record_response(context, response)
                history.extend(response["outputs"])

                if response["usage"]:
                    await self._record_usage(
                        context.guild_id,
                        context.parent_channel_id,
                        context.conversation_id,
                        context.author_id,
                        response["usage"]["model"],
                        response["usage"]["input_tokens"],
                        response["usage"]["output_tokens"],
                        response["usage"]["cached_tokens"],
                        response["usage"]["reasoning_tokens"],
                    )

                result = response["result"]
                if result:
                    await self._send_message(context.thread_id, str(result))
