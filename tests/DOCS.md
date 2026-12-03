# Tests

Component tests follow the owning application package and module. Duck tests own
scenarios, fixtures, and behavioral assertions. Shared drivers supply execution
and observation. E2E tests launch the actual application through Discord.

## How the tests follow the app

Read this alongside [application-flow.md](../docs/application-flow.md). The
application boxes below are production components; the test entrypoints choose
how much of that path to exercise.

```mermaid
flowchart TD
    Boot["E2E: launch python -m src.main<br/>Load config, services, ducks, and SQL Quest manager"]
    Learner["TesterBot: scenario-guided student<br/>Real Discord messages"]
    Gateway["Production DiscordBot<br/>Filter and convert incoming messages"]
    Local["Local workflow tests<br/>test_app + production duck builder<br/>MemoryMessages + temporary SQLite"]
    Route{"RubberDuckApp.route_message<br/>Message location?"}
    Command["Admin command workflow<br/>Component tests"]
    Open["DuckOrchestrator<br/>Find/create thread; cancel prior conversation<br/>Register alias; send start marker and greeting"]
    Owner{"Saved thread, correct owner,<br/>and active alias?"}
    Ignore[Ignore]
    Queue[Quest messages queue]
    Wait[Wait for thread message]
    Duck["Standard or Stats turn<br/>Expanded below"]
    Close["Inactivity: close alias and send ended marker"]
    Feedback[Queue completed conversation]
    Review["Reviewer starts review workflow<br/>Rating/comment to SQL feedback"]

    Boot --> Gateway
    Learner --> Gateway --> Route
    Local --> Route
    Route -->|admin| Command
    Route -->|entry channel| Open --> Wait
    Route -->|thread| Owner
    Owner -->|no| Ignore
    Owner -->|yes| Queue --> Wait
    Wait -->|message| Duck --> Wait
    Wait -->|timeout| Close
    Close -->|configured review target| Feedback
    Feedback -.-> Review
```

```mermaid
flowchart TD
    Turn[User turn + conversation history]
    Turn --> Standard["Standard: configured tutor agent"]
    Turn --> Decision["Stats: decision agent"]
    Decision -->|information missing| Clarify["Clarification agent<br/>Send question; preserve history"]
    Decision -->|actionable| Order[Canonical order agent]
    Order --> Cache{Cached order?}
    Cache -->|yes| Deliver[Deliver text, CSV table, or image]
    Cache -->|no| Kind{Dataset request?}
    Kind -->|yes| Metadata[Read inventory/description]
    Kind -->|no| Code["Coder → Python execution<br/>Repair once on failure or missing artifacts"]
    Metadata --> Deliver
    Code --> Deliver
    Standard --> Reply[Send nonempty reply]
    Reply --> Record["Update history and SQL messages/usage"]
    Clarify --> Record
    Deliver --> Record
```

Local workflow tests retain the real router, orchestrator, Quest, duck logic,
provider-processing loop, and SQL. They replace Discord delivery with captured
messages and normally script only the provider boundary. Live variants use the
same assertions with real model calls. Stage tests enter at an individual Stats
stage; Standard response evaluations enter at the production agent with a fixed
conversation prefix. Neither includes routing or Discord.

The [Stats workflow map](ducks/stats_duck/workflow-tests.md) annotates individual
production steps with their test functions. Shared lifecycle checks run for both
ducks. E2E adds process startup, the gateway, real threads, attachments, and an
AI conversation assessor. Offline checks beside E2E helpers test that machinery
without contacting Discord.

## Layout

| Location | Responsibility |
|---|---|
| `test_main.py`, `utils/test_config_loader.py` | Production builders, channel binding, review targets, cache-cleaner configuration, and local/S3 includes |
| `test_rubber_duck_app.py` | Admin and reaction routing; shared duck journeys exercise conversation routing |
| `bot/test_discord_bot.py` | Gateway filtering, attachment conversion, readiness, and text/table/image delivery |
| `gen_ai/test_ai_responses.py` | Current provider loop, tools/errors, structured outputs, and accumulated usage |
| `gen_ai/test_gen_ai.py` | Legacy client still used by the simulated learner and graders |
| `storage/test_sql_metrics.py` | Message, usage, and feedback storage in `src/storage/sql_metrics.py` |
| `storage/test_sql_conversations.py`, `storage/test_sql_quest.py`, `utils/test_persistent_queue.py` | Saved mappings, suspended workflow resume, queue reopen, and explicit durability limits |
| `commands/test_bot_commands.py`, `commands/test_command.py` | Help, dispatch/errors, and Stats cache CSV export |
| `armory/test_python_tools*.py` | Dataset delivery and table formatting in `src/armory/python_tools.py` |
| `utils/test_retry.py`, `utils/test_send_email.py` | Retry behavior across its callers and the email adapter |
| `ducks/test_conversation_lifecycle.py` | Routing, threads, restart, closure, usage, and errors shared by both ducks |
| `ducks/stats_duck/test_stats_duck_stages.py` | Live prompt capabilities and deterministic invalid-output checks |
| `ducks/stats_duck/test_stats_duck_workflow.py` | Complete local Stats conversations and numerical/artifact checks |
| `ducks/standard_duck/test_standard_duck_responses.py` | YAML-driven tutoring response evaluations |
| `ducks/standard_duck/test_standard_duck_workflow.py` | Production history, evaluation parity, empty replies, recording, and returned history |
| `ducks/conversation_review/test_conversation_review_workflow.py` | Reviewer reactions/comments through SQL, links, skips, and timeout requeue |
| `drivers/` | Local application, Quest context, message capture, provider control, and Python execution |
| `e2e/` | App process lifecycle, simulated Discord learner, conversations, scenarios, and assessors |
| `test_evaluation_*.py` | Experiment configuration, real pytest subprocess execution, prompt injection, and comparison reports |

