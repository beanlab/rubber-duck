import asyncio
from collections.abc import Iterable
from datetime import datetime, timedelta

from ...metrics.feedback_manager import FeedbackManager
from ...utils.config_types import CHANNEL_ID, ServerConfig
from ...utils.logger import duck_logger
from ...utils.protocols import SendMessage

CONVERSATION_REVIEW_FACTORY = (
    "src.workflows.conversation_review.conversation_review_workflow:ConversationReviewWorkflow"
)
FEEDBACK_CHECK_HOUR = 9
FEEDBACK_CHECK_MINUTE = 0


class FeedbackNotifier:

    def __init__(
        self,
        feedback_manager: FeedbackManager,
        send_message: SendMessage,
        server_configs: Iterable[ServerConfig],
    ):
        self._feedback_manager = feedback_manager
        self._send_message = send_message
        self._feedback_mapping = self._build_feedback_mapping(server_configs)

    async def start(self) -> None:
        duck_logger.info("Starting feedback notifier")

        while True:
            now = datetime.now()
            next_run = now.replace(
                hour=FEEDBACK_CHECK_HOUR,
                minute=FEEDBACK_CHECK_MINUTE,
                second=0,
                microsecond=0,
            )
            if now >= next_run:
                next_run += timedelta(days=1)

            sleep_seconds = (next_run - now).total_seconds()
            duck_logger.debug(f"Next feedback check scheduled for {next_run}")
            await asyncio.sleep(sleep_seconds)
            await self._check_feedback()

    async def _check_feedback(self) -> None:
        duck_logger.debug("Checking feedback")

        for review_channel_id, target_channel_ids in self._feedback_mapping.items():
            total_pending = sum(
                self._feedback_manager.get_length(channel_id)
                for channel_id in target_channel_ids
            )
            if total_pending == 0:
                continue

            duck_logger.debug(
                f"Review channel {review_channel_id} has "
                f"{total_pending} total pending feedback items."
            )
            await self._send_message(
                review_channel_id,
                "There are currently "
                f"{total_pending} feedback items pending review across all target channels.",
            )

    @staticmethod
    def _build_feedback_mapping(
        server_configs: Iterable[ServerConfig],
    ) -> dict[CHANNEL_ID, list[CHANNEL_ID]]:
        feedback_mapping: dict[CHANNEL_ID, list[CHANNEL_ID]] = {}

        for server_config in server_configs:
            for channel_config in server_config["channels"].values():
                duck_config = channel_config.get("duck")
                if not isinstance(duck_config, dict):
                    continue

                factory: object = duck_config.get("builder")
                if factory != CONVERSATION_REVIEW_FACTORY:
                    continue

                review_channel_id = channel_config["channel_id"]
                settings: object = duck_config.get("settings")
                if not isinstance(settings, dict):
                    raise ValueError(
                        f"No settings found for conversation review channel "
                        f"{review_channel_id}"
                    )

                target_values: object = settings.get("target_channel_ids")
                if not isinstance(target_values, list):
                    raise ValueError(
                        f"No target channels found for conversation review channel "
                        f"{review_channel_id}"
                    )

                target_channel_ids: list[CHANNEL_ID] = []
                for target_value in target_values:
                    target_id: object = target_value
                    if type(target_id) is not int:
                        raise ValueError(
                            f"Invalid target channel ID in conversation review "
                            f"channel {review_channel_id}: {target_id!r}"
                        )
                    target_channel_ids.append(target_id)

                if not target_channel_ids:
                    raise ValueError(
                        f"No target channels found for conversation review channel "
                        f"{review_channel_id}"
                    )

                feedback_mapping[review_channel_id] = target_channel_ids
                duck_logger.debug(
                    f"Mapped review channel {review_channel_id} to "
                    f"{len(target_channel_ids)} target channels"
                )

        return feedback_mapping
