"""Show test-owned evaluation details and preserve pytest identities and outcomes."""

import json
from pathlib import Path

import pytest

from evaluation.results import OUTCOME_PRIORITY

EVALUATION_PREFIX = "@@evaluation:"
_REPORTS = {}


def pytest_collection_modifyitems(items):
    for item in items:
        item.user_properties.append(("nodeid", item.nodeid))


def pytest_collection_finish(session):
    output = session.config.getoption("xmlpath")
    if output:
        Path(output).with_suffix(".collection.json").write_text(
            json.dumps([item.nodeid for item in session.items]), encoding="utf-8",
        )


def display(label, value):
    print("\n" + EVALUATION_PREFIX + json.dumps([label, value], default=str), flush=True)


@pytest.fixture
def record_property(record_property):
    events = []

    def record(name, value):
        if name.startswith("evaluation."):
            label = name.removeprefix("evaluation.")
            events.append([label, value])
            display(label, value)
        else:
            record_property(name, value)
            if name.startswith("metric."):
                display(name, value)

    yield record
    if events:
        record_property("evaluation", json.dumps(events, default=str))


def pytest_runtest_logstart(nodeid, location):
    display("Case", nodeid)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_logreport(report):
    result = _REPORTS.setdefault(report.nodeid, {"outcome": "passed", "seconds": 0, "message": "", "called": False})
    result["seconds"] += report.duration
    result["called"] |= report.when == "call"
    outcome = "passed"
    reason = ""
    if report.failed:
        outcome = "failed" if report.when == "call" else "error"
        crash = getattr(report.longrepr, "reprcrash", report.longrepr)
        reason = getattr(crash, "message", str(crash))
    elif report.skipped:
        outcome = "xfailed" if hasattr(report, "wasxfail") else "skipped"
        reason = report.wasxfail if hasattr(report, "wasxfail") else report.longrepr[2]
    if OUTCOME_PRIORITY[outcome] > OUTCOME_PRIORITY[result["outcome"]]:
        result["outcome"] = outcome
    if reason:
        result["message"] += ("\n" if result["message"] else "") + reason
    if report.when == "teardown":
        if not result.pop("called") and result["outcome"] == "passed":
            result.update(outcome="error", message="Test interrupted before producing a result")
        result["seconds"] = round(result["seconds"], 3)
        if result["message"]:
            report.user_properties.append(("evaluation.failure", result["message"]))
        display("Finished", result)
        del _REPORTS[report.nodeid]


def pytest_collectreport(report):
    if report.failed:
        display("Collection error", str(report.longrepr))
