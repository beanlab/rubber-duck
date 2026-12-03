# Stats Duck application flow and its tests

Read this in the same order as the [application flow](../../../docs/application-flow.md):
startup, routing, conversation lifecycle, then the Stats turn loop. Each diagram
follows production execution. **The Test line inside a node names the test that
verifies that step.** Test annotations are not extra application calls.

The shared local drivers and Stats tests shown here are implemented. Workflow
cases use scripted responses by default and offer live-provider variants. The
isolated decision/order/coder/clarification prompt probes always use live models.
All live cases are marked `prompt_eval` and require `--run-live`. Live generated Python runs only in the production Docker sandbox.
Scripted cases execute trusted test code in a local subprocess. Neither local
path establishes Discord gateway behavior.

To keep function names readable in the diagrams, these prefixes identify files:

| Prefix in a Test line | Actual file |
|---|---|
| `shared` | [tests/ducks/test_conversation_lifecycle.py](../test_conversation_lifecycle.py) |
| `stats` | [tests/ducks/stats_duck/test_stats_duck_workflow.py](test_stats_duck_workflow.py) |
| `prompts` | [tests/ducks/stats_duck/test_stats_duck_stages.py](test_stats_duck_stages.py) |
| `startup` | [tests/test_main.py](../../test_main.py) |
| `gateway` | [tests/bot/test_discord_bot.py](../../bot/test_discord_bot.py) |
| `review` | [tests/ducks/conversation_review/test_conversation_review_workflow.py](../conversation_review/test_conversation_review_workflow.py) |
| `live` | [tests/e2e/test_duck_conversations.py](../../e2e/test_duck_conversations.py) |

## 1. Application startup, routing, and conversation lifecycle

This is the Stats path through the general application's flow. The two live
Stats tests are implemented: `live.test_duck_conversation[stats-duck]` and
`live.test_duck_conversation[cs-stats-duck]`. Their startup/delivery checks are smoke
coverage, not exhaustive tests of configuration, filtering, or Discord behavior.

Local workflow tests enter at `RubberDuckApp.route_message`, after constructing
real application components. They do not run `src.main.main` or Discord's gateway.
Their outgoing messages go through `MemoryMessages` instead of Discord. Production startup builders and feedback opt-in are checked separately in `tests/test_main.py`. Stats live conversations now request a PNG and verify its delivered bytes; offline gateway and E2E collector tests cover attachment handling.

```mermaid
flowchart TD
    Boot["Start src.main.main()<br/>Build services, Stats duck, and Quest manager<br/>Test: live.test_duck_conversation[stats-duck]"]
    Gateway["DiscordBot.start() / on_message()<br/>Filter and convert incoming messages<br/>Tests: gateway.test_message_filter_and_conversion"]
    Local["Local user driver<br/>application.run_conversation()<br/>Used by shared and Stats workflow tests"]
    Route{"RubberDuckApp.route_message()<br/>Message location?"}
    Command["Admin command workflow<br/>Tests: tests/test_rubber_duck_app.py<br/>tests/commands/test_command.py"]
    Orch["DuckOrchestrator.__call__()<br/>Quest starts duck-orchestrator workflow<br/>Test: shared.test_conversation_lifecycle"]
    Thread["Find or create saved thread<br/>_setup_thread() / SetupConversationThread.__call__()<br/>Test: shared.test_conversation_lifecycle"]
    Restart["Stop and await prior conversation<br/>DuckOrchestrator.stop_conversation()<br/>Test: shared.test_conversation_restart"]
    Alias["Register thread alias; build DuckContext<br/>DuckOrchestrator.__call__()<br/>Test: shared.test_conversation_lifecycle"]
    Greeting["Send start marker and assign conversation ID<br/>_run_duck() calls StatsDuckWorkflow.__call__()<br/>Send Stats introduction; start empty history<br/>Test: shared.test_conversation_lifecycle"]
    Wait["Wait for thread message<br/>wait_for_message() / Quest messages queue<br/>Tests: stats.test_follow_up_workflow<br/>shared.test_conversation_lifecycle"]
    Owner{"Saved thread and correct owner?<br/>Accepted path: stats.test_follow_up_workflow<br/>Rejected path: shared.test_rejected_thread_message"}
    Active{"Thread alias active?<br/>Accepted path: stats.test_follow_up_workflow<br/>Rejected path: shared.test_rejected_thread_message"}
    Ignore["Ignore message"]
    Queue["Send message to workflow queue<br/>Quest.send_event()<br/>Test: stats.test_follow_up_workflow"]
    Duck["Stats processes one user turn<br/>Expanded in diagrams 2 and 3<br/>Tests: stats.test_analysis_workflow and other journeys"]
    End["Return history; close thread alias<br/>Send conversation-ended marker<br/>Test: shared.test_conversation_lifecycle"]
    Feedback["FeedbackManager.remember_conversation()<br/>Queue record only for configured review targets<br/>Test: shared.test_conversation_lifecycle"]
    Error["DuckOrchestrator._run_duck() catches duck error<br/>Send error-code message, then normal closure<br/>Test: shared.test_workflow_error"]

    Boot --> Gateway --> Route
    Local --> Route
    Route -->|admin channel| Command
    Route -->|configured entry channel| Orch
    Orch --> Thread --> Restart --> Alias --> Greeting --> Wait
    Route -->|another channel| Owner
    Owner -->|no| Ignore
    Owner -->|yes| Active
    Active -->|no| Ignore
    Active -->|yes| Queue
    Queue -->|message becomes available| Wait
    Wait -->|message| Duck
    Duck -->|turn delivered and history updated| Wait
    Wait -->|inactivity timeout| End --> Feedback
    Duck -->|unhandled duck error| Error --> End
```

