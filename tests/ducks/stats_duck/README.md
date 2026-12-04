# Stats Duck tests

Stats uses ordinary pytest parameters and assertions. Local journeys run real
routing, Quest, SQLite, production builders, stage transitions, and result
delivery. The [application/test diagram](../../DOCS.md#how-the-tests-follow-the-app)
shows the shared path; the [Stats workflow map](workflow-tests.md) connects
individual production steps to their test functions.

## Implemented coverage

| File | What it checks |
|---|---|
| `test_stats_duck_stages.py` | Live decision/order/coder/clarification capabilities; deterministic malformed-output checks and numerical assertion validation |
| `test_stats_duck_workflow.py` | Mean/median, inventory/description, clarification, text/table/image delivery, follow-ups, caching, one code repair, and provider retries |
| `test_fixtures.py` | Prompt overrides, invalid paths/stages, and cleanup on setup/body failures |
| `fixtures.py`, `conftest.py` | Known CSV datasets, production duck construction, optional stage prompt overrides, selected execution dependency |
| `fakes.py`, `assertions.py` | Scripted SDK responses and Stats-specific outcome checks |
| `../test_conversation_lifecycle.py` | Thread creation, ownership, restart, closure, feedback queueing, metrics, and errors shared with Standard |

Selected workflow cases have `scripted` and `live` provider parameters. Both
variants share outcome assertions. Scripted responses replace the model boundary;
trusted supplied Python runs in a local subprocess. Live-generated Python uses
the production container sandbox. A live stage-only case cannot execute code on
the host. Dataset listing/description needs no code execution.

Live tests that generate Python also require a `gpt-5.6-luna` review of the
actual code (after any repair) against the request and dataset metadata. This
adds one paid call per otherwise-passing live case; scripted cases stay offline.
The verdict and reason are recorded alongside the existing outcome assertions.

## Run

```bash
# Offline local workflows and fixture checks.
poetry run pytest -q tests/ducks/stats_duck -m 'not prompt_eval'

# Paid live stages/workflows; OPENAI_API_KEY, plus Docker/image for execution.
poetry run pytest tests/ducks/stats_duck -m prompt_eval --run-live -rs

# Same live test with a candidate application config.
poetry run pytest tests/ducks/stats_duck -m prompt_eval --run-live --config production-config.yaml

# Repeated candidate runs through the same pytest tests.
./evaluation/run stats-duck-baseline
```

For real Discord transport, use `tests/e2e/test_duck_conversations.py` with
`--config tests/e2e/config.yaml`. That is a separate execution boundary.
See [configuration and credentials](../../configuration.md) for all YAML readers,
required variables, includes, and path rules.

## Add cases

Append a `pytest.param` row for another input with the same behavior, or add a
normal test function for a distinct assertion. Reuse shared application drivers
and Stats-owned datasets. Expected numbers must come from an independent oracle;
a canned sandbox output or valid PNG alone does not prove the requested analysis.
Use the same scenario/assertions for scripted and live variants where applicable.

Stage prompt candidates use `settings.stage_prompt_files` with `decision`,
`order`, `coder`, or `clarification`. Base instructions use
`settings.agent.prompt_files`, just as Standard does. The fixture stages candidate
files during production construction without changing `src/`.

The [conversation-derived plan](../../case-plan.md#stats-prioritize-preserving-the-requested-operation)
prioritizes filters, conditional proportions, inference, explicit parameters,
regression follow-ups, and delivered result content beyond current simple cases.
Plot statistical/visual fidelity and complete crash recovery remain outside the
implemented checks; see [coverage boundaries](../../DOCS.md#coverage-boundaries).
