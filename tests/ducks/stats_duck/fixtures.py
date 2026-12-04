"""Stats-owned dataset staging and production workflow construction."""

from contextlib import ExitStack
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import pytest

from tests.drivers.application import build_duck
from tests.drivers.provider import ScriptedClient
from src.workflows.stats_duck import stats_duck_workflow


def build_stats_duck(app):
    overrides = app.config["ducks"]["stats-duck"]["settings"].get("stage_prompt_files", {})
    if not overrides:
        return build_duck(app, "stats-duck")
    stages = {"decision", "order", "coder", "clarification"}
    if overrides.keys() - stages:
        raise ValueError(f"Unknown Stats prompt stages: {sorted(overrides.keys() - stages)}")
    for stage, filename in overrides.items():
        if not isinstance(filename, str) or not filename.strip():
            raise ValueError(f"Prompt file for {stage} must be a nonempty path")
    with TemporaryDirectory(prefix="stats-prompts-") as directory:
        for stage in stages:
            source = Path(overrides[stage]) if stage in overrides else stats_duck_workflow.PROMPT_DIRECTORY / f"{stage}.md"
            (Path(directory) / f"{stage}.md").write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
        with patch.object(stats_duck_workflow, "PROMPT_DIRECTORY", Path(directory)):
            return build_duck(app, "stats-duck")


@pytest.fixture
def stats_duck(test_app, tmp_path, provider_client, request):
    from tests.drivers.python_execution import LocalPython, RecordedSandbox

    dataset_dir = tmp_path / "datasets"
    dataset_dir.mkdir()
    datasets = []
    for filename, name, csv_text, columns in [
        ("cereal.csv", "Cereal Nutrition Data", "cereal,calories\nA,100\nB,120\nC,200\n", ["cereal", "calories"]),
        ("restaurant_nutrition.csv", "Restaurant Nutrition Data", "item,calories\nX,400\nY,600\nZ,800\n", ["item", "calories"]),
    ]:
        dataset = dataset_dir / filename
        dataset.write_text(csv_text)
        dataset.with_suffix(".meta.json").write_text(json.dumps({
            "dataset_name": name, "columns": [{"col_name": column} for column in columns],
        }))
        datasets.append({
            "filename": filename, "dataset_name": name, "path": str(dataset),
            "description": f"Dataset name: {name}\nColumns: {', '.join(columns)}\n",
        })
    with ExitStack() as resources:
        scripted = isinstance(provider_client, ScriptedClient)
        if scripted or not request.node.get_closest_marker("docker"):
            sandbox = LocalPython(tmp_path, datasets, allow_execution=scripted)
        else:
            import docker
            from src.utils.python_exec_container import PythonExecContainer

            definition = test_app.config["containers"]["stats-python-sandbox"]
            try:
                client = docker.from_env()
                resources.callback(client.close)
                client.ping()
                client.images.get(definition["image"])
            except docker.errors.DockerException as error:
                pytest.skip(f"Live Stats execution requires Docker and its configured image: {error}")
            sandbox = PythonExecContainer(
                definition["image"], f"stats-test-{uuid4().hex}",
                [{"source": f"{dataset_dir}/", "target": "/home/sandbox/datasets/"}],
                definition["settings"],
            )
            resources.callback(sandbox._client.close)
            resources.callback(sandbox.__exit__, None, None, None)
            sandbox = sandbox.__enter__()
            sandbox = RecordedSandbox(sandbox)
        test_app.containers["stats-python-sandbox"] = sandbox
        yield build_stats_duck(test_app)
