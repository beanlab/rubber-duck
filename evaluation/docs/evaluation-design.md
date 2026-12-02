# Duck quality evaluation

`pytest` owns the test cases, checks, and quality measurements. `evaluation/`
runs those same tests against named prompt candidates and compares the outcomes.
It contains no duck behavior, application driver, model client, or grading rules.

## Connections

```mermaid
flowchart TD
    Spec[Experiment YAML: tests, candidates, repetitions]
    Runner[evaluation/experiment.py: run_experiment]
    Pytest[Isolated pytest subprocess per candidate and repetition]
    Config[Candidate application config via --config]
    Standard[Standard pytest cases and response graders]
    Stats[Stats pytest cases and numerical oracles]
    Drivers[tests/drivers: application, messages, provider, sandbox]
    App[Production builders and workflows]
    JUnit[JUnit outcomes and test-provided properties]
    Results[evaluation/results.py: results.json]
    Report[evaluation/report.py: comparison report.md]

    Spec --> Runner
    Runner --> Pytest
    Runner --> Config
    Config --> Pytest
    Pytest --> Standard
    Pytest --> Stats
    Standard --> Drivers
    Stats --> Drivers
    Drivers --> App
    Standard --> JUnit
    Stats --> JUnit
    JUnit --> Results
    Results --> Report
```

Each box describes a responsibility, not a class. The runner invokes pytest; it
never imports a test function to execute it. Production code chooses workflow
transitions. Tests deliver user inputs and observe results through shared drivers.
No production files need to change to run a candidate.

## What lives where

| Location | Responsibility |
| --- | --- |
| `evaluation/config.py` | Validate the small experiment YAML |
| `evaluation/experiment.py` | Run candidate/repetition subprocesses and preserve progress |
| `evaluation/pytest_plugin.py` | Display test-owned observations and check results; record identities and selected cases |
| `evaluation/results.py` | Read JUnit, preserve properties, combine pytest phase errors |
| `evaluation/report.py` | Compare pass/fail outcomes and optional numeric metrics |
| `evaluation/process.py` | Gracefully stop an owned process group; also used by Discord tests |
| `tests/ducks/standard_duck/` | Standard cases, YAML criteria, response generation and grading helpers |
| `tests/ducks/stats_duck/` | Stats fixtures, stage checks, workflows, numerical and artifact assertions |
| `tests/drivers/` | Shared application setup, message delivery, provider recording and Python execution |
| `tests/e2e/` | Real Discord conversations, simulated learner, assessors and usage accounting |
| `tests/test_evaluation_*.py` | Tests of the experiment framework itself |

The former Standard-specific experiment loop and chart/report stack are replaced
by this pytest path. Existing result files remain historical artifacts; the new
JSON schema is not compatible with the previous one.

## Run an experiment

```yaml
name: standard-prompt-comparison
tests:
  - tests/ducks/standard_duck/test_standard_duck_responses.py
candidates:
  baseline: production-config.yaml
  concise: local-testing-configs/standard-concise.yaml
repetitions: 3
```

Create `local-testing-configs/standard-concise.yaml` using the existing application
configuration format:

```yaml
$include: ../production-config.yaml
ducks:
  standard-rubber-duck:
    settings:
      agent:
        prompt_files:
          - local-testing-configs/standard-concise.md
```

The Markdown file contains the complete candidate instructions. Other agent
settings, including the model, retain their defaults. Use the same model and
grading rules when measuring a prompt change.

```bash
./evaluation/run path/to/experiment.yaml
# Or use a tracked baseline example:
./evaluation/run image-flip-two-repetitions
```

Experiment test paths, candidate config paths, and `output_directory` are relative
to the repository root, or absolute. `$include` paths are relative to the including
config. Agent prompt paths follow the application's existing behavior: relative
to the repository working directory. Keep personal configs in the ignored
`local-testing-configs/` directory.

`repetitions` defaults to 1. `timeout_seconds` defaults to 600 per pytest subprocess,
including setup and teardown. `output_directory` is optional; its default is a
new timestamped directory under `evaluation/results/`. Existing output directories
are rejected to protect evidence.

The main `report.md` is a prompt overview: one row per candidate with completed
runs, passed/failed/other trial counts, and mean metrics with sample counts.
Its size grows with the number of prompt candidates, not responses or repetitions.
`cases.md` groups trials by capability in compact, collapsible tables. Each row
links to a separate assessment and conversation in `evidence/`. The main report
contains no transcripts or repeated assessment blocks.

The terminal keeps live evaluation progress and uses the same final candidate
summary, followed by the overview path. The case index links to every trial. Results
include teardown failures, so a passing call cannot hide a cleanup error. Raw
pytest output stays in each run's `pytest.log`; setup events and complete
diagnostics remain in `results.json`.

Evaluation enables real model calls by default, including pytest's paid prompt
cases. The existing `--run-live` argument is accepted but unnecessary. Ordinary
pytest runs still require `--run-live` to enable these cases. Enabling live cases
does not change the selected test list or start Discord; native pytest paths and
parametrized node IDs select the execution boundary. Explicitly selected scripted
cases remain scripted.

## Standard: adding a case and measuring prompt behavior

1. Add a case to `tests/ducks/standard_duck/configs/cases.yaml`: a unique `id`,
   `name`, student/tutor transcript prefix, reference answer, and optional named
   pass conditions. Existing cases show the format.
2. Run `test_standard_duck_responses.py` directly, or put its file/node ID in an
   experiment. The same pytest function runs in either path.
3. `test_prompt_response` loads the candidate via `application_config`, builds the
   production Standard agent, and uses the production `ResponsesAPI` in real
   Quest context to generate the next reply.
4. Standard-owned helpers select applicable criteria through the installed JEV
   TypeSafe SDK and grade the reply through OpenAI and JEV. Reference answers
   reach the graders, not the candidate.
