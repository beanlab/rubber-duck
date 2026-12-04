"""Present the same evaluation content live in the terminal and in Markdown."""

from html import escape
import json
from pathlib import Path
import shutil
from statistics import mean

from tabulate import tabulate

from evaluation.results import ExperimentResults, TestResult


def _text(value):
    return json.dumps(value, indent=2, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value).strip()


def heading(text, *, markdown=False, level=2):
    return f"{'#' * level} {escape(text)}\n\n" if markdown else f"\n{text}\n{'-' * min(len(text), 80)}\n\n"


def _table(headers, rows, *, markdown):
    if markdown:
        rows = [[escape(_text(value)).replace('|', '\\|').replace('\n', ' ') for value in row] for row in rows]
        return tabulate(rows, headers, tablefmt="pipe", disable_numparse=True) + "\n\n"
    width = max(8, (shutil.get_terminal_size((100, 24)).columns - 3 * len(headers)) // len(headers))
    return tabulate(rows, headers, tablefmt="simple", disable_numparse=True, maxcolwidths=width) + "\n\n"


def trial_path(run, number):
    return Path("evidence") / f"{Path(run.directory).name}-{number:04d}.md"


def outcome_label(outcome):
    return {"passed": "PASS", "failed": "FAIL", "skipped": "SKIP", "xfailed": "XFAIL"}.get(outcome, outcome.upper())


class CasePresentation:
    def __init__(self, run, nodeid, *, markdown=False):
        self.run = run
        self.markdown = markdown
        self.test = TestResult(nodeid, "error", 0, properties={"evaluation": []}, message="Evaluation did not finish")
        self.title = nodeid.rsplit("::", 1)[-1].removeprefix("test_").replace("_", " ")
        self.started = False
        self.fields = {}

    def _start(self):
        if self.started:
            return ""
        self.started = True
        title = f"Prompt candidate: {self.run.candidate} · repetition {self.run.repetition}"
        context = " · ".join(_text(self.fields[name]) for name in ("Execution", "Model") if name in self.fields)
        context = escape(context) if self.markdown else context
        capability = escape(self.title) if self.markdown else self.title
        return heading(title, markdown=self.markdown) + f"Capability: {capability}\n\n" + (context + "\n\n" if context else "")

    def add(self, label, value):
        if label.startswith("metric."):
            self.test.metrics[label.removeprefix("metric.")] = float(value)
            return ""
        self.test.properties["evaluation"].append({"label": label, "value": value})
        self.fields[label] = value
        if label == "Scenario":
            self.title = _text(value)
            return self._start()
        if label == "User" or label.startswith("Duck") or label.startswith("Setup") or label in {"Expected", "Observed", "Check"}:
            return ""
        if label in {"Execution", "Model"} and not self.started:
            return ""
        output = self._start()
        body = escape(_text(value)) if self.markdown else _text(value)
        if label == "Status":
            return output + body + "\n\n"
        prefix = f"**{escape(label)}:**" if self.markdown else f"{label}:"
        separator = "\n\n" if self.markdown and body.startswith(("```", "~~~")) else " "
        return output + prefix + separator + body + "\n\n"

    def finish(self, outcome, seconds, message="", metrics=None):
        self.test.outcome, self.test.seconds, self.test.message = outcome, seconds, message
        if metrics is not None:
            self.test.metrics = metrics
        output = self._start() + heading("Assessment", markdown=self.markdown, level=3)
        result = f"Result: {outcome_label(outcome)} · {seconds:.1f}s"
        output += (f"**{result}**" if self.markdown else result) + "\n\n"
        if self.test.metrics:
            output += " · ".join(f"{name.replace('_', ' ')}={value:.3f}" for name, value in self.test.metrics.items()) + "\n\n"
        if message:
            reason = escape(message) if self.markdown else message
            output += f"Reason: {reason}\n\n"
        if "Expected" in self.fields and "Observed" in self.fields:
            output += _table(["Expected", "Actual"], [[self.fields["Expected"], self.fields["Observed"]]], markdown=self.markdown)
        elif "Expected" in self.fields:
            value = escape(_text(self.fields["Expected"])) if self.markdown else _text(self.fields["Expected"])
            output += f"Expected outcome: {value}\n\n"
        checks = [event["value"] for event in self.test.properties["evaluation"] if event["label"] == "Check"]
        if checks:
            rows = []
            for check in checks:
                assessment, _, explanation = _text(check).partition("\n")
                rows.append([assessment, explanation])
            output += _table(["Assessment", "Explanation"], rows, markdown=self.markdown)
        return output

    def evidence(self):
        dialogue = [event for event in self.test.properties["evaluation"] if event["label"] == "User" or event["label"].startswith("Duck")]
        if not dialogue:
            return ""
        title = f"{self.run.candidate} · repetition {self.run.repetition} · {self.title}"
        output = f"<details>\n<summary>Conversation evidence — {escape(title)}</summary>\n\n"
        for event in dialogue:
            # Keep model-written Markdown inside its evidence block.
            body = "\n".join("> " + escape(line) for line in _text(event["value"]).splitlines())
            output += f"**{escape(event['label'])}:**\n\n{body}\n\n"
        return output + "</details>\n\n"


def case_name(test):
    for event in test.properties.get("evaluation", []):
        if event["label"] == "Scenario":
            return str(event["value"])
    return test.nodeid.rsplit("::", 1)[-1].removeprefix("test_").replace("_", " ")


def run_warning(run):
    if run.complete:
        return ""
    reason = run.error or "skipped, xfailed, or errored tests"
    return f"Incomplete: {run.candidate}, repetition {run.repetition} — {reason}\n\n"


def render_summary(results, *, markdown=False):
    output = heading("Prompt summary", markdown=markdown)
    rows = []
    for candidate in results.candidates:
        runs = [run for run in results.runs if run.candidate == candidate]
        tests = [test for run in runs for test in run.tests]
        passed = sum(test.outcome == "passed" for test in tests)
        failed = sum(test.outcome == "failed" for test in tests)
        measurements = []
        for metric in sorted({name for test in tests for name in test.metrics}):
            values = [test.metrics[metric] for test in tests if metric in test.metrics]
            measurements.append(f"{metric.replace('_', ' ')}={mean(values):.3f} (n={len(values)})")
        rows.append([candidate, f"{sum(run.complete for run in runs)}/{results.repetitions}", passed, failed,
                     len(tests) - passed - failed, "; ".join(measurements) or "—"])
    return output + _table(["Candidate", "Runs complete", "Passed", "Failed", "Other", "Metric means"], rows, markdown=markdown)


def render_report(results: ExperimentResults) -> str:
    output = heading(f"Prompt evaluation: {results.name}", markdown=True, level=1)
    output += render_summary(results, markdown=True)
    planned_runs = len(results.candidates) * results.repetitions
    if len(results.runs) != planned_runs or any(not run.complete for run in results.runs):
        output += "**Incomplete evaluation:** some planned runs are missing, invalid, or incomplete. See case results and diagnostics.\n\n"
    output += "[Browse case results and individual assessments](cases.md)\n\n"
    return output + "[Complete results and diagnostics](results.json)\n"


def render_case_index(results):
    output = heading("Case results", markdown=True, level=1) + "[Prompt overview](report.md)\n\n"
    groups = {}
    for run in results.runs:
        for nodeid in run.collected:
            groups.setdefault(nodeid, [])
        for number, test in enumerate(run.tests, 1):
            groups.setdefault(test.nodeid, []).append((run, number, test))
    if not groups:
        output += "No case results were recorded.\n\n"
    for nodeid, trials in groups.items():
        name = case_name(trials[0][2]) if trials else nodeid
        passed = sum(test.outcome == "passed" for _, _, test in trials)
        status = f"{passed}/{len(trials)} recorded trials passed" if trials else "no results recorded"
        output += f"<details>\n<summary>{escape(name)} — {status}</summary>\n\n"
        rows = []
        for run, number, test in trials:
            metrics = "; ".join(f"{key.replace('_', ' ')}={value:.3f}" for key, value in test.metrics.items()) or "—"
            rows.append([run.candidate, run.repetition, outcome_label(test.outcome), f"{test.seconds:.1f}s", metrics,
                         f"[Assessment and evidence]({trial_path(run, number).as_posix()})"])
        if rows:
            output += _table(["Candidate", "Repetition", "Outcome", "Duration", "Metrics", "Details"], rows, markdown=True)
        output += "</details>\n\n"
    warnings = "".join(run_warning(run) for run in results.runs)
    if warnings:
        output += heading("Incomplete runs", markdown=True) + escape(warnings)
    return output + "[Complete records](results.json)\n"


def write_report(directory: Path, results: ExperimentResults) -> Path:
    for run in results.runs:
        for number, test in enumerate(run.tests, 1):
            view = CasePresentation(run, test.nodeid, markdown=True)
            detail = "[Prompt overview](../report.md) · [Case index](../cases.md)\n\n"
            for event in test.properties.get("evaluation", []):
                detail += view.add(event["label"], event["value"])
            message = test.properties.get("evaluation.failure", test.message.splitlines()[0] if test.message else "")
            detail += view.finish(test.outcome, test.seconds, message, test.metrics) + view.evidence()
            detail += f"Test: `{escape(test.nodeid)}`\n\n[Complete records](../results.json)\n"
            target = directory / trial_path(run, number)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(detail, encoding="utf-8")
    (directory / "cases.md").write_text(render_case_index(results), encoding="utf-8")
    path = directory / "report.md"
    path.write_text(render_report(results), encoding="utf-8")
    return path
