"""Offline checks for Discord driving and application-process cleanup."""

import signal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import docker
import pytest

from tests.e2e.conftest import get_rubber_duck_config_path, rubber_duck_config_path
from src.utils.config_loader import load_configuration
from tests.e2e.application import remove_discord_container, run_discord_application, stop_process


def test_discord_requires_an_explicit_config():
    config = SimpleNamespace(getoption=lambda name: None)
    with pytest.raises(pytest.skip.Exception, match="--config"):
        get_rubber_duck_config_path(config)


def test_shared_discord_config_resolves_test_channels_and_production_ducks():
    config = load_configuration(str(Path(__file__).with_name("config.yaml")))
    channels = [channel for server in config["servers"].values() for channel in server["channels"].values()]
    assert {channel["duck"] for channel in channels} == {"standard-rubber-duck", "stats-duck", "cs-stats-duck"}
    assert all(isinstance(channel["channel_id"], int) and channel["timeout"] <= 30 for channel in channels)
    factory_names = {
        config["ducks"][channel["duck"]]["duck-factory"]
        for channel in channels
    }
    assert all(
        config["duck-factories"][name]["builder"].startswith("src.workflows.")
        for name in factory_names
    )
    sandbox, = config["containers"].values()
    assert sandbox["resources"] == [{"source": "datasets/", "target": "/home/sandbox/datasets/"}]


def test_discord_config_uses_a_fresh_database(tmp_path, tmp_path_factory):
    original = tmp_path / "personal.yaml"
    database = tmp_path / "existing.db"
    database.write_bytes(b"old database")
    original.write_text(f"sql:\n  db_type: sqlite\n  database: {database}\nservers: {{}}\n")
    config = SimpleNamespace(getoption=lambda name: str(original))
    first = rubber_duck_config_path.__wrapped__(config, tmp_path_factory)
    second = rubber_duck_config_path.__wrapped__(config, tmp_path_factory)
    first_config = load_configuration(str(first))
    second_config = load_configuration(str(second))
    assert first_config["sql"]["database"] != second_config["sql"]["database"]
    assert first_config["sql"]["database"] == str(first.parent / "conversations.db")
    assert not (first.parent / "conversations.db").exists()
    assert database.read_bytes() == b"old database"
    assert str(database) in original.read_text()


@pytest.mark.anyio
async def test_discord_startup_failure_cleans_up_application(monkeypatch, tmp_path):
    listener = AsyncMock()
    listener.__aenter__.return_value = listener
    listener.fetch_channel.side_effect = RuntimeError("channel unavailable")
    process = Mock()
    terminate = Mock()
    unregister = Mock()
    client = Mock()
    client.containers.list.return_value = []
    monkeypatch.setattr("tests.e2e.application.docker.from_env", Mock(return_value=client))
    monkeypatch.setattr("discord.Client", Mock(return_value=listener))
    monkeypatch.setattr("tests.e2e.application.subprocess.Popen", Mock(return_value=process))
    monkeypatch.setattr("tests.e2e.application.register_discord_process_cleanup", Mock())
    monkeypatch.setattr("tests.e2e.application.unregister_discord_process_cleanup", unregister)
    monkeypatch.setattr("tests.e2e.application.stop_process", terminate)
    with pytest.raises(RuntimeError, match="channel unavailable"):
        async with run_discord_application(tmp_path / "config.yaml", 99, "unused", ("owned-sandbox",)):
            pytest.fail("Startup should have failed before yielding")
    terminate.assert_called_once_with(process)
    unregister.assert_called_once_with(process)
    client.containers.get.assert_called_once_with("owned-sandbox")
    client.containers.get.return_value.remove.assert_called_once_with(force=True)
    client.close.assert_called_once()


@pytest.mark.anyio
async def test_discord_leaves_existing_containers_untouched(monkeypatch, tmp_path):
    client = Mock()
    client.containers.list.return_value = [SimpleNamespace(name="existing-sandbox")]
    launch = Mock()
    monkeypatch.setattr("tests.e2e.application.docker.from_env", Mock(return_value=client))
    monkeypatch.setattr("tests.e2e.application.subprocess.Popen", launch)
    with pytest.raises(RuntimeError, match="already in use"):
        async with run_discord_application(tmp_path / "config.yaml", 99, "unused", ("existing-sandbox",)):
            pytest.fail("An existing container must prevent application startup")
    launch.assert_not_called()
    client.containers.get.assert_not_called()
    client.close.assert_called_once()


def test_discord_cleanup_accepts_an_already_removed_container():
    client = Mock()
    client.containers.get.side_effect = docker.errors.NotFound("already removed")
    remove_discord_container(client, "owned-sandbox")






def test_discord_application_gets_a_graceful_interrupt(monkeypatch):
    process = Mock(pid=123)
    process.poll.return_value = None
    kill = Mock()
    monkeypatch.setattr("tests.e2e.application.os.killpg", kill)
    stop_process(process)
    kill.assert_called_once_with(123, signal.SIGINT)
    process.wait.assert_called_once_with(timeout=10)