Tests of drivers live beside those drivers. E2E helper checks live beside the E2E
code. Test inputs belong to their duck. Root conftest registers the application
fixture plugin; pytest constructs its SQL, messages, and provider only when a test
requests them. Fixtures do not replace installed modules. Offline collection
disables EC2 credential discovery for the S3 adapter.

## Configuration

See [configuration and credentials](configuration.md) for every YAML reader,
path rules, credential names, the restored shared E2E config, and the proposed
deployment setup. See the [conversation-derived case plan](case-plan.md) for
Stats and Standard coverage to add.

## Offline checks

```bash
poetry run pytest -q tests -m 'not prompt_eval' -rxXs
```

Without `--config`, live Discord cases skip before starting an app or bot. Only
Standard and Stats variants have active E2E cases; the unsupported Debugging
Practice placeholder and its unused execution branches have been removed.

Local journeys use real routing, Quest, SQLite, and production duck builders.
`drivers/provider.py` supplies scripted SDK responses and records actual provider
requests. Scripted clients fail on unexpected or unused responses. Trusted test
Python executes in isolated subprocess directories; generated live code requires
the production container sandbox.

Use `drivers/quest.py::run_in_workflow(operation, ...)` for isolated calls that
need real Quest context. History is in memory unless `sql_session=test_app.session`
is supplied. The default timeout is 120 seconds; full Discord conversations allow
600 seconds. The [Stats workflow map](ducks/stats_duck/workflow-tests.md) connects
application steps to their tests.

## Live prompt evaluations

```bash
poetry run pytest -m prompt_eval --run-live -s tests/ducks/standard_duck
poetry run pytest -m prompt_eval --run-live -rs tests/ducks/stats_duck
```

Standard response evaluations require `OPENAI_API_KEY` and `JEV_API_KEY`. Stats
requires `OPENAI_API_KEY`; tests executing generated code also require the
configured sandbox image and a Docker-compatible runtime. Missing dependencies
produce explicit skips. Live stage-only cases cannot execute model code on the host.

Both suites accept `--config path/to/application.yaml` to select model settings
and base prompt files; the default is `production-config.yaml`. The config must
define the ducks selected by the test command. Tests can also override the
`application_config` fixture directly. Stats stage prompt candidates use `settings.stage_prompt_files`; the Stats
fixture stages these during construction without editing production files.

Standard response evaluations use the production
`build_standard_agent` and `ResponsesAPI`. Prefixes contain ordinary user/assistant
messages and the same initial greeting as the app. An offline parity test guards
that contract. These are fixed-prefix response evaluations; full Standard
conversations remain separate. Older results generated with synthetic tool
histories are not directly comparable to this corrected input protocol.
JEV selection and comparison call the installed TypeSafe SDK directly. The
response evaluation has one flow: generate, select criteria, grade,
and summarize. There is no prepared-response object or separate completion API.
Its configuration, generation, grading, and console helpers live alongside the
Standard tests; their component tests live there too.

```bash
poetry run pytest tests/ducks/stats_duck -m prompt_eval --run-live --config production-config.yaml
```

## Adding cases

- Standard response quality: add an entry to `ducks/standard_duck/configs/cases.yaml`,
  with a student/tutor prefix, a reference answer, and named pass conditions.
  The [Standard guide](ducks/standard_duck/README.md) distinguishes response
  evaluations from complete workflow journeys.
- Stats: add a pytest parameter row for another input/result, or a test function
  for a distinct behavior. Use the existing fixtures and direct Python assertions.
  See the [Stats guide](ducks/stats_duck/README.md).
- Discord: `e2e/test_duck_conversations.py::test_duck_conversation` contains the
  supported configurations as parameter rows. Scenarios and assessor criteria are
  ordinary Markdown; there is no assessor-block parser or progress-grader mode.

