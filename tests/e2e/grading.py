"""Grade a completed Discord conversation using the existing AI client."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from src.duck_protocols import DuckContext
from src.gen_ai.gen_ai import Agent, AIClient
from src.utils.config_types import HistoryType


class PostConversationAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reasoning: str
    status: Literal["pass", "fail"]


def format_history_for_assessor(history: list[HistoryType]) -> str:
    lines = []
    for item in history:
        if item.get("type") != "message":
            continue

        raw_content = item.get("content", "")
        if isinstance(raw_content, list):
            content = "\n".join(
                str(part.get("text", part)) if isinstance(part, dict) else str(part)
                for part in raw_content
            ).strip()
        else:
            content = str(raw_content).strip()

        if not content:
            continue

        role = str(item.get("role", "")).lower() or "unknown"
        role = {
            "user": "duck",
            "assistant": "tester",
        }.get(role, role)
        lines.append(f"{role}: {content}")

    return "\n\n".join(lines)


async def assess_conversation(
    *,
    ai_client: AIClient,
    history: list[HistoryType],
    assessor: Agent,
    ctx: DuckContext,
) -> PostConversationAssessment:
    return await ai_client.run_agent(
        ctx, assessor, format_history_for_assessor(history),
        output_format=PostConversationAssessment,
    )
