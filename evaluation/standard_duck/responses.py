"""Generate and evaluate one tutor response after a fixed conversation prefix."""

import json
from dataclasses import dataclass

from openai.types.responses import EasyInputMessage, ResponseInputParam

from src.gen_ai.ai_responses import Agent, ResponsesAPI
from evaluation.standard_duck.selection import CriterionDecisionEvaluator
from evaluation.standard_duck.types import (
    EvaluationClient,
    CombinedEvaluationResult,
    EvaluationConfig,
    EvaluationRun,
    EvaluationSummary,
    EvaluationTestConfig,
    EvaluatorContext,
    EvaluatorRequest,
    JevEvaluation,
    ResponseAction,
    RubberDuckTestConfig,
    TestOutcome,
    TestResult,
    TestSelection,
    TestSuite,
    TranscriptTurn,
)


@dataclass(frozen=True)
class PreparedEvaluation:
    """Generated candidate and JEV-selected tests awaiting OpenAI grading."""

    transcript: list[TranscriptTurn]
    candidate_action: ResponseAction
    candidate_model: str
    evaluator_model: str
    evaluator_prompt: str
    evaluator_input: EvaluatorContext
    semantic_tests: dict[str, EvaluationTestConfig]
    semantic_suites: dict[str, TestSuite]
    reference_answer_used: bool
    selection: TestSelection | None
    jev: JevEvaluation | None


def build_tutor_history(transcript: list[TranscriptTurn]) -> ResponseInputParam:
    """Build the ordinary message history used by production Standard Duck."""
    if not transcript or transcript[-1]["role"] != "student":
        raise ValueError("A prefix must end with a student message")
    # Keep the seed aligned with StandardDuckWorkflow; the parity test checks it.
    turns = [
        {"role": "user", "content": "Hi"},
        {"role": "assistant", "content": "Hello! How can I help you today?"},
        *[
            {"role": "user" if turn["role"] == "student" else "assistant", "content": turn["message"]}
            for turn in transcript
        ],
    ]
    return [EasyInputMessage(type="message", **turn).model_dump() for turn in turns]


def _evaluation_tests(
    config: EvaluationConfig,
) -> dict[str, EvaluationTestConfig]:
    standard_tests = config.get("standard_tests", {})
    if not standard_tests:
        raise ValueError("Evaluation config must define at least one standard test")
    case_tests = config.get("case_tests", {})
    duplicate_names = set(standard_tests) & set(case_tests)
    if duplicate_names:
        raise ValueError(
            f"Case tests duplicate standard tests: {sorted(duplicate_names)}"
        )
    tests = {**standard_tests, **case_tests}
    for name, test in tests.items():
        if not test.get("pass_condition"):
            raise ValueError(f"Evaluation test {name!r} needs a pass condition")
    return tests


def build_evaluator_request(
    tests: dict[str, EvaluationTestConfig],
    evaluator_input: EvaluatorContext,
) -> EvaluatorRequest:
    """Build the shared OpenAI evaluation payload for selected tests."""
    test_input: EvaluatorRequest = {
        **evaluator_input,
        "tests": [
            {
                "name": name,
                "pass_condition": test["pass_condition"],
            }
            for name, test in tests.items()
        ],
    }
    return test_input


def parse_evaluator_result(
    evaluation: CombinedEvaluationResult,
    tests: dict[str, EvaluationTestConfig],
    suites: dict[str, TestSuite],
) -> dict[str, TestResult]:
    """Validate and label one OpenAI evaluator response."""
    judgments = evaluation.results
    names = [judgment.name for judgment in judgments]
    if len(names) != len(set(names)) or set(names) != set(tests):
        raise RuntimeError("Evaluator did not return every selected test exactly once")
    return {
        judgment.name: {
            "rating": judgment.rating,
            "evidence": judgment.evidence,
            "rationale": judgment.rationale,
            "suite": suites[judgment.name],
            "evaluator": "openai",
        }
        for judgment in judgments
    }


async def _evaluate_tests(
    *,
    client: EvaluationClient,
    prepared: PreparedEvaluation,
) -> tuple[dict[str, TestResult], str]:
    """Run every JEV-selected semantic test in one OpenAI call."""
    response = await client.responses.parse(
        model=prepared.evaluator_model,
        instructions=prepared.evaluator_prompt,
        input=json.dumps(
            build_evaluator_request(
                prepared.semantic_tests,
                prepared.evaluator_input,
            ),
            indent=2,
        ),
        text_format=CombinedEvaluationResult,
        store=False,
    )
    if response.output_parsed is None:
        raise RuntimeError("Evaluator returned no test results")

    return parse_evaluator_result(
        response.output_parsed,
        prepared.semantic_tests,
        prepared.semantic_suites,
    ), response.model


def summarize_evaluation(tests: dict[str, TestResult]) -> EvaluationSummary:
    """Calculate deterministic case-level outcomes from evaluator ratings."""
    return _summarize_ratings(
        {name: result["rating"] for name, result in tests.items()}
    )


def _summarize_ratings(
    ratings: dict[str, TestOutcome],
) -> EvaluationSummary:
    blocking_tests = [
        name for name, rating in ratings.items() if rating == "fail"
    ]
    return {
        "passed": not blocking_tests,
        "score": 1 - len(blocking_tests) / len(ratings),
        "blocking_tests": blocking_tests,
    }