Keep fixture setup and message driving shared. Keep expected results and checks in
that duck's tests. Adding a case should not require a new driver or grading layer.

## Comparing prompt candidates

`evaluation/` runs the same pytest cases against named application configs. It
owns repetitions, subprocess cleanup, JSON evidence, and a Markdown comparison.
Cases, grading rules, and quality assertions remain in pytest. Neither duck needs
another case format or an experiment-specific execution path.

```bash
./evaluation/run image-flip-two-repetitions
./evaluation/run stats-duck-baseline
```

See the [evaluation design and usage](../evaluation/docs/evaluation-design.md)
for the small YAML format and Standard/Stats candidate examples. The same
`--config` injection works when running pytest directly. Optional measurements
use `record_property("metric.score", score)`; ordinary assertions need no adapter.
Skips and execution errors are incomplete evaluations, not quality successes.
Evaluation enables real model calls by default; ordinary pytest runs still need
`--run-live` for prompt evaluations. The selected tests determine whether Discord
is involved.
`report.md` contains only the prompt-level summary: trial counts, completion, and
mean metrics per candidate. `cases.md` groups the trial rows by capability, with
links to individual assessment pages under `evidence/`. Conversations stay on
those pages, so the overview remains compact even with many responses.
The terminal retains live progress and prints the same final prompt summary.
Raw pytest output and infrastructure logs stay in `pytest.log`. Use `record_property`
fixture to add test-owned details, such as `record_property("evaluation.Expected", 140)`
and `record_property("evaluation.Observed", observed)`. The final candidate
summary includes case outcomes and available metrics. Individual pages include
the expectations, observations, grading explanations, and conversation evidence.
Setup notifications and technical details remain in the complete evidence,
outside both presentation views. `results.json` stores structured objects and
arrays, including ordered evaluation entries with `label` and `value` fields.

## E2E conversations

```bash
poetry run pytest -s tests/e2e/test_duck_conversations.py --config tests/e2e/config.yaml
```

Set `DISCORD_TOKEN`, `ACTOR_TOKEN`, and `OPENAI_API_KEY` in your environment or
`.env`. Stats requires the sandbox image and a Docker-compatible runtime. For
rootless Podman, `DOCKER_HOST` can be `unix://${XDG_RUNTIME_DIR}/podman/podman.sock`.
The actor bot's user ID belongs in `bot-friends`. Each configured duck needs its
own entry channel. The shared config contains the historical test environment's
IDs/settings. Personal overrides remain ignored; see the
[configuration guide](configuration.md#restored-shared-discord-environment).
API tokens belong in the environment or `.env`, separate from application YAML.
E2E does not require `--run-live`; explicit config and credentials enable it.

Each session resolves the chosen config into a temporary directory and uses a
fresh SQLite database. The application log is saved beside it. Usage is correlated
with the thread start-marker ID. The runner protects existing container names
and removes its own containers on exit; concurrent runs need distinct names.

Select one configured case with a quoted pytest node ID, for example:

```bash
poetry run pytest 'tests/e2e/test_duck_conversations.py::test_duck_conversation[stats-duck]' --config tests/e2e/config.yaml
```

Stats conversations request a PNG after their dataset/table/analysis turns. The
E2E collector retains attachment bytes even for replies without text; tests check
that a decodable PNG reached the correct thread. Model graders receive attachment
descriptions, not image pixels.

## Coverage boundaries

Lifecycle tests cover opening through timeout/feedback in one journey. Restart
checks complete a turn, cancel a pending turn, and verify the replacement has a
fresh history. Metrics checks include cached tokens. Duck-specific follow-ups
check history and delivery; router invariants run once. Repair cases cover each
repair trigger and one terminal failure without a full cross-product.

Isolated prompt-capability probes use live models. Scripted workflow tests cover
the valid stage behavior; invalid stage outputs remain offline checks. The live
case population is unchanged.

Shared journeys cover both ducks, including two owners and both duck types in one
application, concurrent openers, and restarting an in-progress turn. Component
tests cover configuration assembly, Discord adapters, commands, and the connected
review flow. The provider tests exercise the current production engine alongside
the retained legacy tests.

Three strict expected failures expose production limitations, without modifying
`src/`: review-queue `put` and `pop` are durable only after context exit, and an S3
config at a bucket root cannot resolve relative includes. A config under a key
prefix and graceful queue reopen are covered and pass. An expected failure turning
into a pass fails the suite, so a future source fix must update the regression test.

The SQL resume test checks a suspended workflow, queue alias restoration, and
avoiding repeated completed steps. It does not establish whole-app recovery after
a process crash, exactly-once Python execution, or replay-safe artifact delivery.
Plot tests verify delivery and image validity, not statistical or visual fidelity.
The experiment runner now invokes pytest for controlled candidate comparisons.
Grader calibration remains separate work; see the
[evaluation design](../evaluation/docs/evaluation-design.md).