5. The test records the actual prompt/model, grading inputs, response, judgments,
   and numeric scores before asserting. Every OpenAI criterion must pass;
   JEV scores and grader agreement are comparison measurements.

Shared criteria belong to `config.yaml` and `rubber_duck_tests.yaml` beside the
cases. These files describe quality requirements, not experiment scheduling.
Grading rules and model settings remain test-owned.

This measures the next response conditional on a fixed prefix. It does not prove
complete conversation quality. Standard workflow tests separately exercise
history, delivery, recording, and follow-up behavior. Discord conversations test
the integrated interaction through the actual gateway.

## Stats: adding cases without another format

Stats uses ordinary pytest parameters and Python assertions. For another input
with the same behavior, add a parameter row to its existing test. Add a function
for a distinct behavior. Reuse the existing dataset, application, and sandbox
fixtures; no scenario YAML or custom test registration is needed.

`test_analysis_workflow` already checks mean and median on the known cereal data:

```python
@pytest.mark.parametrize("operation, expected_value", [("mean", 140), ("median", 120)])
```

To compare prompts, select the live variant and supply candidate application
configs. For example:

```yaml
name: stats-mean-prompts
tests:
  - tests/ducks/stats_duck/test_stats_duck_workflow.py::test_analysis_workflow[mean-140-live]
candidates:
  baseline: production-config.yaml
  candidate: local-testing-configs/stats-candidate.yaml
repetitions: 3
```

A Stats candidate config can override only the desired stage:

```yaml
$include: ../production-config.yaml
ducks:
  stats-duck:
    settings:
      stage_prompt_files:
        decision: local-testing-configs/stats-decision.md
```

Available stages are `decision`, `order`, `coder`, and `clarification`. Base
instructions use `settings.agent.prompt_files`, as with Standard. The test fixture
stages overrides during production construction; omitted stages keep defaults.

The workflow test sends a question through real routing, Quest, and SQLite. The
production workflow chooses decision, order, coder, execution, and delivery. The
test checks the delivered number against a known value and verifies outbound
stage instructions. Live generated code runs in the production container sandbox;
trusted scripted responses use isolated local Python execution.

The expected result is deterministic; live model behavior is not. Scripted cases
check application contracts. Live cases measure prompt behavior. Stage tests
isolate one capability, and conversation tests check how stages work together.
The [Stats workflow map](../../tests/ducks/stats_duck/workflow-tests.md) shows the
component connections. The [application flow](../../docs/application-flow.md)
describes production behavior.

## Outcomes and evidence

The framework reads standard JUnit XML. Tests may use pytest's existing
`record_property` fixture:

```python
record_property("evaluation.Expected", expected)
record_property("evaluation.Observed", observed)
record_property("metric.score", score)
record_property("evidence", json.dumps(observed_result))
assert meets_quality_requirement
```

`evaluation.*` properties are human-readable labels and values for the terminal.
They describe actual test inputs, observations, and grading; the framework does
not invent judgments or infer expectations. Shared application drivers report
the user messages and delivered text, tables, and artifact filenames. The
evaluation plugin preserves the full ordered sequence in the JUnit properties.
`results.json` stores that sequence as objects with `label` and `value` fields,
and individual assessment pages put prompt assessment ahead of supporting evidence.
Candidate and repetition are in the heading; duration accompanies the result.
Each trial has its own page so opening one conversation does not expand all the
responses in the experiment. Startup and cleanup notifications are
labelled `Setup` in the shared driver and kept in the complete evidence rather
than either presentation. Ordinary pytest runs keep their usual output behavior.

Finite numeric `metric.*` values appear as mean measurements with sample counts.
JSON objects and arrays in test properties become native objects and arrays in
`results.json`; ordinary text stays text. Responses and evidence are not nested
inside escaped JSON strings. Tests choose their metric
meaning; Stats does not need an LLM grade to check a numerical result. Shared
application fixtures record actual outbound provider requests, including composed
prompts, to make injection observable.

Each candidate/repetition gets fresh pytest state, a log, JUnit XML, and its
collected node IDs. The parent saves progress before and after each subprocess.
It requires the same nonempty case population across candidates and repetitions.
Call failure plus teardown error remains one case with an error outcome and both
messages. Skips, expected failures, setup/teardown errors, collection errors,
missing reports, timeouts, and interruptions cannot count as quality successes.

Exit codes: `0` all selected tests passed; `1` completed tests include failures;
`2` the experiment is incomplete or invalid; `130` interrupted. Completed-run
evidence survives interruption. If pytest is killed before writing JUnit, that
run's measurements may be unavailable; it remains incomplete. An abrupt kill of
the parent itself cannot guarantee child cleanup.

Reports contain outcomes by candidate and case, optional test-provided metrics
across repetitions, and the readable interaction and checks for every trial.
Structured properties and failure details remain in `results.json`; subprocess
diagnostics remain in `pytest.log`. Actual recorded
prompts establish what was sent. Config paths and the Git commit identify inputs
but are not a complete environment or dirty-worktree snapshot.

The framework reports measurements, not statistical significance or a calibrated
universal quality score. Comparing fixed-prefix responses does not establish
whole-workflow quality. Passing numerical/artifact checks does not establish
pedagogical value. Use the test boundary appropriate to the claim.

## Verification

`tests/test_evaluation_*.py` exercises real pytest subprocesses: candidate/repetition
selection, quality failures with metrics, skips and phase errors, collection
changes, missing tests, timeouts, and candidate prompt injection into both actual
duck workflow tests. Standard grading helper tests live beside Standard tests;
Discord grader and usage checks live beside E2E tests. No extra testing framework
or model dependency is needed by `evaluation/`.
