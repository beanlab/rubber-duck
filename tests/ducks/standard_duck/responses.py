"""Generate and grade one Standard Duck response after a fixed prefix."""

import json
from collections.abc import Callable

from openai.types.responses import EasyInputMessage, ResponseInputParam

from src.gen_ai.ai_responses import Agent, ResponsesAPI
from tests.ducks.standard_duck.selection import CriterionDecisionEvaluator
from tests.ducks.standard_duck.types import (
    CombinedEvaluationResult,
    EvaluationClient,
    EvaluationConfig,
    EvaluationRun,
    EvaluationSummary,
    EvaluationTestConfig,
    EvaluatorContext,
    TestResult,
    TestSuite,
    TranscriptTurn,
    RubberDuckTestConfig,
)


def build_tutor_history(transcript: list[TranscriptTurn]) -> ResponseInputParam:
    """Build the ordinary message history used by production Standard Duck."""
    if not transcript or transcript[-1]["role"] != "student":
        raise ValueError("A prefix must end with a student message")
    # Keep the seed aligned with StandardDuckWorkflow; the parity test checks it.
    turns = [("user", "Hi"), ("assistant", "Hello! How can I help you today?")]
    turns.extend(
        ("user" if turn["role"] == "student" else "assistant", turn["message"])
        for turn in transcript
    )
    return [
        EasyInputMessage(role=role, content=message, type="message").model_dump()
        for role, message in turns
    ]


def _evaluation_tests(config: EvaluationConfig) -> dict[str, EvaluationTestConfig]:
    standard_tests = config.get("standard_tests", {})
    if not standard_tests:
        raise ValueError("Evaluation config must define at least one standard test")
    case_tests = config.get("case_tests", {})
    duplicate_names = set(standard_tests) & set(case_tests)
    if duplicate_names:
        raise ValueError(f"Case tests duplicate standard tests: {sorted(duplicate_names)}")
    tests = {**standard_tests, **case_tests}
    for name, test in tests.items():
        if not test.get("pass_condition"):
            raise ValueError(f"Evaluation test {name!r} needs a pass condition")
    return tests


def summarize_evaluation(tests: dict[str, TestResult]) -> EvaluationSummary:
    blocking = [name for name, result in tests.items() if result["rating"] == "fail"]
    return {
        "passed": not blocking,
        "score": 1 - len(blocking) / len(tests),
        "blocking_tests": blocking,
    }


async def _grade_response(
    client: EvaluationClient,
    config: EvaluationConfig,
    context: EvaluatorContext,
    tests: dict[str, EvaluationTestConfig],
    suites: dict[str, TestSuite],
) -> tuple[dict[str, TestResult], str]:
    response = await client.responses.parse(
        model=config["evaluator_model"],
        instructions=config["evaluator_prompt"],
        input=json.dumps({
            **context,
            "tests": [
                {"name": name, "pass_condition": test["pass_condition"]}
                for name, test in tests.items()
            ],
        }, indent=2),
        text_format=CombinedEvaluationResult,
        store=False,
    )
    if response.output_parsed is None:
        raise RuntimeError("Evaluator returned no test results")
    judgments = response.output_parsed.results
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
    }, response.model


async def evaluate_next_response(
    *,
    client: EvaluationClient,
    config: EvaluationConfig,
    transcript: list[TranscriptTurn],
    agent: Agent,
    responses_api: ResponsesAPI,
    jev_evaluator: CriterionDecisionEvaluator | None = None,
    rubber_duck_tests: dict[str, RubberDuckTestConfig] | None = None,
    on_response: Callable[[str], None] | None = None,
) -> EvaluationRun:
    """Generate a response, select criteria with JEV, and grade with OpenAI."""
    tests = _evaluation_tests(config)
    suites: dict[str, TestSuite] = {
        **{name: "standard" for name in config["standard_tests"]},
        **{name: "case" for name in config.get("case_tests", {})},
    }
    duck_tests = rubber_duck_tests or {}
    duplicates = set(tests) & set(duck_tests)
    if duplicates:
        raise ValueError(f"Rubber Duck tests duplicate configured tests: {sorted(duplicates)}")
    if config.get("evaluator_prompt") is None:
        raise ValueError("Combined evaluation needs an evaluator prompt")

    completion = await responses_api.run_agent_turn(agent, build_tutor_history(transcript))
    message = str(completion["result"] or "").strip()
    if not message:
        raise RuntimeError("Tutor returned an empty message")
    if on_response is not None:
        on_response(message)
    candidate: TranscriptTurn = {"role": "tutor", "message": message}
    context: EvaluatorContext = {
        "conversation_prefix": transcript,
        "candidate_response": candidate,
        "candidate_action": "direct_message",
        "tutor_prompt": agent.prompt,
    }
    if config.get("use_reference_answer", True) and config.get("reference_answer"):
        context["reference_answer"] = config["reference_answer"]

    selected = [name for name, test in duck_tests.items() if test["selection"] == "always"]
    jev = None
    if jev_evaluator is not None:
        jev = await jev_evaluator.evaluate(
            context, tests, suites, duck_tests, config["evaluator_prompt"],
        )
        selected = jev["selection"]["selected"]
    tests.update({name: duck_tests[name] for name in selected})
    suites.update({name: "rubber_duck" for name in selected})
    judgments, evaluator_model = await _grade_response(client, config, context, tests, suites)
    if jev is not None and set(jev["tests"]) != set(judgments):
        raise RuntimeError("OpenAI and JEV did not evaluate the same semantic tests")
    result: EvaluationRun = {
        "transcript": [*transcript, candidate],
        "candidate_action": "direct_message",
        "candidate_model": agent.model,
        "openai_evaluator_model": evaluator_model,
        "tests": judgments,
        "summary": summarize_evaluation(judgments),
        "reference_answer_used": "reference_answer" in context,
    }
    if jev is not None:
        result.update(selection=jev["selection"], jev=jev)
    return result
