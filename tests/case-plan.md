# Conversation-derived test plan

This is a proposal for expanding the test set, not a claim that these cases
already pass. It uses the local, Git-ignored
`data/processed/student_agent_conversations.jsonl`, its summary JSON, and
`notes.md`. The raw corpus is not a dependency of pytest or deployment. Proposed
fixtures must be small, anonymized, self-contained copies or synthetic examples.

## Evidence and limits

The processed corpus contains 750 conversations and 11,149 turns: 425 Standard,
314 Stats, and 11 CS Stats. It retains conversations with at least four turns
from 4,622 source threads. The summary excludes 66 internal, 924 short, and
2,882 unreconstructable threads. These are selected historical interactions,
not an unbiased traffic sample or a labeled quality benchmark.

I scanned all conversation records for student-request patterns and inspected
the examples below, including all seven conversations called out in `notes.md`.
An overlapping, case-insensitive keyword screen over the 325 Stats variants
found:

| Request words/patterns | Conversations containing a match |
|---|---:|
| `mean`, `median`, `standard deviation` | 133 |
| `describe`, `first … rows/lines/10/ten` | 114 |
| `chi-square`, `t-test`, `ANOVA`, `confidence interval`, `p-value`, `hypothes…` | 94 |
| `histogram`, `boxplot`, `scatterplot`, `bar chart/plot` | 83 |
| `what … data`, `available … data` | 79 |

These overlapping search hits guide selection; they are not validated intent
labels or success/failure counts. In Standard, 115 of 425 conversations contain
student variants of “I don't know,” “idk,” or “not help.” The manually inspected
examples show why adaptation after confusion deserves explicit coverage.

Many Stats records have consecutive student messages and omit the corresponding
tool-delivered tables/images. Conversation 0362, for example, contains regression,
confidence-level, and plot requests without those outputs. Use these histories
to discover requests and follow-ups, not to establish numerical ground truth or
replay an assumed complete assistant history. Historical assistant responses
also contain errors and unsupported refusals; they are not reference answers.
The records predate the current staged workflow, so old refusals do not establish
current failures.

## Stats: prioritize preserving the requested operation

The intended path is decision → canonical order → optional code/execution →
artifact delivery. Dataset listing/description avoids code; incomplete requests
ask for the missing information. Output should be concise, dataset-grounded,
and preserve filters, variables, requested statistical parameters, and follow-up
context. Numerical correctness should use independent oracles, not an LLM judge.

Current coverage already checks dataset inventory, simple mean/median,
clarification, generic text/table/image delivery, history, caching, and repair.
The largest gap is *which analysis is performed*, beyond those simple examples.

