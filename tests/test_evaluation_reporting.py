"""Generic comparison artifacts retain failed and incomplete measurements."""

import json

from evaluation.report import render_report, render_summary, trial_path, write_report
from evaluation.results import ExperimentResults, RunResult, TestResult as Outcome, write_results


def test_comparison_reports_outcomes_metrics_and_missing_runs(tmp_path):
    passing = RunResult("baseline", 1, str(tmp_path / "01-r1"), 0, None, ["test_a"], [
        Outcome("test_a", "passed", 1, {"score": 1.0}, {"evaluation": [
            {"label": "Scenario", "value": "Mean cereal calories"},
            {"label": "User", "value": "What is the mean?\nUse the cereal dataset."},
            {"label": "Duck", "value": "Mean calories: 140.00"},
            {"label": "Expected", "value": 140},
            {"label": "Observed", "value": 140.0},
            {"label": "Check", "value": "Numerical correctness: PASS — matches the known dataset"},
            {"label": "Setup", "value": "hello duck"},
            {"label": "Setup", "value": "<@3> Join <#1001>"},
        ]}),
    ])
    failing = RunResult("candidate", 1, str(tmp_path / "02-r1"), 1, None, ["test_a"], [
        Outcome("test_a", "failed", 2, {"score": 0.5}, {"evaluation": [
            {"label": "User", "value": "What is the mean?"},
            {"label": "Duck", "value": "Mean calories: 141.00"},
            {"label": "Check", "value": "Numerical correctness: FAIL — expected 140"},
        ]}, message="quality failed"),
    ])
    incomplete = RunResult("candidate", 2, str(tmp_path / "02-r2"), error="Interrupted", collected=["not_started"])
    results = ExperimentResults("comparison", "today", "abc", ["test_a"],
                                {"baseline": "base.yaml", "candidate": "candidate.yaml"}, 2,
                                [passing, failing, incomplete])
    report = render_report(results)
    assert "score=0.500 (n=1)" in report
    assert "Incomplete evaluation" in report
    assert "cases.md" in report and "results.json" in report
    assert "What is the mean?" not in report and "Mean calories:" not in report
    assert "<details>" not in report and "Prompt candidate:" not in report
    assert passing.complete and failing.complete and not incomplete.complete
    path = write_results(tmp_path, results)
    write_results(tmp_path, results)
    saved = json.loads(path.read_text())
    assert saved["runs"][1]["tests"][0]["message"] == "quality failed"
    assert saved["runs"][0]["tests"][0]["properties"]["evaluation"][2] == {
        "label": "Duck", "value": "Mean calories: 140.00",
    }
    assert not (tmp_path / "results.tmp").exists()
    assert write_report(tmp_path, results).read_text() == report
    index = (tmp_path / "cases.md").read_text()
    assert "Mean cereal calories" in index and "Interrupted" in index
    assert "not_started" in index and "no results recorded" in index
    assert "What is the mean?" not in index and "Mean calories:" not in index
    for run in (passing, failing):
        detail_path = trial_path(run, 1)
        assert detail_path.as_posix() in index
        detail = (tmp_path / detail_path).read_text()
        assert "What is the mean?" in detail and "Mean calories:" in detail
        assert detail.index("Assessment") < detail.index("Result:") < detail.index("<summary>Conversation evidence")
        assert "hello duck" not in detail and "Join" not in detail
    assert "quality failed" in (tmp_path / trial_path(failing, 1)).read_text()
    terminal = render_summary(results)
    assert "score=0.500" in terminal and "(n=1)" in terminal
    assert "What is the mean?" not in terminal and "Mean calories:" not in terminal


def test_overview_stays_compact_with_many_responses(tmp_path):
    nodes = [f"tests/test_capabilities.py::test_case_{number}" for number in range(10)]
    candidates = {"baseline": "base.yaml", "alternative": "alternative.yaml"}
    runs = []
    for candidate_index, candidate in enumerate(candidates, 1):
        for repetition in range(1, 7):
            tests = [Outcome(nodeid, "passed", 0.2, {"score": 1.0}, {"evaluation": [
                {"label": "Scenario", "value": f"Capability {number}"},
                {"label": "User", "value": "Long conversation question " * 30},
                {"label": "Duck", "value": "Long conversation response " * 50},
                {"label": "Expected", "value": 140},
                {"label": "Observed", "value": 140},
            ]}) for number, nodeid in enumerate(nodes)]
            runs.append(RunResult(candidate, repetition, str(tmp_path / f"{candidate_index:02d}-r{repetition}"),
                                  0, None, nodes, tests))
    results = ExperimentResults("Synthetic layout check — 120 trials", "today", "abc", nodes, candidates, 6, runs)
    write_results(tmp_path, results)
    path = write_report(tmp_path, results)
    overview = path.read_text()
    assert len(overview) < 2500
    assert "Long conversation" not in overview and "Capability 9" not in overview
    assert "score=1.000 (n=60)" in overview
    index = (tmp_path / "cases.md").read_text()
    assert index.count("<details>") == 10
    assert index.count("[Assessment and evidence]") == 120
    assert "Long conversation" not in index
    assert len(list((tmp_path / "evidence").glob("*.md"))) == 120
    for run in results.runs:
        for number, test in enumerate(run.tests, 1):
            detail = (tmp_path / trial_path(run, number)).read_text()
            assert test.nodeid in detail
            assert "Long conversation response" in detail
    assert len(render_report(results)) == len(overview)