These are assertions over that application path, not replacement implementations:

| Application step | Test function | Evidence to check |
|---|---|---|
| Build Stats and open a conversation | `shared.test_conversation_lifecycle` | Correct production duck selected; one SQL thread mapping with the correct owner; join link, start marker, and introduction delivered to their destinations. The opener does not trigger a decision call. |
| Set conversation identity | `shared.test_conversation_lifecycle`, `shared.test_conversation_records` | Duck context and metrics use the start-marker message ID, not the entry-channel opener or reusable thread ID. |
| Route subsequent user messages | `stats.test_follow_up_workflow` | Messages reach the active thread queue and produce replies in order. `shared.test_rejected_thread_message` covers wrong-owner, unknown-thread, and inactive-thread cases. |
| Concurrent owners and ducks | `shared.test_two_ducks_and_two_owners_share_the_application` | Standard and Stats serve separate owners/channels in one application; histories, delivery destinations, and SQL identities stay separate. |
| Restart a running turn | `shared.test_conversation_restart`, `shared.test_concurrent_openers_leave_one_active_conversation` | In-flight provider work is cancelled; the old conversation closes before its replacement; concurrent openers leave one consumer. |
| Reopen an existing conversation | `shared.test_conversation_restart` | Stored thread reused; prior conversation finishes before the new greeting; new start-marker ID and fresh model history. The configured Stats instance's cache may persist. |
| Finish after inactivity | `shared.test_conversation_lifecycle` | Real application timeout returns, workflow and alias close, ended marker delivered, correct identifiers passed to feedback manager and queued for configured targets. The separate review suite follows completion through rating/skip, comments, SQL, and timeout requeue. |
| Persist the exchange | `shared.test_conversation_records` | Actual user/agent/artifact records and available per-stage usage appear in SQL under the correct user and conversation. Shared usage cases cover present/absent usage; Stats cases also inspect clarification, repair, and artifact records. |

Production sources: [main.py](../../../src/main.py),
[DiscordBot](../../../src/bot/discord_bot.py),
[RubberDuckApp](../../../src/rubber_duck_app.py),
[DuckOrchestrator](../../../src/duck_orchestrator.py),
[thread setup](../../../src/conversation/threads.py),
[message wait](../../../src/utils/message_utils.py).

## 2. Stats user turn: decision, clarification, order, and cache

This expands the **Stats processes one user turn** box. Functions below belong to
[stats_duck_workflow.py](../../../src/workflows/stats_duck/stats_duck_workflow.py).
The decision sees accumulated conversation history. The order agent receives the
analysis description; the coder receives the canonical order.

