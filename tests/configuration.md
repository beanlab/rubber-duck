# Test configuration and credentials

Run commands from the repository root. Pytest `--config` selects an application
config, not a grading file or an experiment schedule. Both ducks use that same
option and application schema.

## Files and their readers

| Input | What it contains | Code that reads it |
|---|---|---|
| `production-config.yaml`, or pytest `--config <path>` | Named `duck-factories` registry, duck settings, candidate models/prompts, and container settings; local workflow fixtures supply isolated SQL/channels | [`drivers/fixtures.py::application_config`](drivers/fixtures.py); the default is `production-config.yaml` |
| [`e2e/config.yaml`](e2e/config.yaml), selected explicitly with `--config` | Shared test server/channel/actor IDs, timeouts, local datasets, production duck definitions | [`e2e/conftest.py::get_rubber_duck_config_path`](e2e/conftest.py), then `rubber_duck_config_path`; resolves includes, substitutes temporary SQL, and writes a resolved YAML for the app subprocess |
| Application YAML/JSON and `$include` references | Application settings using the production schema | [`src/utils/config_loader.py::load_configuration`](../src/utils/config_loader.py) → `_load_config` → `_parse_config_from_content` (`yaml.safe_load`) → `_resolve_includes`; [`src/main.py`](../src/main.py) reads the subprocess's resolved config |
| Standard [`config.yaml`](ducks/standard_duck/configs/config.yaml), [`cases.yaml`](ducks/standard_duck/configs/cases.yaml), [`rubber_duck_tests.yaml`](ducks/standard_duck/configs/rubber_duck_tests.yaml) | Grader settings, conversation prefixes/reference answers, pass conditions | [`standard_duck/config.py::load_evaluation_suite`](ducks/standard_duck/config.py) → `_load_yaml` (`yaml.safe_load`); called at collection by `test_standard_duck_responses.py` |
| [`evaluation/configs/*.yaml`](../evaluation/configs/) | Pytest selections, named candidate application configs, repetitions, timeout, output directory | [`evaluation/config.py::load_experiment_specification`](../evaluation/config.py) uses `yaml.safe_load` and Pydantic; [`experiment.py::run_tests`](../evaluation/experiment.py) passes each candidate as pytest `--config` |
| `settings.agent.prompt_files`; Stats stage Markdown | Instructions sent to the candidate model | Production `build_standard_agent` / `build_stats_agent` read the files; Stats `_stage_agent` adds stage instructions. Test-only `settings.stage_prompt_files` overrides are staged by [`stats_duck/fixtures.py`](ducks/stats_duck/fixtures.py) |
| Environment variables or root `.env` | API tokens, independent of application YAML | `load_dotenv()` in [`drivers/fixtures.py::provider_client`](drivers/fixtures.py), [`test_standard_duck_responses.py::test_prompt_response`](ducks/standard_duck/test_standard_duck_responses.py), and [`e2e/conftest.py::rubber_duck_run`](e2e/conftest.py); the app also calls it in `src.main` |

Application `$include` paths resolve relative to the including file. Agent prompt
paths, experiment test paths, and experiment candidate paths follow the repository
working directory. Standard grading and experiment YAML have their own validated
schemas; they do not support the application's `$include` processing.

```mermaid
flowchart TD
    Spec[Experiment YAML] --> Load[evaluation/config.py]
    Load --> Runner[evaluation/experiment.py]
    CLI[Direct pytest command] --> Select[pytest --config application.yaml]
    Runner --> Select
    Select --> Local[drivers/fixtures.py application_config]
    Select --> E2E[e2e/conftest.py rubber_duck_config_path]
    Local --> Loader[src/utils/config_loader.py]
    E2E --> Loader
    Loader --> Includes[Resolve application YAML and includes]
    Includes --> Build[Production duck builders and Markdown prompts]
    E2E --> Temp[Resolved YAML with temporary SQLite]
    Temp --> Main[src.main subprocess reads via same loader]
    Criteria[Standard grading YAML] --> Suite[standard_duck/config.py]
    Suite --> Graders[OpenAI and JEV graders]
    Env[Environment or .env] --> Clients[Provider and Discord clients]
```

## Credentials and execution

| Run | Required credentials | Enable/select |
|---|---|---|
| Scripted workflows and component checks | None | Ordinary pytest; omit E2E `--config` |
| Stats live stages/workflows | `OPENAI_API_KEY` | `-m prompt_eval --run-live`; execution also needs Docker/image |
| Standard live response evaluations | `OPENAI_API_KEY`, `JEV_API_KEY` | `-m prompt_eval --run-live` |
| Discord E2E | `DISCORD_TOKEN`, `ACTOR_TOKEN`, `OPENAI_API_KEY` | `--config tests/e2e/config.yaml`; Stats also needs Docker/image |
| Repeated experiments | Credentials required by the selected pytest cases | `./evaluation/run <spec>` enables `--run-live` itself |

Use exported environment variables in automation and `.env` locally. Existing
environment variables take precedence over `.env`. Example variable names:

