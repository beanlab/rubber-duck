# Standard Duck tests

Standard uses the same pytest application drivers and production builder pattern
as Stats. Local workflow checks exercise real routing, Quest, SQL, history, and
delivery with scripted provider responses. Live fixed-prefix evaluations measure
the quality of one next tutor reply. The
[application/test diagram](../../DOCS.md#how-the-tests-follow-the-app) shows where
each enters the application.

## Implemented coverage

| File | What it checks |
|---|---|
| `test_standard_duck_workflow.py` | Production/evaluation history parity, follow-ups, empty replies, returned history, and recorded messages |
| `test_standard_duck_responses.py` | One live response per YAML prefix, criterion selection, OpenAI/JEV grading, and quality measurements |
| `test_config.py`, `test_responses.py`, `test_selection.py`, `test_console.py` | Offline checks of configuration, generation/grading contracts, criteria selection, and reporting |
| `configs/` | Four current conversation checkpoints, shared semantic criteria, and Rubber Duck-specific criteria |
| `../test_conversation_lifecycle.py` | Thread creation, ownership, restart, closure, feedback queueing, metrics, and errors shared with Stats |

The response evaluator uses the production `build_standard_agent` and
`ResponsesAPI`. Its prefix includes the same initial greeting as the app. The
reference answer reaches graders only. Every OpenAI criterion must pass; JEV
scores and agreement are reported for comparison. A passing next-response case
does not establish complete conversation quality.

## Run

```bash
# Offline workflows and evaluation-helper checks.
poetry run pytest -q tests/ducks/standard_duck -m 'not prompt_eval'

# Paid response evaluations; OPENAI_API_KEY and JEV_API_KEY.
poetry run pytest tests/ducks/standard_duck -m prompt_eval --run-live -s

# Same tests with candidate application settings.
poetry run pytest tests/ducks/standard_duck -m prompt_eval --run-live --config production-config.yaml

# Repeated candidate runs through the same pytest tests.
./evaluation/run standard-duck-baseline
```

For real Discord transport, use `tests/e2e/test_duck_conversations.py` with
`--config tests/e2e/config.yaml`. See
[configuration and credentials](../../configuration.md) for YAML readers, path
rules, environment variables, and the shared Discord environment.

## Add cases

Add a fixed-prefix response case to `configs/cases.yaml` using the
[case/criterion schema](configs/README.md). Define evaluator-only facts and
specific pass conditions rather than treating historical tutor replies as ideal.
Use `run_conversation` from `tests/drivers/application.py` for new full-workflow
journeys, following Stats' pattern, and keep their expected behaviors in this
suite. Direct assertions suit history, delivery, and syntax; semantic grading
suits teaching quality.

The [conversation-derived plan](../../case-plan.md#standard-prioritize-responding-to-demonstrated-understanding)
prioritizes necessary concept explanations, direct answers to specific questions,
and adaptation after confusion. The raw conversation corpus is not a pytest or
deployment dependency.