```mermaid
flowchart TD
    Receive["StatsDuckWorkflow.__call__()<br/>Record user text; append to history; enter typing context<br/>Tests: shared.test_conversation_records<br/>stats.test_follow_up_workflow"]
    Decision["_decide(context, history)<br/>Test: stats.test_analysis_workflow<br/>Stage test: prompts.test_decision"]
    Ready{"Analysis requested?"}
    Clarify["_help_user_towards_a_decision()<br/>Ask about missing information; send clarification<br/>Test: stats.test_clarification_workflow<br/>Stage test: prompts.test_clarification_prompt"]
    ClarifyHistory["Append clarification outputs to history<br/>Return to waiting for the user's answer<br/>Test: stats.test_clarification_workflow"]
    Order["_order_from_menu(context, description)<br/>Validate canonical order<br/>Test: stats.test_analysis_workflow<br/>Stage test: prompts.test_order"]
    Key["as_stable_key(order)<br/>_fulfill_order_with_cache_logging()<br/>Record lookup hit or miss in SQL<br/>Test: stats.test_cache_reuse"]
    Cache{"_fulfill_order(): cached?<br/>Test: stats.test_cache_reuse"}
    Kind{"_execute_order(): order kind?"}
    Dataset["_handle_dataset_order()<br/>Read actual inventory or dataset description<br/>Test: stats.test_dataset_workflow"]
    Execution["_handle_code_execution_order()<br/>Generate, execute, convert, and possibly repair<br/>Expanded in diagram 3<br/>Test: stats.test_analysis_workflow"]
    Save["_fulfill_order(): cache returned artifacts<br/>Test: stats.test_cache_reuse"]
    Send["_send_results()<br/>send_text / send_table / send_image<br/>Test: stats.test_artifact_workflow"]
    History["format_results_as_history()<br/>Append delivered text, rows, or image description<br/>Test: stats.test_follow_up_workflow"]
    Wait["Leave typing context; wait for next message<br/>Next message returns to Receive<br/>Test: stats.test_follow_up_workflow"]

    Receive --> Decision --> Ready
    Ready -->|no| Clarify --> ClarifyHistory --> Wait
    Ready -->|yes| Order --> Key --> Cache
    Cache -->|hit: return artifacts| Send
    Cache -->|miss| Kind
    Kind -->|list or describe| Dataset --> Save
    Kind -->|analysis or plot| Execution --> Save
    Save --> Send --> History --> Wait
    Wait -->|next user message| Receive
```

| App behavior | Test function | What makes the check meaningful |
|---|---|---|
| Complete an ordinary analysis | `stats.test_analysis_workflow` | Script only provider responses, including known code. Keep real routing, Quest, SQL, and Python execution. With calories `[100,120,200]`, assert the delivered mean is `140`; inspect actual stage inputs and executed code. |
| Ask for information, then use the answer | `stats.test_clarification_workflow` | An incomplete histogram request produces a focused question and no execution. The next user answer reaches `_decide` with clarification history, then the requested analysis completes. `stats.test_empty_clarification` additionally covers empty-then-valid clarification text. |
| List and describe datasets | `stats.test_dataset_workflow`, `stats.test_unavailable_dataset` | Inventory/description comes from the fixture sandbox metadata; coder and `run_code` are not called. Parameter cases cover listing, description, empty inventory, and unavailable dataset. |
| Reuse equivalent results | `stats.test_cache_reuse` | Equivalent orders, including reordered dictionary keys, execute once and deliver twice. A changed order executes again. SQL lookup events show the correct keys, IDs, and miss/hit/miss sequence, then a hit after restarting the conversation with the same duck instance. Decision/order calls still occur on cache hits. |
| Preserve result context across turns | `stats.test_follow_up_workflow` | Mean then median yields `140` then `120`. The next decision's actual provider request includes earlier user messages and delivered result context. `stats.test_artifact_history` additionally covers table rows and image descriptions. |

## 3. Analysis or plot: code, execution, repair, and delivery

This expands **_handle_code_execution_order()** from diagram 2. Its returned
artifacts pass back through caching and `_send_results`; both successful results
and final failure text use the same delivery path.

