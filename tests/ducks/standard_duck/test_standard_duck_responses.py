"""Run the live fixed-prefix tutor-response experiment.

Each YAML case supplies a model-visible conversation prefix and an
evaluator-only reference answer. The test generates one tutor response, uses
JEV to select applicable Standard Duck criteria, and evaluates the selected
criteria against that response. It prints case and prompt-level measurements
with ``-s``.

Every selected, standard, and case-specific criterion must pass for a case to pass. The
experiment still evaluates only the next response conditional on the supplied
prefix; it does not establish how the prompt would conduct the complete
conversation.
"""

import os
from pathlib import Path

import pytest
from dotenv import load_dotenv
from openai import AsyncOpenAI
from typesafe_sdk import AsyncTypeSafeClient

from src.workflows.standard_duck.standard_duck_workflow import build_standard_agent
from src.gen_ai.ai_responses import ResponsesAPI
from src.gen_ai.jev_responses import JevAPI
from evaluation.standard_duck.config import case_configuration, load_evaluation_suite
from evaluation.standard_duck.responses import evaluate_next_response
from evaluation.standard_duck.console import (
    evaluation_failure_message,
    print_case_evaluation,
)
from evaluation.standard_duck.selection import CriterionDecisionEvaluator
from evaluation.standard_duck.types import (
    EvaluationCase,
    EvaluationRun,
)
from tests.drivers.quest import run_in_workflow


TEST_ROOT = Path(__file__).resolve().parent
SUITE = load_evaluation_suite(TEST_ROOT / "configs")


def case_id(case: EvaluationCase) -> str:
    return case["id"]


@pytest.mark.anyio
@pytest.mark.prompt_eval
@pytest.mark.parametrize("case", SUITE.cases, ids=case_id)
async def test_prompt_response(
    case: EvaluationCase,
    prompt_case_results: list[tuple[EvaluationCase, EvaluationRun]],
    application_config: dict,
) -> None:
    """Generate one response and apply every configured evaluation test."""
    load_dotenv()
    openai_key = os.getenv("OPENAI_API_KEY")
    jev_key = os.getenv("JEV_API_KEY")
    if not openai_key or not jev_key:
        pytest.skip(
            "OPENAI_API_KEY and JEV_API_KEY are required for live prompt evaluations."
        )

    config = case_configuration(SUITE.config, case)
    agent = build_standard_agent(
        application_config["ducks"]["standard-rubber-duck"]["settings"]["agent"]
    )
    async with (
        AsyncOpenAI(api_key=openai_key) as client,
        AsyncTypeSafeClient(api_key=jev_key) as jev_client,
    ):
        result = await run_in_workflow(
            evaluate_next_response,
            client=client,
            config=config,
            transcript=case["transcript"],
            agent=agent,
            responses_api=ResponsesAPI(application_config["ai_completion_retry_protocol"], client),
            jev_evaluator=CriterionDecisionEvaluator(
                JevAPI(jev_client),
                model=config.get("jev_model", "jev-latest"),
            ),
            rubber_duck_tests=SUITE.rubber_duck_tests,
        )

    prompt_case_results.append((case, result))
    print_case_evaluation(case, result)

    if not result["summary"]["passed"]:
        pytest.fail(
            evaluation_failure_message(result),
            pytrace=False,
        )
