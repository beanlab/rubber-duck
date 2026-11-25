"""Fixtures and scenario selection for live Discord conversation tests."""

import asyncio
import os
from pathlib import Path

import pytest
import yaml
from dotenv import load_dotenv

from evaluation.results import UsageCollector
from src.gen_ai.gen_ai import Agent
from src.utils.config_loader import load_configuration
from tests.e2e.application import DISCORD_STARTUP_TIMEOUT, run_discord_application
from .learner import TesterBot
from .usage import conversation_cost_report

TESTERBOT_DEBOUNCE_SECONDS = 4.0
TESTERBOT_TOKEN_ENV = "ACTOR_TOKEN"
TESTERBOT_MODEL = "gpt-5.6-luna"


@pytest.fixture(scope="session")
def anyio_backend():
    return "asyncio"


def require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        pytest.skip(f"{name} is required to run the tester bot e2e test.")
    return value


def get_rubber_duck_config_path(pytestconfig) -> Path:
    configured_path = pytestconfig.getoption("--config")
    if not configured_path:
        pytest.skip(
            "Copy local-testing-configs/discord.example.yaml to an ignored local "
            "config, fill in your Discord IDs, and pass --config <path>."
        )
    path = Path(configured_path)
    if not path.is_file():
        pytest.skip(f"--config must point to an existing config file: {path}")
    return path


@pytest.fixture(scope="session")
def rubber_duck_config_path(pytestconfig, tmp_path_factory):
    config = load_configuration(str(get_rubber_duck_config_path(pytestconfig)))
    directory = tmp_path_factory.mktemp("discord")
    config["sql"] = {"db_type": "sqlite", "database": str(directory / "conversations.db")}
    path = directory / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    return path


@pytest.fixture(scope="session")
def rubber_duck_config(rubber_duck_config_path):
    return load_configuration(str(rubber_duck_config_path))


@pytest.fixture(scope="session")
def duck_channel_id(rubber_duck_config):
    def find_channel_id(duck_name: str) -> int:
        matches = {
            channel["channel_id"]
            for server in rubber_duck_config["servers"].values()
            for channel in server["channels"].values()
            if channel.get("duck") == duck_name
            or isinstance(channel.get("duck"), dict)
            and duck_name in channel["duck"]
        }

        if not matches:
            pytest.skip(f"No channel configured for duck {duck_name}.")
        if len(matches) != 1:
            raise ValueError(
                f"Expected one channel configured for duck {duck_name}, "
                f"found {len(matches)}."
            )

        return int(next(iter(matches)))

    return find_channel_id


# Acquire the real application process through the shared workflow test driver.
@pytest.fixture(scope="session")
async def rubber_duck_run(rubber_duck_config_path, rubber_duck_config):
    load_dotenv()
    require_env("DISCORD_TOKEN")
    require_env("OPENAI_API_KEY")
    actor_token = require_env(TESTERBOT_TOKEN_ENV)
    async with run_discord_application(
        rubber_duck_config_path,
        int(rubber_duck_config["admin_settings"]["admin_channel_id"]),
        actor_token,
        container_names=rubber_duck_config.get("containers", {}),
    ) as process:
        yield process


@pytest.fixture
def report_conversation_cost(rubber_duck_config):
    return lambda testerbot: conversation_cost_report(testerbot, rubber_duck_config)


@pytest.fixture(scope="session")
async def testerbot(rubber_duck_run, rubber_duck_config):
    token = require_env(TESTERBOT_TOKEN_ENV)
    admin_channel_id = int(rubber_duck_config["admin_settings"]["admin_channel_id"])
    usage_collector = UsageCollector()

    bot = TesterBot(
        admin_channel_id=admin_channel_id,
        debounce_seconds=TESTERBOT_DEBOUNCE_SECONDS,
        agent=Agent(
            name="TestBot",
            prompt="",
            model=TESTERBOT_MODEL,
            tools=[],
            reasoning="low",
        ),
        record_usage=usage_collector.record_usage,
    )
    bot.usage_collector = usage_collector

    async with bot:
        bot_task = asyncio.create_task(bot.start(token))
        try:
            await asyncio.wait_for(
                bot.wait_until_ready(),
                timeout=DISCORD_STARTUP_TIMEOUT,
            )
        except TimeoutError:
            pytest.fail("Timed out waiting for testerbot to connect to Discord.")

        try:
            yield bot
        finally:
            await bot.close()
            bot_task.cancel()
            try:
                await bot_task
            except asyncio.CancelledError:
                pass
