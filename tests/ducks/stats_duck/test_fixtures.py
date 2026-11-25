"""Check Stats-owned prompt staging and sandbox setup."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from src.duck_protocols import DuckContext
from tests.drivers.application import verify_candidate
from tests.drivers.quest import run_in_workflow
from tests.drivers.python_execution import LocalPython
from tests.drivers.provider import response
from .fixtures import build_stats_duck

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("stage, operation, args, result", [
    ("decision", "_decide", [[]], {"analysis_requested": False, "analysis_description": None, "missing_information": "dataset"}),
    ("order", "_order_from_menu", ["List datasets"], {"action": "list_datasets", "data": None}),
    ("coder", "_generate_code", [{"data": "cereal.csv", "analysis": "mean", "args": {}}], "print(140)"),
    ("clarification", "_help_user_towards_a_decision", [[], "dataset"], "Which dataset?"),
])
async def test_prompt_overrides(test_app, model_responses, tmp_path, stage, operation, args, result):
    from src.workflows.stats_duck import stats_duck_workflow

    production_directory = stats_duck_workflow.PROMPT_DIRECTORY
    base = tmp_path / "base.md"
    override = tmp_path / f"{stage}.md"
    base.write_text("BASE PROMPT CANDIDATE")
    override.write_text(f"STAGE CANDIDATE {stage}")
    original = deepcopy(test_app.config)
    settings = test_app.config["ducks"]["stats-duck"]["settings"]
    settings["agent"]["prompt_files"] = [str(base)]
    settings["stage_prompt_files"] = {stage: str(override)}
    test_app.containers["stats-python-sandbox"] = LocalPython(tmp_path, [])
    duck = build_stats_duck(test_app)
    assert stats_duck_workflow.PROMPT_DIRECTORY == production_directory
    model_responses.append(response(result))
    context = DuckContext(1, 10, 3, "<@3>", "", 4, 5, 1)
    await run_in_workflow(getattr(duck, operation), context, *args, sql_session=test_app.session)
    request = test_app.provider.calls[0]["request"]
    verify_candidate({"model": settings["agent"]["engine"]}, request)
    assert "BASE PROMPT CANDIDATE" in request["instructions"]
    assert f"STAGE CANDIDATE {stage}" in request["instructions"]
    assert "stage_prompt_files" not in original["ducks"]["stats-duck"]["settings"]


async def test_invalid_prompt_stage(test_app, tmp_path):
    test_app.config["ducks"]["stats-duck"]["settings"]["stage_prompt_files"] = {"typo": "prompt.md"}
    test_app.containers["stats-python-sandbox"] = LocalPython(tmp_path, [])
    with pytest.raises(ValueError, match="Unknown Stats prompt stages"):
        build_stats_duck(test_app)


@pytest.mark.parametrize("filename", ["", "   ", None, []])
async def test_invalid_prompt_file(test_app, tmp_path, filename):
    test_app.config["ducks"]["stats-duck"]["settings"]["stage_prompt_files"] = {"decision": filename}
    test_app.containers["stats-python-sandbox"] = LocalPython(tmp_path, [])
    with pytest.raises(ValueError, match="nonempty path"):
        build_stats_duck(test_app)


@pytest.mark.parametrize("failure_point", ["staging", "builder", "body"])
async def test_docker_fixture_cleanup(test_app, tmp_path, monkeypatch, failure_point):
    from unittest.mock import Mock
    from docker.errors import NotFound

    from src.utils.python_exec_container import PythonExecContainer
    import tests.ducks.stats_duck.fixtures as fixtures

    client = Mock()
    container = client.containers.run.return_value
    client.containers.get.side_effect = NotFound("unused test container name")
    monkeypatch.setattr("docker.from_env", lambda: client)

    def stage_files(_sandbox):
        if failure_point == "staging":
            raise RuntimeError("staging failed")

    def fail_builder(_app):
        raise RuntimeError("builder failed")

    monkeypatch.setattr(PythonExecContainer, "_stage_files", stage_files)
    if failure_point == "builder":
        monkeypatch.setattr(fixtures, "build_stats_duck", fail_builder)
    request = SimpleNamespace(node=SimpleNamespace(get_closest_marker=lambda _name: True))
    fixture = fixtures.stats_duck.__wrapped__(test_app, tmp_path, object(), request)
    with pytest.raises(RuntimeError, match=f"{failure_point} failed"):
        next(fixture)
        fixture.throw(RuntimeError("body failed"))
    container.stop.assert_called_once()
    container.remove.assert_called_once()
    assert client.close.called
