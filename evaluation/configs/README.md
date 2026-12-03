# Experiment configuration reference

Each YAML file in this directory defines one experiment. Unknown fields are
rejected.

## Complete schema

| Field | Required | Accepted value | Default |
|---|---|---|---|
| `name` | yes | Non-empty string used in reports and generated directory names | — |
| `tests` | yes | Non-empty list of unique pytest paths or parametrized node IDs | — |
| `candidates` | yes | Non-empty mapping of candidate names to application-config paths | — |
| `repetitions` | no | Integer of at least 1 | `1` |
| `timeout_seconds` | no | Positive finite timeout per pytest subprocess, including setup/teardown | `600` |
| `output_directory` | no | Output path, relative to the repository root or absolute | Timestamped directory under `evaluation/results/` |

Paths are relative to the repository root or absolute. Standard case IDs come
from `tests/ducks/standard_duck/configs/cases.yaml`; Stats parameters are defined
in its Python tests. Use pytest node IDs to select individual cases. Candidate
YAML uses the application schema, including `$include`, models, and prompt files.
Grader settings/criteria remain test-owned, rather than fields in this schedule.

## Complete example

```yaml
name: standard-duck-baseline

tests:
  - tests/ducks/standard_duck/test_standard_duck_responses.py::test_prompt_response[image-flip-clarification]
candidates:
  baseline: production-config.yaml
  candidate: local-testing-configs/standard-candidate.yaml

repetitions: 3
output_directory: evaluation/results/standard-duck-baseline
```

The parser is `evaluation/config.py::load_experiment_specification`:
`yaml.safe_load` followed by `ExperimentSpecification` validation. The runner
invokes pytest with `--config <candidate>` and `--run-live`; tests load the
application config and credentials through their normal fixtures. Existing
output directories are rejected to protect saved evidence. See the
[configuration/credential map](../../tests/configuration.md) and
[candidate examples](../docs/evaluation-design.md).
