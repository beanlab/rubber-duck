"""Run pytest evaluations with live model calls enabled against named configurations."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
from threading import Thread
import xml.etree.ElementTree as ET

from evaluation.config import ExperimentSpecification, load_experiment_specification
from evaluation.process import stop_process
from evaluation.pytest_plugin import EVALUATION_PREFIX
from evaluation.report import CasePresentation, heading, render_summary, run_warning, write_report
from evaluation.results import ExperimentResults, RunResult, read_test_results, source_commit, write_results

ROOT = Path(__file__).resolve().parents[1]


def stream_output(output, log, run):
    view = None
    started = 0
    for line in output:
        log.write(line)
        log.flush()
        if line.startswith(EVALUATION_PREFIX):
            try:
                label, value = json.loads(line.removeprefix(EVALUATION_PREFIX))
            except (ValueError, TypeError):
                continue
            if label == "Case":
                view = CasePresentation(run, value)
                started = time.monotonic()
                run.tests.append(view.test)
            elif label == "Finished" and view is not None:
                print(view.finish(**value), end="", flush=True)
                view = None
            elif label == "Collection error":
                run.error = f"Collection error: {value}"
            elif view is not None:
                print(view.add(label, value), end="", flush=True)
    if view is not None:
        print(view.finish("error", time.monotonic() - started, "Evaluation did not finish"), end="", flush=True)


def run_tests(run: RunResult, specification: ExperimentSpecification, config: Path):
    directory = Path(run.directory)
    directory.mkdir(parents=True)
    report = directory / "results.xml"
    command = [
        sys.executable, "-u", "-m", "pytest", *specification.tests,
        "-p", "evaluation.pytest_plugin", "--config", str(config),
        "--junitxml", str(report), "-o", "junit_family=xunit1", "-v", "-s", "--tb=short",
        "--log-cli-level=INFO",
        "--run-live",
    ]
    with (directory / "pytest.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, encoding="utf-8", errors="replace",
                                   start_new_session=os.name == "posix")
        reader = Thread(target=stream_output, args=(process.stdout, log, run), daemon=True)
        reader.start()
        try:
            run.exit_code = process.wait(timeout=specification.timeout_seconds)
        except subprocess.TimeoutExpired:
            run.error = f"Timed out after {specification.timeout_seconds:g}s"
            return
        except KeyboardInterrupt:
            run.error = "Interrupted"
            raise
        finally:
            stop_process(process)
            reader.join()
            process.stdout.close()
    if run.error and run.error.startswith("Collection error:"):
        return
    run.collected = json.loads(report.with_suffix(".collection.json").read_text(encoding="utf-8"))
    run.tests = read_test_results(report)
    if run.exit_code not in (0, 1):
        run.error = f"pytest exited with code {run.exit_code}; see pytest.log"
    elif not run.collected or len(run.collected) != len(set(run.collected)):
        run.error = "Expected a nonempty set of unique tests"
    elif set(run.collected) != {test.nodeid for test in run.tests}:
        run.error = "Collected tests and reported outcomes differ"
    else:
        run.error = None


def run_experiment(specification: ExperimentSpecification) -> tuple[ExperimentResults, Path]:
    candidates = {name: (ROOT / path).resolve() for name, path in specification.candidates.items()}
    for config in candidates.values():
        if not config.is_file():
            raise FileNotFoundError(config)
    now = datetime.now(timezone.utc)
    name = re.sub(r"[^a-zA-Z0-9_-]", "-", specification.name)
    directory = ROOT / (specification.output_directory or (
        Path("evaluation/results") / f"{now:%Y%m%dT%H%M%S%fZ}-{name}"
    ))
    # Refuse to overwrite a previous experiment's evidence.
    directory.mkdir(parents=True, exist_ok=False)
    results = ExperimentResults(
        name=specification.name,
        created_at=now.isoformat(),
        source_commit=source_commit(ROOT),
        tests=specification.tests,
        candidates={name: str(path) for name, path in candidates.items()},
        repetitions=specification.repetitions,
    )
    print(heading(f"Prompt evaluation: {specification.name}"), end="", flush=True)
    population = None
    try:
        for index, (candidate, config) in enumerate(candidates.items(), 1):
            for repetition in range(1, specification.repetitions + 1):
                run = RunResult(candidate, repetition, str(directory / f"{index:02d}-r{repetition}"))
                results.runs.append(run)
                write_results(directory, results)
                try:
                    run_tests(run, specification, config)
                except KeyboardInterrupt:
                    print(run_warning(run), end="", flush=True)
                    raise
                except (OSError, ValueError, KeyError, ET.ParseError) as exception:
                    run.error = f"{type(exception).__name__}: {exception}"
                if run.error is None:
                    selected = set(run.collected)
                    if population is None:
                        population = selected
                    elif population != selected:
                        run.error = "Different tests collected across candidates or repetitions"
                write_results(directory, results)
                print(run_warning(run), end="", flush=True)
    finally:
        write_results(directory, results)
        write_report(directory, results)
        print(render_summary(results), end="", flush=True)
    return results, directory / "results.json"


def _specification_path(value: str) -> Path:
    path = Path(value)
    return ROOT / "evaluation/configs" / f"{value}.yaml" if path.parent == Path(".") and not path.suffix else path


def _interrupt(signum, frame):
    raise KeyboardInterrupt


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, epilog="See evaluation/docs/evaluation-design.md")
    parser.add_argument("experiment", help="YAML path or name from evaluation/configs")
    # Keep existing commands valid; evaluation always enables live pytest cases.
    parser.add_argument("--run-live", action="store_true", help=argparse.SUPPRESS)
    arguments = parser.parse_args(argv)
    previous = signal.signal(signal.SIGTERM, _interrupt)
    try:
        results, path = run_experiment(
            load_experiment_specification(_specification_path(arguments.experiment)),
        )
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError) as exception:
        print(str(exception), file=sys.stderr)
        return 2
    finally:
        signal.signal(signal.SIGTERM, previous)
    print(f"Results: {path}\nReport: {path.parent / 'report.md'}")
    if any(not run.complete for run in results.runs):
        return 2
    return int(any(test.outcome == "failed" for run in results.runs for test in run.tests))


if __name__ == "__main__":
    sys.exit(main())