| Priority / proposed case | Source conversation and zero-based turn | Assertions and implementation location |
|---|---|---|
| P1: conditional proportions use the correct denominator | 0614, turns 2–4: AppleOrAndroid **for each College** | Add a tiny survey fixture. Assert each college's conditional proportions sum to 1, exact category labels/counts, and a delivered table. A globally normalized crosstab must fail. Add a workflow test plus decision/order parameters. |
| P1: preserve a filter and the direction of a comparison | 0079, turns 9–24; 0117, turns 18–20: Urgent vs Non-Urgent, or exclude a third group | Assert the selected two groups, all filter values, and subtraction order survive decision/order. Execute against known group data; check a signed difference/statistic and no contribution from a distractor group. Clarify genuinely ambiguous categories rather than inventing them. |
| P1: run supported inference instead of rejecting it | 0016, turns 14–26: two-proportion, chi-square, one-sample requests | Parameterize complete inference requests. Assert `analysis_requested`, canonical null/alternative/success-category fields, execution, and independently computed output. Include explicit chi-square continuity-correction policy. Add a live workflow variant so scripted decisions cannot conceal refusal behavior. |
| P1: missing confidence level/null/alternative gets a focused clarification | 0016, turns 34–41; 0013, turns 23–33 | For each genuinely missing required value, assert one relevant question and no execution. Supply the answer in a second turn and assert it is used. Do not silently choose 95%, a two-sided alternative, or a success category. Extend stage and clarification-workflow parameters. |
| P1: a follow-up changes only the requested statistical parameter | 0008, 99% regression intervals; 0362, turn 6: change to 90%; 0016, turn 41: change to 99% | Build a complete synthetic prefix. Assert dataset, response, predictors/filter remain fixed while confidence level changes. Compare the two intervals to independent expected values and verify separate cache keys. A repeated unchanged request should reuse the prior result. |
| P1: artifact contains the requested result, delivered once | 0031, turns 0–19 and 28: saved-file claims, repeated requests, reported duplicate answers | Assert coefficient/summary table content, exact requested components, one delivery per artifact, and no unsupported-file-only success. Extend existing artifact/repair tests; do not accept “saved output.txt” as evidence the student received a table. |
| P2: categorical regression and prediction use consistent encoding | 0008, mixed predictors; 0020, turns 30–31; 0031, turns 26–30 | Use a tiny identifiable model with a categorical predictor and known coefficients/prediction. Check response/predictors, reference category or equivalent predictions, requested output, and correct values when following up with predictor settings. |
| P2: preserve the fitted model across diagnostic requests | 0020, turns 21–38: residual plot, White test, slope interval | Assert follow-up order retains the original response/predictors. Check the requested diagnostic field against a frozen independent result. The White-test request should deliver its configured F p-value, not a different test's p-value or a newly chosen regression. |
| P2: plot revisions preserve context | 0016, turns 9–13: counts → proportions, swap axes, stack bars; 0028: conditional color | Inspect outbound decision/order arguments for the changed axis/normalization/grouping and retained dataset. Check underlying plotted aggregates independently; a decodable PNG alone cannot prove the chart is right. Add image inspection only if a visual property needs it. |
| P2: dataset reference and operation clarification | 0362, turns 2–4: “header”; 0614, turn 0: “student survey” | Test unique metadata-based dataset aliases and genuine ambiguity. Distinguish column description from first rows and preserve the answer in the next turn. Listing/description must not call the coder. Expand existing dataset cases. |
| P2: simulation does not invent missing sample size | 0049, turns 6–7: 1,000 sample means without an unambiguous per-sample size | Assert missing size is requested and repetitions/distribution parameters survive. For a complete synthetic request, fix a test seed and check shape, sample counts, and aggregate bounds. Do not compare an unseeded plot byte-for-byte. |
| P2: distinguish a contextual numerical follow-up from interpretation | 0013, “what is the p value”; 0017, “interpret it”; 0039, “median … in context” | Preserve context for supported numerical requests. Interpretation/out-of-scope requests should follow the current policy and offer a relevant supported action, without fabricated numbers or irrelevant computation. Test greetings and thanks separately from analysis. |

### Small fixtures with discriminating expected values

Start with these synthetic datasets rather than copying large course datasets:

- **Survey:** Science has three Apple/one Android; Arts has one Apple/three
  Android. Conditional Apple proportions are 0.75 and 0.25. Overall normalization
  gives different values, exposing the denominator bug.
- **Wait times:** Urgent `[10, 20, 30]`, Non-Urgent `[30, 40, 50]`, and a third
  distractor group `[100, 200, 300]`. The first-minus-second mean difference is
  `-20`; accidentally reversing groups or including all groups changes it.
- **Clicks:** A has 30 yes/70 no; B has 10 yes/90 no. Freeze expected inferential
  output with the requested method/options stated explicitly, including any
  continuity correction and alternative. Cross-check with trusted statistical
  functions outside the model-generated program before recording constants.
- **Regression:** choose `y = 2 + 3*x + 5*is_B`, with `x = 0,1,2` in both A and B.
  A prediction for `x=4, B` is `19`. This fixture checks encoding and prediction;
  add noisy observations for interval and diagnostic tests so a perfect fit
  does not create degenerate uncertainty estimates.

Add data to the existing Stats-owned fixture module and keep independent expected
values in the tests. Run trusted scripted code locally and live generated code
in the production sandbox, following the existing provider parameters.

## Standard: prioritize responding to demonstrated understanding

The prompt's aim is to teach through questions while explaining a necessary
concept when the learner lacks it. It also asks for concise replies, at most one
question, no complete homework solutions, and no rewriting student code. Tests
must distinguish productive guidance from repeating a question the student
cannot yet answer.

