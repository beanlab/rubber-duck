"""Read pytest outcomes and save experiment progress without duck-specific schemas."""

from dataclasses import asdict, dataclass, field
import json
import math
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

OUTCOME_PRIORITY = {"passed": 0, "xfailed": 1, "skipped": 2, "failed": 3, "error": 4}

@dataclass
class TestResult:
    nodeid: str
    outcome: str
    seconds: float
    metrics: dict[str, float] = field(default_factory=dict)
    properties: dict[str, object] = field(default_factory=dict)
    message: str = ""


@dataclass
class RunResult:
    candidate: str
    repetition: int
    directory: str
    exit_code: int | None = None
    error: str | None = "Run did not finish"
    collected: list[str] = field(default_factory=list)
    tests: list[TestResult] = field(default_factory=list)

    @property
    def complete(self):
        return (self.error is None and bool(self.collected)
                and set(self.collected) == {test.nodeid for test in self.tests}
                and all(test.outcome in {"passed", "failed"} for test in self.tests))


@dataclass
class ExperimentResults:
    name: str
    created_at: str
    source_commit: str | None
    tests: list[str]
    candidates: dict[str, str]
    repetitions: int
    runs: list[RunResult] = field(default_factory=list)


def _property_value(name: str, value: str):
    if name.startswith("metric."):
        return value
    try:
        decoded = json.loads(value)
    except json.JSONDecodeError as exception:
        if name == "evaluation":
            raise ValueError("Evaluation details must contain valid JSON") from exception
        return value
    if name == "evaluation":
        if not isinstance(decoded, list) or any(
            not isinstance(event, list) or len(event) != 2 or not isinstance(event[0], str)
            for event in decoded
        ):
            raise ValueError("Evaluation details must be label/value pairs")
        return [{"label": label, "value": content} for label, content in decoded]
    return decoded if isinstance(decoded, (dict, list)) else value


def read_test_results(path: Path) -> list[TestResult]:
    results = {}
    for case in ET.parse(path).iter("testcase"):
        properties = {p.attrib["name"]: _property_value(p.attrib["name"], p.attrib.get("value", ""))
                      for p in case.findall("properties/property")}
        nodeid = properties.pop("nodeid")
        metrics = {name.removeprefix("metric."): float(properties.pop(name))
                   for name in list(properties) if name.startswith("metric.")}
        if any(not math.isfinite(value) for value in metrics.values()):
            raise ValueError(f"Non-finite metric in {nodeid}")
        if "evaluation" in properties:
            properties = {"evaluation": properties.pop("evaluation"), **properties}
        problems = case.findall("error") or case.findall("failure") or case.findall("skipped")
        outcome = "passed"
        if problems:
            outcome = problems[0].tag
            outcome = {"failure": "failed", "skipped": "skipped", "error": "error"}[outcome]
            if outcome == "skipped" and problems[0].get("type") == "pytest.xfail":
                outcome = "xfailed"
        result = TestResult(nodeid, outcome, float(case.get("time", 0)), metrics, properties,
                            "\n".join(p.get("message", "") + "\n" + (p.text or "") for p in problems))
        if nodeid in results:
            # JUnit can emit separate call-failure and teardown-error records.
            previous = results[nodeid]
            previous.seconds += result.seconds
            previous.metrics.update(result.metrics)
            previous.properties.update(result.properties)
            previous.message += "\n" + result.message
            if OUTCOME_PRIORITY[outcome] > OUTCOME_PRIORITY[previous.outcome]:
                previous.outcome = outcome
        else:
            results[nodeid] = result
    return list(results.values())


def write_results(directory: Path, results: ExperimentResults) -> Path:
    path = directory / "results.json"
    temporary = directory / "results.tmp"
    temporary.write_text(json.dumps(asdict(results), indent=2, allow_nan=False, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)
    return path


def source_commit(root: Path) -> str | None:
    result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None