```mermaid
flowchart TD
    Code["_generate_code(context, order)<br/>Test: stats.test_analysis_workflow<br/>Implemented syntax test: prompts.test_generated_code<br/>Execution test: prompts.test_coder"]
    Python["PythonExecContainer.run_code(code)<br/>Execute against known fixture data<br/>Test: stats.test_analysis_workflow"]
    Exit{"Execution successful?"}
    Convert["_artifacts_from_execution(result)<br/>Text, CSV rows, and image bytes<br/>Test: stats.test_artifact_workflow"]
    Supported{"Supported artifacts produced?"}
    Repair["_generate_code(previous_code, error)<br/>One repair attempt using original order<br/>Test: stats.test_code_repair"]
    Retry["run_code(repaired_code)<br/>Convert artifacts if execution succeeds<br/>Test: stats.test_code_repair"]
    Fixed{"Execution and artifacts valid?"}
    Failure["Return failure-text artifact<br/>Test: stats.test_code_repair"]
    Return["Return artifacts to _fulfill_order()<br/>Cache and deliver through diagram 2"]
    Send["_send_results() calls messaging methods<br/>Test: stats.test_artifact_workflow"]

    Code --> Python --> Exit
    Exit -->|yes| Convert --> Supported
    Exit -->|no| Repair
    Supported -->|yes| Return
    Supported -->|no| Repair
    Repair --> Retry --> Fixed
    Fixed -->|yes| Return
    Fixed -->|no| Failure --> Return
    Return --> Send
```

| App behavior | Test function | Evidence to check |
|---|---|---|
| Execute the requested calculation | `stats.test_analysis_workflow`, `prompts.test_coder` | Actual code runs on known data and delivers an independently computed result. `assertions.read_scalar` rejects absent/ambiguous numerical output before comparison. A canned sandbox value cannot establish numerical correctness. |
| Convert and deliver artifacts | `stats.test_artifact_workflow` | Exact text, CSV headers/rows, usable image bytes, filenames, destination, and ordering. Include multiple outputs. Stdout lines naming delivered files are removed; unsupported files alone lead to repair. Image presence alone does not prove a statistically correct plot. |
| Repair failed execution or absent output | `stats.test_code_repair` | Controlled execution failure or no supported artifact triggers one repair containing previous code/error. Successful repair delivers artifacts; a second failure delivers failure text. No third execution occurs. |
| Record each agent invocation | `shared.test_conversation_records` | `_record_response` and `_record_response_usage` persist decision/order/coder/clarification calls, including repair calls. Missing usage is handled without inventing token counts. |

`MemoryMessages` implements the production messaging interface in local tests:
`send_text`, `send_table`, and `send_image` capture deliveries. Real Discord
formatting, splitting, permissions, and transmission require the live path from
diagram 1.

## 4. Prompt capability uses the same production flow

All four stages call `ResponsesAPI.run_agent_turn` → `_get_completion` →
provider `responses.create`. [provider.RecordedResponses](../../drivers/provider.py)
forwards and records that provider call, including actual instructions, history,
structured-output settings, raw responses, usage, and errors. Scripted cases
supply real SDK `Response` objects at that boundary; they retain the production
model loop, schema validation, and stage methods.

| Flow location | Stage test | Complete workflow test, scripted and live variants |
|---|---|---|
| Decision | `prompts.test_decision`: complete, missing-information, and supplied-history inputs | `stats.test_analysis_workflow`, `stats.test_clarification_workflow` |
| Canonical order | `prompts.test_order`: exact structured orders | `stats.test_analysis_workflow`, `stats.test_dataset_workflow` |
| Coder | `prompts.test_generated_code`: syntax/content without execution; `prompts.test_coder`: known-data execution | `stats.test_analysis_workflow`, `stats.test_artifact_workflow` |
| Clarification | `prompts.test_clarification_prompt`: fixed history and guidance | `stats.test_clarification_workflow` |

`prompts.test_invalid_stage_output` checks malformed decisions/orders and empty
code. `prompts.test_scalar_rejects_missing_or_ambiguous_results` checks the
numerical assertion itself. A wrong or absent output must not become a pass.