```dotenv
OPENAI_API_KEY=...
JEV_API_KEY=...
DISCORD_TOKEN=...
ACTOR_TOKEN=...
```

The restored E2E YAML contains Discord IDs/settings, not API tokens. The
application loader logs resolved settings at DEBUG, so API tokens must stay
outside that YAML. Root `.env` and personal application configs under
`local-testing-configs/` are ignored by Git.

`--run-live` gates `prompt_eval` cases only. E2E uses explicit `--config` and
available credentials as its gate. Passing `--config` while selecting the whole
`tests/` tree can therefore start Discord even with `-m 'not prompt_eval'`.
Select `tests/ducks` when configuring only local duck runs.

## Restored shared Discord environment

Commit `286040b` (2026-11-25, `fix(e2e): isolate Discord sessions and track complete
conversations`) removed `tests/e2e/config.yaml` and introduced
`local-testing-configs/discord.example.yaml`.

The shared config is restored under `tests/e2e/`, replacing that template. It
retains the historical server/channel/actor IDs and CS Stats introduction, reuses
production definitions through includes, stages local datasets, and sets
30-second inactivity timeouts compatible with the E2E learner. The old
100/300-second values exceeded the learner's 30/60-second idle waits. The IDs
still need verification against the actual test Discord environment.

Explicit config selection, fresh per-session SQLite, and protection of existing
container names remain in place. This shared overlay names its sandbox
`evaluation-stats-sandbox`; it is intended for the Discord process. Local Stats
fixtures instead look up the logical `stats-python-sandbox` definition from
production or a matching candidate application config and choose their own
execution dependency.

For personal Discord settings, create an ignored override:

```yaml
# local-testing-configs/discord.yaml
$include: ../tests/e2e/config.yaml
bot-friends:
  - YOUR_ACTOR_BOT_USER_ID
```

Override the existing server/channel keys as needed. Dictionary includes merge;
adding a differently named server retains the shared one. To replace the entire
environment, copy the shared config and adjust its relative include paths.

```bash
poetry run pytest -s tests/e2e/test_duck_conversations.py --config tests/e2e/config.yaml
```

## Standardization and deployment proposal

The current ignored personal configs already share production duck definitions:

| Personal file | Differences observed | Recommendation |
|---|---|---|
| `local_adrian_config.yaml` | Standard-only SQLite environment; production agent/settings includes; 300-second channel timeout; no sandbox | Keep for interactive local app use. Prompt tests can use production directly unless evaluating a candidate. Its 300-second timeout is not suitable for the current E2E learner. |
| `local_adrian_stats_config.yaml` | Stats-only; includes production sandbox and changes resources; 10-second channel timeout | Keep the include pattern for local Stats app/candidate use. Local workflow fixtures supply their own channel timeout and data, so those app channel settings do not control the test journey. |
| `local_adrian_discord_config.yaml` | Stats-only; 30-second channel timeout; duplicates image/settings/resources for `evaluation-stats-sandbox` | Replace duplication with an include of the restored shared E2E config, overriding only personal channel/actor settings. The restored config now includes the production sandbox definition. |

Personal files are inspected but not modified or committed by this change.

Keep one application-config schema and `--config` convention for both ducks.
Keep shared E2E settings beside E2E, personal overrides ignored, and API tokens
in the existing environment-variable convention. Keep grading criteria beside
their duck and experiment scheduling under `evaluation/configs/`; those files
have distinct purposes and readers. No additional config parser is needed.

Stats cases remain ordinary pytest parameters and assertions. Standard's current
semantic cases remain YAML. Both already run through pytest and the same
experiment runner; changing their case storage is unnecessary for consistent
execution. New Standard full-workflow journeys should use the shared application
drivers, following Stats' pattern.

Deployment currently does **not** run pytest. The workflows
[`validate-pr.yml`](../.github/workflows/validate-pr.yml) and
[`ci-cd.yml`](../.github/workflows/ci-cd.yml) build/deploy the image. The
[`Dockerfile`](../Dockerfile) installs main dependencies only and copies source,
datasets, and rubrics; [`.dockerignore`](../.dockerignore) excludes tests,
evaluation, local configs, and `.env`. Moving YAML into tests does not change
that boundary. Runtime production tokens are loaded by
[`aws/scripts/deploy-container.sh`](../aws/scripts/deploy-container.sh) from AWS
Secrets Manager into container environment variables, rather than application YAML.

Recommended next deployment setup, **not implemented here**:

1. Run the offline pytest suite from a repository checkout with dev dependencies
   before building/promoting the image. No provider credentials are required.
2. Run paid evaluations separately on demand or before promotion against test
   resources. Supply test credentials as environment variables. E2E also needs
   access to the test Discord channels and the sandbox image/runtime.
3. Keep one Standard and one Stats Discord smoke journey. Put broader capability
   coverage in local scripted/live tests, where failures are easier to diagnose.
   Treat missing credentials, skipped selected cases, or missing Docker as an
   incomplete live validation, not a successful deployment gate. The experiment
   runner already distinguishes incomplete results from success.

See the [conversation-derived case plan](case-plan.md) for the next test inputs.
