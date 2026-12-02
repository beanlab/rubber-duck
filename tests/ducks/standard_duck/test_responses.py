"""Test the fixed-prefix evaluation plumbing without live model calls.

The fake client verifies conversation-history conversion, one-response
generation, combined evaluation, evaluator input boundaries, prompt selection,
configured pass conditions, and deterministic summaries. It does not test
whether a real evaluator's tutoring-quality judgments are valid.
"""

from pathlib import Path

import pytest
from pydantic import TypeAdapter

from src.gen_ai.ai_responses import Agent, ResponsesAPI
from tests.drivers.quest import run_in_workflow
from tests.ducks.standard_duck.config import load_evaluation_suite
from tests.ducks.standard_duck.responses import (
    build_tutor_history,
    evaluate_next_response,
)
from tests.ducks.standard_duck.console import print_prompt_summary
from tests.ducks.standard_duck.types import (
    CombinedEvaluationResult,
    EvaluatorRequest,
    NamedEvaluationResult,
    RubberDuckTestConfig,
    TranscriptTurn,
)
from tests.ducks.standard_duck.fakes import FakeOpenAIClient


PROMPT_CONFIG_DIRECTORY = Path(__file__).resolve().parent / "configs"


def test_openai_evaluator_reasons_before_returning_its_verdict() -> None:
    assert list(NamedEvaluationResult.model_fields) == [
        "name",
        "evidence",
        "rationale",
        "rating",
    ]


@pytest.mark.anyio
async def test_generates_once_and_runs_each_configured_test(
    capsys: pytest.CaptureFixture[str],
) -> None:
    prefix: list[TranscriptTurn] = [
        {"role": "student", "message": "I need help."},
        {"role": "tutor", "message": "What have you tried?"},
        {"role": "student", "message": "I do not know where to start."},
    ]
    shared_config = load_evaluation_suite(PROMPT_CONFIG_DIRECTORY).config
    configured_tests = shared_config["standard_tests"]
    config = shared_config.copy()
    config["evaluator_model"] = "test-evaluator-model"
    config["reference_answer"] = "Identify the required output first."
    config["standard_tests"] = {
        "factual_correctness": configured_tests["factual_correctness"],
    }
    config["case_tests"] = {
        "case_actionability": {
            "pass_condition": "The response gives the learner a feasible, specific next step.",
        },
    }
    client = FakeOpenAIClient()
    agent = Agent(
        name="RubberDuck",
        prompt="Tutor prompt",
        model="test-model",
        reasoning="low",
    )
    rubber_duck_tests: dict[str, RubberDuckTestConfig] = {
        "concise_response": {
            "selection": "always",
            "pass_condition": "The response is concise.",
        },
    }

    observed_replies = []

    def observe_reply(message):
        assert not client.parse_params, "Response evidence must be captured before grading starts"
        observed_replies.append(message)

    result = await run_in_workflow(
        evaluate_next_response,
        client=client,
        config=config,
        transcript=prefix,
        agent=agent,
        responses_api=ResponsesAPI({"max_retries": 0, "delay": 0, "backoff": 1}, client),
        rubber_duck_tests=rubber_duck_tests,
        on_response=observe_reply,
    )

    assert result["transcript"][-1] == {
        "role": "tutor",
        "message": "What output does the assignment require?",
    }
    assert observed_replies == [result["transcript"][-1]["message"]]
    assert result["reference_answer_used"] is True
    assert result["candidate_action"] == "direct_message"
    assert result["candidate_model"] == "test-model"
    assert result["openai_evaluator_model"] == "test-evaluator-model-version"
    assert client.create_calls == 1
    assert client.create_params == {
        "model": "test-model",
        "instructions": "Tutor prompt",
        "tools": [],
        "tool_choice": "auto",
        "reasoning": {"effort": "low"},
    }
    assert set(result["tests"]) == {
        "factual_correctness",
        "case_actionability",
        "concise_response",
    }
    assert result["tests"]["factual_correctness"]["rating"] == "pass"
    assert result["tests"]["factual_correctness"]["suite"] == "standard"
    assert result["tests"]["case_actionability"]["rating"] == "fail"
    assert result["tests"]["case_actionability"]["suite"] == "case"
    assert result["tests"]["concise_response"]["suite"] == "rubber_duck"
    assert result["summary"] == {
        "passed": False,
        "score": 1 - 1 / 3,
        "blocking_tests": ["case_actionability"],
    }
    assert client.create_input == build_tutor_history(prefix)
    assert len(client.parse_params) == 1
    call = client.parse_params[0]
    evaluator_input = TypeAdapter(EvaluatorRequest).validate_json(call.input)
    assert call.instructions == config.get("evaluator_prompt")
    configured_tests = {
        **config["standard_tests"],
        **config.get("case_tests", {}),
        "concise_response": rubber_duck_tests["concise_response"],
    }
    assert call.model == "test-evaluator-model"
    assert evaluator_input["conversation_prefix"] == prefix
    assert evaluator_input["candidate_response"] == result["transcript"][-1]
    assert evaluator_input["candidate_action"] == "direct_message"
    assert evaluator_input.get("reference_answer") == config.get("reference_answer")
    assert all(
        set(test) == {"name", "pass_condition"}
        for test in evaluator_input["tests"]
    )
    assert {
        test["name"]: test["pass_condition"] for test in evaluator_input["tests"]
    } == {
        name: test["pass_condition"]
        for name, test in configured_tests.items()
    }
    assert call.text_format is CombinedEvaluationResult

    print_prompt_summary([result])
    assert capsys.readouterr().out == ""