The paired manual handoff tests and old fake-sandbox delivery runner have been
removed. Stage tests isolate a prompt; workflow tests let production connect
stages. Scripted and live variants share the same scenario and outcome checks,
so changing providers does not select weaker assertions.

Prompt candidates enter through the `application_config` fixture. Base prompt
files remain under `settings.agent.prompt_files`. Individual stage overrides use:

```yaml
settings:
  stage_prompt_files:
    decision: /path/to/candidate-decision.md
    order: /path/to/candidate-order.md
    coder: /path/to/candidate-coder.md
    clarification: /path/to/candidate-clarification.md
```

These overrides belong to test setup, not the production builder. The
`build_stats_duck` test helper validates keys and nonempty file paths, stages all
four stage files in a temporary directory, and redirects the prompt directory
only while calling the unchanged production builder. It restores the directory
immediately afterward; captured provider instructions verify the candidate.
Omitted stages use production defaults. No files under `src/` are changed.
`tests/ducks/stats_duck/test_fixtures.py::test_prompt_overrides` changes one stage
and the base prompt, runs that production stage, and checks actual outbound
instructions and model settings. `test_invalid_prompt_stage` checks rejection
of misspelled stage names. Direct assertions compare expected and observed
fields when a comparison is requested. Experiment scheduling, persistence, and
cross-candidate reporting remain separate unfinished work in `evaluation/`.

## 5. Test functions and supporting code connections

Shared execution functions belong to
[tests/drivers/application.py](../../drivers/application.py).
These helpers drive the app in diagrams 1–3; they do not choose its internal
transitions.

| Test-side connection | Where it joins the app flow |
|---|---|
| `tests/drivers/fixtures.py::provider_client` | Supplies `ScriptedClient` by default or a live SDK client for explicitly enabled live parameters. No fallback from exhausted scripts to the network. |
| `tests/drivers/fixtures.py::test_app` → `open_environment(config, directory, client=...)` | Constructs disposable SQLite, real Quest, router/orchestrator, SQL metrics, feedback queue, and captured messages; owns cleanup and restores signal handlers. Configuration is copied and its SQL path points at the disposable database. |
| `tests/ducks/stats_duck/fixtures.py::stats_duck` → `build_stats_duck(app)` → shared `build_duck(app, name)` → production `stats_duck_workflow.build` | Exported by the common duck conftest for shared lifecycle tests. Owns the two known CSV datasets and metadata, selects the execution dependency, then constructs the production duck. Cereal calories `[100,120,200]` give mean `140` and median `120`; restaurant data provide a distractor dataset. |
| `tests/ducks/stats_duck/conftest.py::sandbox`, `mean_order`, `mean_code` | Expose the selected execution dependency and ordinary reusable case inputs. Dataset setup is not duplicated in the shared builder. |
| Workflow test → `run_conversation(app, duck, turns)` → `start_conversation` / `send_turn` | Starts at diagram 1's local entry and sends every input through `RubberDuckApp.route_message`. Lifecycle tests use the smaller helpers to test restart and closure directly. |
| `send_turn` → `wait_for_turn(app, workflow_id, after_event=...)` | Requires new captured events, no active typing context, and the real Quest `messages` resource to be present. Intermediate text or an image alone cannot finish the turn. Errors and premature closure fail explicitly; a separate watchdog bounds waiting. |
| `run_conversation` → `ConversationResult` | Returns observed context/IDs, per-turn analysis deliveries, flattened `deliveries`, separate retry `notices`, all provider `calls`, and filtered `successful_calls`. Retry notices remain in the full message capture; failed attempts remain in `calls`. Tests use this result instead of recovering evidence from undocumented environment keys. SQL remains accessible through `app.session`. |
| Stage test → `run_in_workflow(operation, ..., sql_session=test_app.session)` | Runs the production stage inside a real Quest historian with explicit SQL history. Omitting `sql_session` uses in-memory history. The default timeout is 120 seconds; complete Discord conversations explicitly allow 600 seconds. |
| Production messaging → [messages.MemoryMessages](../../drivers/messages.py) | Captures IDs, destination, ordering, text, rows, image/attachment bytes, reactions, and typing scope. |
| Production execution → [python_execution.LocalPython / RecordedSandbox](../../drivers/python_execution.py) | Scripted test code runs in a fresh local subprocess directory with a timeout. Live execution uses `PythonExecContainer` and records its code/results. Live stage-only tests have metadata access but are prohibited from executing code locally. |
| `tests/e2e/application.py::run_discord_application`; `tests/e2e/learner.py::TesterBot.run_conversation` | Real process startup and Discord messages for the separate existing live conversation suite. |

