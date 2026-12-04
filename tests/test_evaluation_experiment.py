"""Run real pytest subprocesses so framework checks exercise the actual handoff."""

import json
from pathlib import Path
import subprocess
import sys
import time
from tempfile import TemporaryDirectory
import textwrap

import pytest
import yaml

from evaluation.config import ExperimentSpecification
from evaluation.experiment import ROOT, run_experiment
from evaluation.process import stop_process
from evaluation.report import trial_path


@pytest.fixture
def pytest_module():
    with TemporaryDirectory(prefix="_evaluation_", dir=ROOT / "tests") as directory:
        path = Path(directory) / "test_example.py"
        yield path


def test_candidates_repetitions_metrics_and_quality_exit_code(pytest_module, tmp_path):
    pytest_module.write_text(textwrap.dedent('''
        import pytest
        from pathlib import Path
        import json
        import time
        import yaml
        @pytest.mark.prompt_eval
        def test_quality(pytestconfig, record_property):
            config = yaml.safe_load(open(pytestconfig.getoption("--config")))
            print("HTTP INTERNAL LOG", flush=True)
            record_property("evaluation.Status", "QUALITY CASE RUNNING")
            deadline = time.monotonic() + 20
            while not Path(config["release"]).exists():
                assert time.monotonic() < deadline, "Output was not streamed"
                time.sleep(0.01)
            record_property("metric.score", config["score"])
            record_property("evaluation.Expected", 1)
            record_property("evaluation.Observed", config["score"])
            record_property("evaluation.User", "Calculate the expected result.")
            record_property("evaluation.Duck", "The observed result is " + str(config["score"]))
            record_property("inputs", json.dumps({"prompt": "A real string"}))
            record_property("literal", "false")
            record_property("note", "not { JSON")
            record_property("evidence", "measured before assertion")
            assert config["score"] == 1
    '''))
    configs = {}
    release = tmp_path / "release"
    for name, score in [("baseline", 1), ("alternative", 0.5)]:
        config = tmp_path / f"{name}.yaml"
        config.write_text(yaml.safe_dump({"score": score, "release": str(release)}))
        configs[name] = str(config)
    specification = tmp_path / "experiment.yaml"
    output = tmp_path / "results"
    specification.write_text(yaml.safe_dump({
        "name": "quality", "tests": [str(pytest_module.relative_to(ROOT))],
        "candidates": configs, "repetitions": 2, "output_directory": str(output),
    }, sort_keys=False))
    offline = subprocess.run([sys.executable, "-m", "pytest", str(pytest_module.relative_to(ROOT)), "-q"],
                             cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert offline.returncode == 0 and "1 skipped" in offline.stdout, offline.stdout + offline.stderr
    terminal = tmp_path / "terminal.log"
    with terminal.open("w") as terminal_output:
        process = subprocess.Popen([sys.executable, "-m", "evaluation.experiment", str(specification)],
                                   cwd=ROOT, stdout=terminal_output, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            deadline = time.monotonic() + 30
            while "QUALITY CASE RUNNING" not in terminal.read_text() and process.poll() is None:
                assert time.monotonic() < deadline, terminal.read_text()
                time.sleep(0.05)
            assert "QUALITY CASE RUNNING" in terminal.read_text(), terminal.read_text()
            assert process.poll() is None, "Output should be visible while the test is still running"
            release.touch()
            assert process.wait(timeout=60) == 1, terminal.read_text()
        finally:
            release.touch()
            stop_process(process)
    assert "Prompt evaluation: quality" in terminal.read_text()
    assert "score=0.500" in terminal.read_text() and "(n=2)" in terminal.read_text()
    assert "Expected" in terminal.read_text() and "Actual" in terminal.read_text()
    assert "Observed:" not in terminal.read_text()
    assert "Result: FAIL" in terminal.read_text()
    assert "HTTP INTERNAL LOG" not in terminal.read_text()
    assert "test session starts" not in terminal.read_text()
    assert terminal.read_text().count("Result: PASS") == 2
    assert terminal.read_text().count("Result: FAIL") == 2
    assert "complete;" not in terminal.read_text() and "Evaluation results:" not in terminal.read_text()
    assert "QUALITY CASE RUNNING" in (tmp_path / "results/01-r1/pytest.log").read_text()
    assert "HTTP INTERNAL LOG" in (tmp_path / "results/01-r1/pytest.log").read_text()
    results = json.loads((output / "results.json").read_text())
    assert [run["tests"][0]["outcome"] for run in results["runs"]] == ["passed", "passed", "failed", "failed"]
    assert results["runs"][-1]["tests"][0]["metrics"] == {"score": 0.5}
    assert results["runs"][-1]["tests"][0]["properties"]["evidence"] == "measured before assertion"
    properties = results["runs"][-1]["tests"][0]["properties"]
    events = properties["evaluation"]
    assert {"label": "Expected", "value": 1} in events
    assert {"label": "Observed", "value": 0.5} in events
    assert properties["literal"] == "false" and properties["note"] == "not { JSON"
    assert properties["inputs"] == {"prompt": "A real string"}
    saved_report = (output / "report.md").read_text()
    assert "score=0.500 (n=2)" in saved_report
    assert "cases.md" in saved_report
    assert "Calculate the expected result." not in saved_report
    assert "The observed result is 1" not in saved_report
    assert "Calculate the expected result." not in terminal.read_text()
    index = (output / "cases.md").read_text()
    assert index.count("[Assessment and evidence]") == 4
    for run in results["runs"]:
        detail = output / "evidence" / (Path(run["directory"]).name + "-0001.md")
        assert detail.relative_to(output).as_posix() in index
        assert "Calculate the expected result." in detail.read_text()
        assert "The observed result is" in detail.read_text()



def test_skips_setup_and_teardown_errors_are_incomplete(pytest_module, tmp_path, capsys):
    pytest_module.write_text(textwrap.dedent('''
        import pytest
        @pytest.fixture
        def broken_teardown():
            yield
            raise RuntimeError("teardown broke")
        @pytest.fixture
        def broken_setup():
            raise RuntimeError("setup broke")
        def test_failure(broken_teardown, record_property):
            record_property("metric.score", 0.25)
            assert False, "quality failed"
        def test_setup(broken_setup):
            pass
        def test_skipped():
            pytest.skip("missing dependency")
        @pytest.mark.xfail(reason="known limitation")
        def test_xfailed():
            assert False
    '''))
    config = tmp_path / "candidate.yaml"
    config.write_text("{}")
    specification = ExperimentSpecification(name="incomplete", tests=[str(pytest_module.relative_to(ROOT))],
        candidates={"baseline": config}, output_directory=tmp_path / "results")
    results, _ = run_experiment(specification)
    run, = results.runs
    assert not run.complete
    assert len(run.tests) == len(run.collected) == 4
    tests = {test.nodeid.rsplit("::", 1)[-1]: test for test in run.tests}
    assert tests["test_failure"].outcome == "error"
    assert tests["test_failure"].metrics == {"score": 0.25}
    assert "quality failed" in tests["test_failure"].message
    assert "teardown broke" in tests["test_failure"].message
    assert tests["test_setup"].outcome == "error"
    assert tests["test_skipped"].outcome == "skipped"
    assert tests["test_xfailed"].outcome == "xfailed"
    terminal = capsys.readouterr().out
    overview = (tmp_path / "results/report.md").read_text()
    assert "Incomplete evaluation" in overview
    assert terminal.count("Result: ERROR") == 2
    assert "Result: PASS" not in terminal and "Result: FAIL" not in terminal
    for number, test in enumerate(run.tests, 1):
        detail = (tmp_path / "results" / trial_path(run, number)).read_text()
        if test.nodeid.endswith(("test_failure", "test_setup")):
            assert "Result: ERROR" in detail
        if test.nodeid.endswith("test_failure"):
            assert "quality failed" in detail and "teardown broke" in detail


def test_collection_changes_and_missing_tests_are_incomplete(pytest_module, tmp_path):
    pytest_module.write_text(textwrap.dedent('''
        import pytest
        @pytest.mark.parametrize("value", [1, 2])
        def test_case(value):
            assert value > 0
    '''))
    conftest = pytest_module.with_name("conftest.py")
    conftest.write_text(textwrap.dedent('''
        def pytest_collection_modifyitems(config, items):
            if "changed" in config.getoption("--config"):
                items.pop()
    '''))
    candidates = {}
    for name in ("baseline", "changed"):
        config = tmp_path / f"{name}.yaml"
        config.write_text("{}")
        candidates[name] = config
    specification = ExperimentSpecification(name="collection", tests=[str(pytest_module.relative_to(ROOT))],
        candidates=candidates, output_directory=tmp_path / "results")
    results, _ = run_experiment(specification)
    assert results.runs[0].complete and not results.runs[1].complete
    assert results.runs[1].error
    missing = specification.model_copy(update={"tests": ["tests/missing_test.py"], "candidates": {"baseline": candidates["baseline"]},
                                               "output_directory": tmp_path / "missing"})
    results, _ = run_experiment(missing)
    assert not results.runs[0].complete and results.runs[0].error


@pytest.mark.parametrize("duck, node", [
    ("standard-rubber-duck", "tests/ducks/standard_duck/test_standard_duck_workflow.py::test_prompt_evaluation_matches_production_history"),
    ("stats-duck", "tests/ducks/stats_duck/test_stats_duck_workflow.py::test_analysis_workflow[mean-140-scripted]"),
])
def test_real_duck_cases_receive_candidate_prompts(tmp_path, duck, node):
    candidates = {}
    for name in ("baseline", "alternative"):
        prompt = tmp_path / f"{name}.md"
        prompt.write_text(f"{name} candidate prompt")
        settings = {"agent": {"prompt_files": [str(prompt)]}}
        if duck == "stats-duck":
            settings["stage_prompt_files"] = {stage: str(prompt) for stage in ("decision", "order", "coder")}
        config = tmp_path / f"{name}.yaml"
        config.write_text(yaml.safe_dump({"$include": str(ROOT / "production-config.yaml"),
                                         "ducks": {duck: {"settings": settings}}}))
        candidates[name] = config
    results, path = run_experiment(ExperimentSpecification(name=duck, tests=[node], candidates=candidates,
                                                          output_directory=tmp_path / "results"))
    for run in results.runs:
        assert run.complete, run.error or (Path(run.directory) / "pytest.log").read_text()
        test, = run.tests
        assert test.outcome == "passed", test.message
        requests = test.properties["requests"]
        assert requests and all(f"{run.candidate} candidate prompt" in request["instructions"] for request in requests)
        events = test.properties["evaluation"]
        assert any(event["label"] == "User" for event in events)
        assert any(event["label"] == "Duck" for event in events)
        if duck == "stats-duck":
            assert {"label": "Expected", "value": 140} in events
            assert {"label": "Observed", "value": 140} in events
    assert path.is_file()


def test_timeout_stops_owned_pytest_and_preserves_progress(pytest_module, tmp_path, monkeypatch):
    import evaluation.experiment as runner

    pytest_module.write_text("import time\ndef test_wait():\n    time.sleep(60)\n")
    config = tmp_path / "candidate.yaml"
    config.write_text("{}")
    processes = []
    popen = subprocess.Popen

    def start_process(*args, **kwargs):
        process = popen(*args, **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(runner.subprocess, "Popen", start_process)
    results, path = run_experiment(ExperimentSpecification(
        name="timeout", tests=[str(pytest_module.relative_to(ROOT))], candidates={"baseline": config},
        timeout_seconds=2, output_directory=tmp_path / "results",
    ))
    assert all(process.poll() is not None for process in processes)
    assert not results.runs[0].complete and "Timed out" in results.runs[0].error
    assert json.loads(path.read_text())["runs"][0]["error"].startswith("Timed out")
