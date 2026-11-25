"""Shared application and provider fixtures for duck and driver tests."""

from copy import deepcopy
import os
from pathlib import Path

from dotenv import load_dotenv
from openai import AsyncOpenAI
import pytest

from src.utils.config_loader import load_configuration
from .application import open_environment
from .provider import ScriptedClient

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def model_responses():
    return []


@pytest.fixture
async def provider_client(request, model_responses):
    if getattr(request, "param", "scripted") == "live":
        load_dotenv()
        if not os.getenv("OPENAI_API_KEY"):
            pytest.skip("OPENAI_API_KEY is required for live prompt evaluations")
        async with AsyncOpenAI(timeout=60, max_retries=0) as client:
            yield client
    else:
        client = ScriptedClient(model_responses)
        yield client
        client.assert_complete()


@pytest.fixture
def application_config(pytestconfig):
    path = pytestconfig.getoption("--config") or ROOT / "production-config.yaml"
    config = deepcopy(load_configuration(str(path)))
    config["ai_completion_retry_protocol"] = {"max_retries": 1, "delay": 0, "backoff": 1}
    return config


@pytest.fixture
async def test_app(application_config, tmp_path, provider_client):
    async with open_environment(application_config, tmp_path, client=provider_client) as app:
        yield app