async def prepare_next_response(
    *,
    config: EvaluationConfig,
    transcript: list[TranscriptTurn],
    agent: Agent,
    responses_api: ResponsesAPI,
    jev_evaluator: CriterionDecisionEvaluator | None = None,
    rubber_duck_tests: dict[str, RubberDuckTestConfig] | None = None,
) -> PreparedEvaluation:
    """Generate one response and let JEV select its applicable tests."""
    configured_tests = _evaluation_tests(config)
    configured_suites: dict[str, TestSuite] = {
        **{name: "standard" for name in config["standard_tests"]},
        **{name: "case" for name in config.get("case_tests", {})},
    }
    duck_tests = rubber_duck_tests or {}
    duplicate_names = set(configured_tests) & set(duck_tests)
    if duplicate_names:
        raise ValueError(
            f"Rubber Duck tests duplicate configured tests: {sorted(duplicate_names)}"
        )
    completion = await responses_api.run_agent_turn(agent, build_tutor_history(transcript))
    message = str(completion["result"] or "").strip()
    if not message:
        raise RuntimeError("Tutor returned an empty message")
    candidate_action: ResponseAction = "direct_message"
    candidate_response: TranscriptTurn = {
        "role": "tutor",
        "message": message,
    }
    evaluator_input: EvaluatorContext = {
        "conversation_prefix": transcript,
        "candidate_response": candidate_response,
        "candidate_action": candidate_action,
        "tutor_prompt": agent.prompt,
    }
    reference_answer = config.get("reference_answer")
    if config.get("use_reference_answer", True) and reference_answer:
        evaluator_input["reference_answer"] = reference_answer

    evaluator_prompt = config.get("evaluator_prompt")
    if evaluator_prompt is None:
        raise ValueError("Combined evaluation needs an evaluator prompt")

    jev_result = None
    selected_duck_tests = {
        name: test
        for name, test in duck_tests.items()
        if test["selection"] == "always"
    }
    if jev_evaluator is not None:
        jev_result = await jev_evaluator.evaluate(
            evaluator_input,
            configured_tests,
            configured_suites,
            duck_tests,
            config.get("evaluator_prompt"),
        )
        selected_duck_tests = {
            name: duck_tests[name]
            for name in jev_result["selection"]["selected"]
        }

    semantic_suites: dict[str, TestSuite] = {
        **configured_suites,
        **{name: "rubber_duck" for name in selected_duck_tests},
    }
    return PreparedEvaluation(
        transcript=[*transcript, candidate_response],
        candidate_action=candidate_action,
        candidate_model=agent.model,
        evaluator_model=config["evaluator_model"],
        evaluator_prompt=evaluator_prompt,
        evaluator_input=evaluator_input,
        semantic_tests={**configured_tests, **selected_duck_tests},
        semantic_suites=semantic_suites,
        reference_answer_used="reference_answer" in evaluator_input,
        selection=jev_result["selection"] if jev_result is not None else None,
        jev=jev_result,
    )


def complete_evaluation(
    prepared: PreparedEvaluation,
    semantic_results: dict[str, TestResult],
    openai_evaluator_model: str,
) -> EvaluationRun:
    """Build one evaluation run from the model judgments."""
    if prepared.jev is not None and set(prepared.jev["tests"]) != set(
        semantic_results
    ):
        raise RuntimeError("OpenAI and JEV did not evaluate the same semantic tests")

    result: EvaluationRun = {
        "transcript": prepared.transcript,
        "candidate_action": prepared.candidate_action,
        "candidate_model": prepared.candidate_model,
        "openai_evaluator_model": openai_evaluator_model,
        "tests": semantic_results,
        "summary": summarize_evaluation(semantic_results),
        "reference_answer_used": prepared.reference_answer_used,
    }
    if prepared.selection is not None:
        result["selection"] = prepared.selection
    if prepared.jev is not None:
        result["jev"] = prepared.jev
    return result


async def evaluate_prepared_response(
    *,
    client: EvaluationClient,
    prepared: PreparedEvaluation,
) -> EvaluationRun:
    """Grade one prepared response synchronously with OpenAI."""
    semantic_results, evaluator_model = await _evaluate_tests(
        client=client,
        prepared=prepared,
    )
    result = complete_evaluation(prepared, semantic_results, evaluator_model)
    return result


async def evaluate_next_response(
    *,
    client: EvaluationClient,
    config: EvaluationConfig,
    transcript: list[TranscriptTurn],
    agent: Agent,
    responses_api: ResponsesAPI,
    jev_evaluator: CriterionDecisionEvaluator | None = None,
    rubber_duck_tests: dict[str, RubberDuckTestConfig] | None = None,
) -> EvaluationRun:
    """Generate, select tests with JEV, and grade one tutor response."""
    prepared = await prepare_next_response(
        config=config,
        transcript=transcript,
        agent=agent,
        responses_api=responses_api,
        jev_evaluator=jev_evaluator,
        rubber_duck_tests=rubber_duck_tests,
    )
    return await evaluate_prepared_response(
        client=client,
        prepared=prepared,
    )