@pytest.mark.anyio
@pytest.mark.parametrize("names", [None, [], ["accuracy", "accuracy"], ["unrequested"]],
                         ids=["no-output", "missing", "duplicate", "unknown"])
async def test_invalid_judge_results_are_rejected(names):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    parsed = None if names is None else CombinedEvaluationResult.model_validate({
        "results": [
            {"name": name, "rating": "pass", "evidence": [], "rationale": "Check"}
            for name in names
        ],
    })
    client = FakeOpenAIClient()
    client.parse = AsyncMock(return_value=SimpleNamespace(output_parsed=parsed, model="judge"))
    with pytest.raises(RuntimeError, match="no test results|exactly once"):
        await run_in_workflow(
            evaluate_next_response,
            client=client,
            config={"evaluator_model": "judge", "evaluator_prompt": "Grade accuracy",
                    "standard_tests": {"accuracy": {"pass_condition": "Correct"}}},
            transcript=[{"role": "student", "message": "A question"}],
            agent=Agent(name="standard", model="test-model", prompt="Tutor prompt"),
            responses_api=ResponsesAPI({"max_retries": 0, "delay": 0, "backoff": 1}, client),
        )


@pytest.mark.anyio
@pytest.mark.parametrize("prompt_override", [False, True])
async def test_standard_entrypoint_runs_judging_inside_quest(monkeypatch, tmp_path, prompt_override):
    from collections import defaultdict
    from contextlib import asynccontextmanager

    import tests.ducks.standard_duck.test_standard_duck_responses as suite
    from tests.ducks.standard_duck.fakes import FakeJevClient
    from src.utils.config_loader import load_configuration

    application_config = load_configuration(str(Path(__file__).resolve().parents[3] / "production-config.yaml"))
    settings = application_config["ducks"]["standard-rubber-duck"]["settings"]["agent"]
    if prompt_override:
        prompt = tmp_path / "candidate.md"
        prompt.write_text("CONFIGURED PROMPT CANDIDATE")
        settings["prompt_files"] = [str(prompt)]
        settings["engine"] = "candidate-model"

    tutor = FakeOpenAIClient()
    tutor.ratings = defaultdict(lambda: "pass")
    judge = FakeJevClient()

    @asynccontextmanager
    async def open_tutor(**_kwargs):
        yield tutor

    @asynccontextmanager
    async def open_judge(**_kwargs):
        yield judge

    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    monkeypatch.setenv("JEV_API_KEY", "fake")
    monkeypatch.setattr(suite, "load_dotenv", lambda: None)
    monkeypatch.setattr(suite, "AsyncOpenAI", open_tutor)
    monkeypatch.setattr(suite, "AsyncTypeSafeClient", open_judge)
    results = []
    properties = {}
    await suite.test_prompt_response(suite.SUITE.cases[0], results, application_config, properties.__setitem__)
    assert tutor.create_calls == 1
    assert judge.models
    assert len(tutor.parse_params) == 1
    assert len(results) == 1 and results[0][1]["summary"]["passed"]
    assert properties["metric.score"] == 1
    assert properties["evidence"]
    assert tutor.create_params["model"] == settings["engine"]
    if prompt_override:
        assert tutor.create_params["instructions"].strip() == "CONFIGURED PROMPT CANDIDATE"

@pytest.mark.anyio
async def test_experiment_cli_uses_the_production_response_engine(monkeypatch, tmp_path):
    from collections import defaultdict
    from unittest.mock import AsyncMock

    from evaluation import experiment
    from evaluation.config import ExperimentModels, ExperimentSpecification
    from tests.ducks.standard_duck.fakes import FakeJevClient

    tutor, judge = FakeOpenAIClient(), FakeJevClient()
    tutor.ratings = defaultdict(lambda: "pass")
    tutor_context, judge_context = AsyncMock(), AsyncMock()
    tutor_context.__aenter__.return_value = tutor
    judge_context.__aenter__.return_value = judge
    monkeypatch.setattr(experiment, "AsyncOpenAI", lambda **_kwargs: tutor_context)
    monkeypatch.setattr(experiment, "AsyncTypeSafeClient", lambda **_kwargs: judge_context)
    monkeypatch.setattr(experiment, "load_dotenv", lambda: None)
    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    monkeypatch.setenv("JEV_API_KEY", "fake")
    specification = ExperimentSpecification(
        name="production-path", models=ExperimentModels(response="candidate", evaluator="judge", jev="selector"),
        cases=["image-flip-clarification"], output_directory=tmp_path / "experiment",
    )
    results, path = await experiment.run_recorded_experiment(specification)
    assert path.is_file() and (path.parent / "report.md").is_file()
    trial, = results.trials
    assert trial.error is None and trial.evaluation["summary"]["passed"]
    assert trial.evaluation["candidate_action"] == "direct_message"
    assert tutor.create_params["model"] == "candidate" and tutor.create_params["tools"] == []
    assert all(item["type"] == "message" for item in tutor.create_input)
    assert tutor.create_input[-1]["role"] == "user"
    assert results.candidate.tools == []
