"""Inputs for running the same pytest cases against named candidates."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator
import yaml


class ExperimentSpecification(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1)
    tests: list[str] = Field(min_length=1)
    candidates: dict[str, Path] = Field(min_length=1)
    repetitions: int = Field(default=1, ge=1)
    timeout_seconds: float = Field(default=600, gt=0, allow_inf_nan=False)
    output_directory: Path | None = None

    @field_validator("tests")
    @classmethod
    def validate_tests(cls, tests):
        if len(tests) != len(set(tests)) or any(not test.strip() or test.startswith("-") for test in tests):
            raise ValueError("tests must contain unique pytest paths or node IDs")
        return tests

    @field_validator("candidates")
    @classmethod
    def validate_candidates(cls, candidates):
        if any(not name.strip() for name in candidates):
            raise ValueError("Each candidate needs a name")
        return candidates


def load_experiment_specification(path: Path) -> ExperimentSpecification:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exception:
        raise ValueError(f"Invalid experiment YAML: {exception}") from exception
    return ExperimentSpecification.model_validate(data)
