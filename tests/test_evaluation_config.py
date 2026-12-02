"""The experiment format selects pytest cases and existing application configs."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from evaluation.config import ExperimentSpecification, load_experiment_specification
from evaluation.experiment import ROOT, _specification_path


def test_examples_use_real_tests_and_application_configs():
    for path in (ROOT / "evaluation/configs").glob("*.yaml"):
        specification = load_experiment_specification(path)
        assert specification.repetitions >= 1
        assert all((ROOT / test.split("::")[0]).is_file() for test in specification.tests)
        assert all((ROOT / config).is_file() for config in specification.candidates.values())
    assert _specification_path("standard-duck-baseline") == ROOT / "evaluation/configs/standard-duck-baseline.yaml"
    assert _specification_path("custom/experiment.yaml") == Path("custom/experiment.yaml")


def test_invalid_experiments_are_rejected(tmp_path):
    valid = {"name": "example", "tests": ["tests/test_main.py"], "candidates": {"baseline": "production-config.yaml"}}
    for override in (
        {"tests": []}, {"tests": ["--help"]}, {"tests": ["a", "a"]}, {"tests": [" "]},
        {"candidates": {}}, {"candidates": {" ": "production-config.yaml"}},
        {"repetitions": 0}, {"timeout_seconds": float("nan")}, {"unknown": True},
    ):
        with pytest.raises(ValidationError):
            ExperimentSpecification.model_validate({**valid, **override})
    path = tmp_path / "broken.yaml"
    path.write_text("tests: [unfinished")
    with pytest.raises(ValueError, match="Invalid experiment YAML"):
        load_experiment_specification(path)
