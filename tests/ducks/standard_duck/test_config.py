"""The Standard suite owns its cases, criteria, and grading defaults."""

from pathlib import Path

from .config import case_configuration, load_evaluation_suite
from src.utils.config_loader import load_configuration
from src.workflows.standard_duck.standard_duck_workflow import build_standard_agent

ROOT = Path(__file__).resolve().parents[3]


def test_standard_suite_resolves_case_criteria_and_model_defaults():
    suite = load_evaluation_suite(Path(__file__).parent / "configs")
    application = load_configuration(str(ROOT / "production-config.yaml"))
    agent = build_standard_agent(application["ducks"]["standard-rubber-duck"]["settings"]["agent"])
    assert agent.model == "gpt-5.6-luna"
    assert suite.config["evaluator_model"] == "gpt-5.6-luna"
    assert suite.config["jev_model"] == "jev-latest"
    for case in suite.cases:
        config = case_configuration(suite.config, case)
        assert config["reference_answer"] == case["reference_answer"]
        assert all(set(test) == {"pass_condition"} for test in config["standard_tests"].values())
        assert all(set(test) == {"pass_condition"} for test in config["case_tests"].values())
    assert all(set(test) == {"selection", "pass_condition"} for test in suite.rubber_duck_tests.values())