`stats.test_analysis_retry` injects a recoverable provider failure at decision,
order, and coder. It checks the numerical result, retained notice, all four
attempts, three successful calls, and nonduplicated usage. Live workflow checks
allow the production repair attempt rather than rejecting a recovered result.

The setup and drivers have their own implemented contract tests:

- `tests/ducks/stats_duck/test_fixtures.py`: prompt overrides and restoration,
  invalid stage/path rejection, and cleanup after staging/builder/body failures.
- `tests/drivers/test_application.py`: production composition, candidate checks,
  environment isolation, cleanup and persisted feedback, and turn readiness.
- `tests/drivers/test_provider.py`: request, response, and failure recording.
- `tests/drivers/test_quest.py`: memory/SQL history, real Quest context, failure
  isolation, and cancellation at the configured timeout.
- `tests/drivers/test_python_execution.py`: rejection of live-generated code on
  the host.
- `tests/drivers/test_messages.py`: text/table/image/attachment capture,
  identifiers and reactions, copied mutable payloads, and typing-context
  exception propagation.

## Running and adding cases

```bash
# Scripted Stats and common application/driver checks; no paid model calls.
poetry run pytest -q tests/drivers tests/ducks/test_conversation_lifecycle.py tests/ducks/stats_duck -m 'not prompt_eval'

# Live stage and workflow variants; execution cases also require Docker/image.
poetry run pytest -q tests/ducks/stats_duck -m prompt_eval --run-live -rs
```

`PROVIDERS` in `tests/drivers/provider.py` supplies the scripted/live
parameters. Tests append their baseline SDK responses to `model_responses`; the
scripted client consumes them, and the live client ignores those baseline
responses. The fixture checks for unused scripted responses after each test.
Live numerical/artifact cases require a Docker daemon and the configured image;
missing Docker produces an explicit skip before model calls.

Add a `pytest.param` row for another input to an existing behavior, or a normal
pytest function for a distinct assertion. Reuse `fakes.decision` and
`fakes.analysis_responses` to construct deterministic provider responses. These
are small Python helpers, not a scenario dispatcher or another configuration
language.

## Remaining boundaries

- The Stats Discord case has passed with real model calls and container execution:
  dataset listing, first-ten-row display, chi-square analysis, inactivity closure,
  and conversation assessment. Usage is joined by the thread start-marker ID.
  This does not establish the other ducks' Discord behavior.
- All six live container-backed Stats cases have passed using the local Podman
  Docker-compatible socket. Environments without a container runtime still skip
  those cases; scripted local execution alone does not establish container behavior.
- Admin commands, reviewer rating/comment sessions, process recovery/replay,
  exhaustive Discord filtering, and plot statistical correctness beyond the
  declared artifact checks are outside the implemented Stats journeys.
- Standard-specific prompt/workflow checks and pytest-based experiment
  orchestration are implemented. See the [Standard guide](../standard_duck/README.md)
  and [evaluation guide](../../../evaluation/README.md). Broader capability cases
  remain proposed in the [conversation-derived plan](../../case-plan.md).

`shared.test_conversation_records` verifies the SDK's cached-token counts reach
SQL records for both production ducks. The test fixture registers container
cleanup before calling the production context manager, protecting test resources if startup staging fails;
the production context manager itself is unchanged.

## Persistence boundary

`tests/storage/test_sql_quest.py` reopens the production SQL manager and serializer with a suspended message queue. Thread mappings and cleanly closed review queues also have reopen tests. These do not establish complete application recovery after a crash or replay-safe Python/image delivery. Review-queue mutation durability remains a production limitation recorded by strict expected failures; no `src/` files were changed. See the [test guide](../../DOCS.md) for the current coverage and known limits.
