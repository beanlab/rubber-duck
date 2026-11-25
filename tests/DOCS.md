# Tests

Component tests follow the owning application package and module. Duck tests own
scenarios, fixtures, and behavioral assertions. Shared drivers supply execution
and observation. E2E tests launch the actual application through Discord.

## Layout

| Location | Responsibility |
|---|---|
| `gen_ai/test_gen_ai.py` | Tool completion and output validation in `src/gen_ai/gen_ai.py` |
| `storage/test_sql_metrics.py` | Message, usage, and feedback storage in `src/storage/sql_metrics.py` |
| `armory/test_python_tools*.py` | Dataset delivery and table formatting in `src/armory/python_tools.py` |
| `utils/test_retry.py`, `utils/test_send_email.py` | Retry behavior across its callers and the email adapter |
| `ducks/test_conversation_lifecycle.py` | Routing, threads, restart, closure, usage, and errors shared by both ducks |
| `ducks/stats_duck/test_stats_duck_stages.py` | Decision, order, coder, and clarification stages |
| `ducks/stats_duck/test_stats_duck_workflow.py` | Complete local Stats conversations and numerical/artifact checks |
| `ducks/standard_duck/test_standard_duck_responses.py` | YAML-driven tutoring response evaluations |
| `drivers/` | Local application, Quest context, message capture, provider control, and Python execution |
| `e2e/` | App process lifecycle, simulated Discord learner, conversations, scenarios, and assessors |
| `test_evaluation_*.py` | Small checks of implemented evaluation configuration, provider adaptation, grading selection, and reports |

Tests of drivers live beside those drivers. E2E helper checks live beside the E2E
code. Test inputs belong to their duck. Application/provider fixtures are shared
explicitly by the duck and driver suites; root fixtures do not replace installed
modules. Offline collection disables EC2 credential discovery for the S3 adapter.

## Offline checks

```bash
poetry run pytest -q tests -m 'not prompt_eval' -rs
```

Without `--config`, live Discord cases skip before starting an app or bot. The
remaining skipped Debugging Practice case requires a compatible production builder.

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

```bash
poetry run pytest tests/ducks/stats_duck -m prompt_eval --run-live --config local-testing-configs/local_stats_config.yaml
```

## E2E conversations

```bash
cp local-testing-configs/discord.example.yaml local-testing-configs/discord.yaml
# Fill in your Discord IDs before running:
poetry run pytest -s tests/e2e/test_duck_conversations.py --config local-testing-configs/discord.yaml
```

Set `DISCORD_TOKEN`, `ACTOR_TOKEN`, and `OPENAI_API_KEY` in your environment or
`.env`. Stats requires the sandbox image and a Docker-compatible runtime. For
rootless Podman, `DOCKER_HOST` can be `unix://${XDG_RUNTIME_DIR}/podman/podman.sock`.
The actor bot's user ID belongs in `bot-friends`. Each configured duck needs its
own entry channel. Remove unused duck/channel entries from your personal config.
Only the example is tracked; personal configs remain ignored.

Each session resolves the chosen config into a temporary directory and uses a
fresh SQLite database. The application log is saved beside it. Usage is correlated
with the thread start-marker ID. The runner protects existing container names
and removes its own containers on exit; concurrent runs need distinct names.

## Planned coverage

Unimplemented tests are requirements in the [evaluation design](../evaluation/docs/evaluation-design.md),
not skipped declarations. Standard-specific checks still needed include greeting
and seeded history, exact production history/delivery, tool-output recording,
timeout return values, and fresh conversations. Shared lifecycle checks already
cover both production ducks. Experiment comparison orchestration remains unfinished;
add ordinary component tests as its behavior is implemented.