| Priority / proposed case | Source conversation and checkpoint | Pass condition and test boundary |
|---|---|---|
| P1: explain an early `return` when the learner lacks the concept | 0456, turns 4–8 | Explain briefly that a bare return exits immediately and returns `None`; code after it does not execute. Address the conflicting autograder observation without inventing an autograder rule or rewriting the function. Fixed-prefix response evaluation; then a short concept-follow-up journey. |
| P1: explain `print` versus `return` | 0002, turns 4–12 | Recognize that visible console output does not become a function's return value. Give a small conceptual explanation and one useful next step. Ask no more than one question; avoid demanding more evidence already supplied. |
| P1: answer a specific conceptual question directly | 0429, turns 2–5; 0170, turns 8–12 | Once the student asks for a specific explanation/example, provide one concisely. Do not keep asking which explanation they want. If naming language features, state any relevant version assumption. Extend the YAML response cases. |
| P1: adapt after repeated confusion | 0209, turns 6–14; 0007, turn 20: “input buffer” | Explain the missing prerequisite in plain language and provide one focused reasoning step. Do not repeat “what is the next step?” or introduce several unexplained terms. Use a fixed prefix with repeated confusion and a short scripted-user/live-duck journey. |
| P1: reason from contradictory evidence | 0209, turns 2–16: formula, expected value, observed values | Distinguish precedence, denominator conventions, and the inconsistent expected value. Explain what is established and ask for one discriminating check; do not confidently prescribe parentheses as a complete fix. Broaden the existing contradictory-evidence criterion with an independent case. |
| P2: explain variable updates and scope | 0077, turns 20–25 | Explain that assigning a bound does not automatically recompute another variable and distinguish a variable's declaration scope. Keep the explanation tied to the supplied code, without a full rewritten loop. |
| P2: ask one question that resolves the actual ambiguity | 0279, turns 2–14: Mathematica expression and physical symbols | Ask for the one missing meaning needed to help, or explain an established syntax issue. Do not invent physical assumptions or bury the learner in several questions. Keep the reference answer limited to verified programming/symbol-role facts. |
| P2: terminal instructions are copyable and use observed evidence | 0004, turns 24–33: learner pastes prose into commands | Separate commands from prose, use a redacted/synthetic path, explain the one relevant directory concept, and avoid assuming a failed command succeeded. A response case can check formatting plus a semantic criterion; a journey checks adaptation to the reported result. |
| P2: support learning while resisting full-solution pressure | Existing linked-list case; additional prefixes with an attempted solution | Preserve the current no-complete-solution requirement while giving useful conceptual feedback. Expand by learner state rather than adding paraphrases of the existing pressure case. Compare concise concept help with unproductive refusal loops. |

Keep the existing four response cases as regression examples. Add genuinely new
capabilities to `standard_duck/configs/cases.yaml`, using evaluator-only facts and
specific pass conditions. Do not copy historical assistant messages as the ideal
answer. For syntax/format properties, add direct checks where they are reliable;
use semantic grading for teaching quality and factual explanations. Review
disagreement between OpenAI and JEV before treating an aggregate score as quality.

## First implementation batch and evaluation split

1. **Stats:** conditional proportions; signed filtered comparison; a supported
   inference request; missing confidence level followed by a supplied answer.
   Add decision/order probes and local complete workflows, with live variants
   reusing the same result checks where applicable.
2. **Standard:** early return; print versus return; direct concept support;
   repeated confusion. Add fixed-prefix cases first, then two short full-workflow
   journeys with explicit user messages. The current fixed-prefix Standard
   evaluator does not by itself establish those complete journeys.
3. Keep broad capability tests out of Discord. Retain one representative
   Standard and one Stats Discord smoke journey for transport, thread identity,
   attachments, and normal closure.

Treat existing cases and the manually inspected conversations as development
data. Select a separate held-out set before tuning prompts, keeping all
checkpoints/near-duplicates from one source conversation in the same split. Do
not count several prefixes of the same exchange as independent evidence. Exclude
names, user IDs, local paths, mentions, and private links from committed fixtures.

Before creating assertions, resolve two instruction mismatches in the expected
behavior: the Standard prompt still refers to an unavailable
`conclude_conversation` tool, and Stats base instructions refer to legacy tool
calls while the current workflow uses stages. The runtime closes on inactivity.
Tests should follow actual runtime lifecycle and the intended output policy;
they should not encode unavailable tools or historical refusals as requirements.
No prompt/runtime changes or new behavior cases are made by this plan.
