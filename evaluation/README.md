# Evaluation

This package runs existing pytest cases against named application-config
candidates and repetitions. Tests own scenarios, model calls, grading, and
assertions; the runner owns subprocesses, evidence, and comparison reports.
Standard and Stats use the same implemented pytest execution path.

See the [test guide](../tests/DOCS.md) for application-flow diagrams and the
[configuration guide](../tests/configuration.md) for YAML readers and credentials.

## Layout

- `experiment.py`: CLI and isolated pytest subprocess execution.
- `config.py` and `configs/`: validated experiment specifications.
- `pytest_plugin.py`: test-owned live progress and evidence properties.
- `process.py`: owned subprocess cleanup, also used by Discord E2E.
- `results.py`: JUnit outcomes, measurements, and structured evidence.
- `report.py`: prompt overview, case index, and individual assessment pages.
- `docs/`: [current design/usage](docs/evaluation-design.md) and
  [dated research background](docs/README.md).

Cases and grading live in `tests/ducks/`. Shared local execution lives in
`tests/drivers/`; real Discord execution and its assessor/usage helpers live in
`tests/e2e/`.

## Run an existing prompt experiment

From the repository root:

```bash
./evaluation/run standard-duck-baseline
./evaluation/run evaluation/configs/standard-duck-baseline.yaml
```

Each specification selects pytest paths/node IDs, candidate application configs,
and repetitions. The runner passes each candidate as pytest `--config` and enables
`--run-live`. Standard live response cases require `OPENAI_API_KEY` and
`JEV_API_KEY`; Stats live cases require `OPENAI_API_KEY`, plus Docker/image when
executing generated code. Selected E2E cases additionally require Discord
credentials and test channels. Ordinary pytest still requires `--run-live` for
`prompt_eval` cases. See the [configuration reference](configs/README.md).

Reports go under `evaluation/results/` by default: `report.md` summarizes prompt
candidates, `cases.md` links to individual conversations/assessments in `evidence/`,
and `results.json` retains structured outcomes and test-provided properties.
Each candidate/repetition also retains pytest logs and JUnit evidence. Generated
results and runs are ignored. Evaluation files are excluded from the production
image; current deployment does not invoke the runner or pytest.

## Offline checks

```bash
poetry run pytest tests/test_evaluation_config.py tests/test_evaluation_experiment.py tests/test_evaluation_reporting.py
```

These tests validate the runner, including actual pytest subprocesses, without
paid model calls. Use the [Standard](../tests/ducks/standard_duck/README.md) and
[Stats](../tests/ducks/stats_duck/README.md) guides for behavioral tests and the
[conversation-derived case plan](../tests/case-plan.md) for proposed coverage.
