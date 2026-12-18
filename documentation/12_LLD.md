# 13. Low-level design

## 13.1 Process structure and start-up

| Entry point (`pyproject.toml`) | Function | Process |
|--------------------------------|----------|---------|
| `seleric-api` | `seleric_swarm.main:serve` | FastAPI app under uvicorn |
| `seleric-migrate` | `persistence.migrate:main` | Applies `migrations/*.sql` in order |
| `seleric-recover` | `recovery:main` | Run worker (`--executor`, `--interval`) |
| `seleric-conversation-schema` | `conversations.schema:main` | Emits the conversation schema |
| `seleric-voice` | `voice.worker:main` | LiveKit worker |
| `seleric-domain-health` | `services.domain_health.scheduler:cli` | Domain-health scheduler (business-state-cron) |
| `python -m seleric_swarm.services.bots.worker` | module | Bots worker (bots-cron) |
| `python -m seleric_swarm.services.live_monitor.runner` | module | Live ads monitor (`--loop`, `--once [--dry-run]`, backtest) |
| `python -m seleric_swarm.services.bots.hot_refresher` | module | Hot-path refresher (`--loop`, `--once`) |
| `python -m seleric_swarm.services.planning.run` | module | Shadow planner (`--brand`, `--dry-run`, `--scheduled`) |

`bootstrap.build_runtime(settings)` creates the `SwarmRuntime` dataclass: `settings`, `llm` (port), `mcp` (`MCPGateway`), `metrics` (`MetricRegistry`), `store` (`MissionStore`), `ontology`, and optional `conversations` (repositories), `activity_events` (event sink), `blobs`, `cancellation`, `run_queue`, `business_state`. `main.py` registers `RequestIdMiddleware`, `ApiSecurityMiddleware`, CORS, OpenTelemetry instrumentation, the routers (`conversations`, `dashboard_auth`, `phase7`, `emails`, `model_settings`, `business_state`, `monitoring`, `plan`, `live_config`, `notifications`, `bots` with its webhook, hot-hook and public-creatives routers; the Office router and the voice router conditionally) and mounts `office-ui/dist` at `/ui` when `index.html` exists.

## 13.2 Settings (`config/settings.py`)

`Settings` is a `pydantic-settings` class (environment or `.env`, case-insensitive, unknown keys ignored). Chapter 19 lists every field. Notable derived accessors: `resolved_models()` (ordered model ids from `AZURE_OPENAI_MODELS` as a JSON array or comma list; otherwise the legacy `AZURE_OPENAI_MODEL1/2`, then `AZURE_OPENAI_MODEL`), `configured_chat_model()`, `helper_chat_model()`, `resolved_event_notifier_backend()` (`auto` → Redis when a Redis URL exists), `is_dev_surface()`.

## 13.3 HTTP security middleware (`api/security.py`)

```text
dispatch(request):
  if path is exempt or method is OPTIONS: pass through
     exempt: /, /favicon.ico, /health, /readyz, /ready, /v1/voice/dev, /auth/callback, /ui/*,
             /hooks/bots/*, /hooks/hot/* (route checks its secret), /public/creatives/* (signed link),
             /v1/auth/login|refresh|logout; /docs, /openapi.json, /redoc only while no sign-in is configured
  candidate principal: principal_provider, then authenticator (Dashboard session from cookies when DASHBOARD_API_URL is set)
  if not authenticated and a Bearer token is a valid voice room grant for this path and method: principal = granted person
  api_key_ok = x-api-key or Bearer equals API_KEY (constant time)
  if an authenticator is configured: api_key_ok = false       # the shared key never stands in for a person
  authenticated = external principal authenticated
               or (no API_KEY and no authenticator)           # development behaviour
               or api_key_ok
  identity headers (x-workspace-id, x-user-id, x-principal-id, x-roles) only when authenticated,
     TRUST_IDENTITY_HEADERS is true and the proxy is trusted
  request.state.principal = Principal(workspace, user, authenticated, auth_method DASHBOARD|SHARED_API_KEY|SERVICE|ANONYMOUS, roles, scopes)
  if not authenticated: 401 with WWW-Authenticate: Bearer
  if RATE_LIMIT_ENABLED: sliding window per client key; 429 with Retry-After
```

The exempt set is `api.security._is_exempt`; chapter 17 marks every public route. `request_principal` (`api/mission_access.py`) and `_principal` / `_owned_thread` (`api/conversations.py`) enforce ownership: a thread, run, attachment or draft is visible only to its owner within the workspace; admin routes require `principal.is_admin` (403 otherwise).

## 13.4 The MCP gateway and tool wrapper

### Gateway (`protocols/mcp/gateway.py`)

`MCPGateway` reads `config/mcp_servers.yaml` (one server, `seleric`, `streamable_http`, URL from `SELERIC_MCP_URL`, bearer from `SELERIC_MCP_TOKEN`, capability prefix `seleric`) and exposes `call(tool, args)` and tool listing (`protocols/mcp/servers/seleric_remote.py`). `/readyz` lists the discovered capabilities.

### Tool wrapper (`agent/mcp_toolset.py`)

The loop is allowed only these 17 Core tools (`ALLOW`): `catalogue_search_metrics`, `catalogue_get_metrics`, `catalogue_get_metric`, `catalogue_list_dimensions`, `catalogue_resolve_dimension`, `catalogue_resolve_term`, `catalogue_resolve_concept`, `catalogue_resolve_values`, `catalogue_resolve_brand`, `catalogue_list_brands`, `catalogue_get_ontology`, `catalogue_related_metrics`, `modules_list`, `metrics_query`, `metrics_drilldown`, `insights_explain`, `build_dataset_query`. It does not get `semantic_sql` or any `actions_*` tool. Live ad **read** tools (`ADS_READ_TOOLS`: `meta_*`/`google_*` lists and insights, `bot_eda`) are added for bot runs and for chat lookups when ad actions are enabled; their envelopes become query results (`agent/live_rows.py`). Ad **writes** never reach the model (15.5). `tool_defs()` sorts and cleans the schemas so the prompt prefix stays byte-stable.

Per call:

1. `validate()` against the published JSON Schema (Draft 2020-12) and `filter_misuse()` for known misuse (for example `set`/`notSet` filters carry no values: `VALUELESS_OPS`).
2. De-duplication inside the turn: `TurnState.seen` maps a call signature to a future, so an identical call is served from the turn's cache (`duplicates` counter).
3. Execution through the gateway with `TOOL_TIMEOUT_S` (45 s default, `AGENT_TOOL_TIMEOUT_S`); `QUERY_ROW_LIMIT` (100,000) is applied to query tools (`with_full_limit`).
4. Post-processing: `flag_partial` marks windows that include the still-open day; `flag_row_limit`; `flag_composed` for multi-part results; `compact()` drops plumbing keys (`DROP_KEYS`: Cube query, SQL, catalogue sha, serve objects, ...), caps lists at `MAX_ROWS` (60) and the result at `MAX_RESULT_CHARS` (14,000) while keeping `rows` and `compare_rows` even when empty.
5. `write_evidence` stores up to `MAX_EVIDENCE_ROWS` (5,000) evidence points per result; going over is flagged on the payload, never silent. `build_dataset_query` results are paged (`DATASET_PAGE` 5,000) up to `MAX_DATASET_EVIDENCE`.
6. Failures are returned to the model as tool results, never raised.

`TurnState` collects `payloads`, `evidence`, `evidence_ids`, `by_query` (query id → evidence ids), `steps`, `parts` (structured answer parts), `tables` (offered tables), `prior_queries`, `errors`, `seen`, counters `tool_calls`, `duplicates`, `tool_ms`, and `today`.

## 13.5 Local tools (`agent/local_tools.py`, `agent/email_tools.py`)

| Tool | Behaviour |
|------|-----------|
| `diagnose_metric_change` | `toolsets/diagnosis.py` → engine `causal/diagnosis.py` (chapter 14) |
| `break_down_metric` | `toolsets/composition.py` |
| `forecast_metrics` | `toolsets/forecasting.py` → `forecasting/pipeline.py` |
| `explore_data` | `toolsets/exploration.py` → `exploration/engine.py` |
| `run_python(code, query_ids...)` | `toolsets/sandbox.py`: runs the script in a child process (`python -I sandbox_child.py`) with an empty environment, in the **thread's** workspace `.data/sandbox/thread-<thread_id>/` (a run without a thread gets its own; volume `sandbox`; pruned 30 days after last use). Limits: 2 GiB address space, CPU seconds = timeout + 3, 64 MiB file size, open-file limit; imports limited to `math, statistics, json, datetime, _strptime, itertools, functools, collections, decimal, fractions, re, time` and `numpy`, `pandas`, `scipy`, `statsmodels` when installed; an audit hook refuses process creation, network, native libraries and file access outside the workspace; hard kill at `SELERIC_SANDBOX_TIMEOUT_S` (default 30 s). Up to `max_python_calls` (50) per turn. Each call appends to `_worklog.jsonl`, which the next turn reads back ("Your python workspace"). A script that types in a fetched value (≥ 3 significant digits) is refused, so figures stay traceable. Any call makes the turn deep |
| `show_chart(query_id, ...)` | `toolsets/analytics.py` chart helpers; plots evidence already stored |
| `show_table(query_id, caption)` | Same table builder as `present.py` |
| `audit_entities(query_ids)` | `toolsets/entity_audit.py`: return on spend, spend with no orders, best and worst with enough orders, in code; roles fall back to the catalogue label stem and unit |
| `business_snapshot()` | Latest domain-health snapshot when fresh |
| `get_open_findings()` | Open monitoring findings with their diagnosis |
| `recall_bot_insights(query)` | Recall from the bots' Hindsight banks |
| `search_brand_documents(query)` | Brand documents (SOPs, playbooks) in Hindsight for the deployment's brand only |
| `web_search(query)` | LangSearch (key in settings), else DuckDuckGo; 5 results; context only, never figures |
| `build_report_pdf(title, body_markdown, …)`, `build_report_xlsx(title, query_ids)` | `agent/report_tools.py` (13.14) |
| `draft_mom_email`, `draft_ad_hoc_email`, `send_email` | `agent/email_tools.py` + `mail/` |
| `escalate(reason)` | Raises the reasoning effort for the rest of the turn and makes it deep (`agent/model.py`: `AGENT_REASONING_EFFORT` → `AGENT_ESCALATED_EFFORT`; steps after a causal helper use `AGENT_WRITEUP_EFFORT` except on deep turns) |

Bot runs add their own tools (15.4): `propose_ad_change`, `ad_change_settings`, `submit_run_result`, `read_document`, `a06_meters`, the settings tools on chat runs, and the chat lookups. A `TurnPolicy` may restrict local tools to an allowlist (`LOCAL_TOOL_NAMES`).

Every local tool is wrapped by `_tracked` for step recording and optional figure registration (`quotable`), and `figures()` supplies the same figure pool that the final answer is checked against, so an email can quote only verified figures.

## 13.6 Prompt assembly (`agent/prompt.py`, `prompt_modules.py`, `prompt_slim.py`, `prompt_library/`)

`system_prompt(catalogue, now, server_guide)` concatenates, in this order:

1. `PREAMBLE`: identity (`behaviour/identity.md`), the generic working rules (`behaviour/*` and numbered `playbooks/*` except identity, answer rules and analysis report), and the helper-tool rules.
2. The Core server's own instructions, trimmed by `prompt_slim.slim_guide` and headed "Server guide (Core MCP instructions: data rules)". Where it differs from the answer rules on answer style or arithmetic, the answer rules win (figures computed with `run_python` are allowed).
3. `ANSWER_RULES` and `ANALYSIS_RULES`.
4. Domain notes (`domains/*.md`) only for the views present in the catalogue snapshot (`pm.domains_for`).
5. A catalogue snapshot: metric ids by view (`metric_index`).
6. The calendar: today and weekday with the time zone; yesterday; week to date; last week; same weekdays last week; last seven complete days and the seven before; month to date; last month.

Playbooks (files under `playbooks/`, prompt order by number): 10 today and intraday, 20 comparison, 30 cross-source table, 35 cross-domain, 36 row-level and pairwise, 40 topic analysis, 50 basis and date axis, 60 why-moved, 70 performance analysis, 80 email, 85 bot standing task, 86 bot plan figures, 87 bot pilot. Domains: attribution, commerce, customer, finance, operations, paid media, product, web analytics. Adding a rule means adding or editing a markdown module; no Python change. The instructions given to the PydanticAI agent also carry the thread's memories, prior queries, the thread summary and workspace notes (`_instructions`) and the budget notice when budgets are spent.

## 13.7 Grounding (`agent/grounding.py`)

Input: the answer text and the list of tool payloads of the turn (plus earlier turns' compact payloads and the figures quoted in the conversation).

1. `answer_numbers(text)`: character scan (no patterns) returning each stated number with `value`, `pct`, `tol`. `tol` is one unit of the last digit shown, scaled by suffixes (`k`, `m`, `l`/`lakh`, `cr`/`crore`), and never below 0.01. Dates, times, years and bare integers under 32 are skipped.
2. Pools: all numbers in all payloads (`payload_numbers`), split by sign; per-entity pools from labelled rows (`payload_rows`: row labels such as campaign or day names mapped to the numbers of that row); numbers outside any labelled row ("loose": totals, deltas, percentages); and, for tiny payloads (`SMALL_POOL`), per-payload pools.
3. Entity scoping: for each answer line, entities named on the line (or on a preceding header line with no numbers, until a blank line) bind that line's numbers to those entities' rows.
4. Classification per number: **measured** when found in the pool within `tol × 1.01` (also as a percentage ÷ 100); **derived** when one arithmetic step (sum, difference, ratio, % change, share) of two numbers that can meaningfully combine reproduces it — arithmetic is restricted to a row's own entity plus totals, because across hundreds of numbers almost any figure is a sum or ratio of some pair; **misbound** when the value exists in the data but belongs to another entity than the one its line is about; **sign mismatch** when only the opposite sign exists; **unmatched** otherwise. `placeholders()` finds a `?` standing in for a value.
5. `problems(g)` renders one sentence per finding; `correction_message(issues)` is the text of the corrective run; `unverified_note(issues)` is appended when issues remain; `lost_substance(before, after)` rejects a rewrite that kept under 60 % of the verified figures when the draft had at most a quarter of its figures flagged.

## 13.8 Visuals (`agent/present.py`)

Runs after the answer, no model call. Decision by result shape:

| Shape | Output |
|-------|--------|
| Snapshot: no entity dimension, at most two periods, two or more measures | KPI cards (with change when two periods); a single measure is a sentence |
| Trend: three or more periods | Chart; plus a table when two or more measures |
| Ranking: entity dimension | Chart for one measure; table for several measures or a long list |
| Multi-view result (several parts) | One table, parts joined on shared entity columns; a cell a part lacks stays empty (unknown, never zero); on a shared time axis every day from every view stays; on an entity ranking the leading view defines the rows and the others' extras are noted as omitted |

`analytics/chart_vocabulary.py` defines the chart types served by `GET /v1/office/chart-types`.

## 13.9 Model chain (`agent/model.py`, `agent/model_health.py`, `llm/`)

**Where the chain comes from.** `resolve_loop_model(settings)` reads the **Main** role chain from Settings → Models (`llm/models_store.role_chain`): an ordered list of (connection, model, thinking). The list is stored in `_config/models.json` on the shared `domain_health` volume, so a save reaches the next run without a restart. An empty list falls back to the server default (`LLM_MODELS`, else `AZURE_OPENAI_MODELS`). `LLM_PROVIDER=fake`, or no usable entry, gives a stub `TestModel`.

**Connections.** OpenAI, Anthropic, Google Gemini, OpenRouter, any OpenAI-compatible URL with an API key (checked by listing models), the server's Azure connection, and two subscription sign-ins: `llm/chatgpt_plan.py` (ChatGPT plan OAuth; inference through the Responses API) and `llm/claude_code.py` (Claude Code OAuth credential against the Messages API). Keys are Fernet-encrypted with `SELERIC_MODELS_KEY` and never returned.

**Per entry.** Each model is a `HealthGatedChatModel`. Reasoning models (any `gpt-N` with N ≥ 5, o1, o3, o4) get `reasoning_effort` and a completion cap of `AGENT_MAX_TOKENS` (2,000) + `AGENT_REASONING_BUDGET` (6,000), or `AGENT_DEEP_MAX_TOKENS` (8,000) on a deep turn. Other models get temperature 0 and the plain cap. A `thinking` value on the first entry sets its effort. Entries are chained with PydanticAI `FallbackModel`; `PatientModel` wraps the chain.

**Reliability (`llm/service.py`).** One place decides whether, which and when to call a model, for the loop, the bots and the helper gateway: classify the error (transient, overloaded, rate-limited, fatal), cool the model down (429 cooldown up to `AGENT_LLM_429_COOLDOWN_MAX_S` 600 s, honouring Retry-After), skip cooling models instantly (none is skipped when all are cooling), and bound waiting by `AGENT_LLM_WAIT_BUDGET_S`. `llm/circuit_breaker.py` opens after consecutive failures and half-opens for one probe. A stalled stream (`AGENT_LLM_STALL_CAP_S`) is redone unstreamed.

**Helper.** The Helper role chain serves `POST /v1/query/enhance` and small tasks through `llm/gateway.py`; `llm/metering.py` counts tokens per mission.

## 13.10 Persistence layer

- `persistence/migrate.py` applies SQL files in order; `postgres.py`, `file_store.py`, `memory.py` implement the mission store; `v3_artifacts.py` stores typed artifacts.
- `conversations/repositories.py` defines the repository interfaces; `conversations/postgres.py` implements them with SQLAlchemy and raw SQL. Writes that must be atomic use `repositories.transaction()` (used by message submission).
- **Run claiming** (`conversations/postgres.py`): `claim(run_id, worker_id, lease_seconds)` selects a runnable attempt `FOR UPDATE SKIP LOCKED` where the worker is null or the lease expired, sets `worker_id`, `lease_expires_at`, increments `version`; `heartbeat` extends the lease only while `lease_expires_at > now` and the version matches; `transition_failed_attempt(..., retry_delay_seconds)` moves to the next attempt or to failed; `list_recoverable` feeds `recover_expired`.
- **Outbox**: `submission_outbox` rows are written in the submission transaction (`add_outbox`); the queue marks them as delivered.
- **Events**: `conversations/events.py` appends `ActivityEvent` rows and notifies readers; `event_mapping_v1.py` maps mission events to conversation events.
- **Blobs**: `conversations/blobs.py` provides `MinioBlobStore`, local store, and `ClamAVMalwareScanner` / `UnavailableMalwareScanner`.
- **Retention**: `persistence/retention.py`, run daily from `recovery.py` (one deleter), deletes evidence rows older than `ARTIFACT_RETENTION_DAYS` (30) from `v3_artifacts` (type `evidence`) and `evidence_artifacts`. Answers, findings, charts and forecasts are kept. `0` disables it.
- **Privacy**: `conversations/privacy.py` holds visibility primitives. Payloads are delivered as stored (no value redaction); access is enforced by principal and workspace checks and a capability-limited public-field allowlist.

## 13.11 Recovery worker (`recovery.py`)

`DurablePollingRunQueue` is the durable queue (the QUEUED run / RETRYABLE attempt rows are the queue); `enqueue` also sends `NOTIFY` on `RUN_CHANNEL`, and `listen_for_runs` listens in a background thread and wakes the poll loop; `InProcessRunQueue` is the development equivalent. `RunRecoveryWorker.run_forever` polls, dispatches into free slots (`_dispatch`), and heartbeats each running attempt (`_heartbeat`, `RUN_HEARTBEAT_S`). Once a day the worker also runs evidence retention (13.10). `RunRecoveryService.fail_attempt` and `recover_expired` implement retry and lease recovery with delay `RUN_RETRY_DELAY_S × 2^(attempt−1)` plus jitter. The executor given on the command line (`api.conversations:build_submission_executor`) rehydrates query, scope, request id, execution mode and placeholder id from `Run.metadata.submission` and calls `agent.runner.run_v3_mission`.

## 13.12 Mail (`mail/`)

`draft.py` renders the two email formats (HTML, plain text, preview markdown) with `[[table:QUERY_ID]]` and `[[chart:QUERY_ID]]` markers filled from stored results; `excel.py` and `chart.py` produce attachments; `recipients.py` resolves explicit addresses or contact names from `config/email_contacts.yaml`; `session.py` wires the process-wide mail runtime (None until tenant, client, secret and mailbox are all configured); `graph.py` is the Microsoft Graph transport (it sends as the configured mailbox, the account Report Automation sends its reports from), using MIME `sendMail` with a base64 text body; `send.py` implements approve-then-send with the guarantees in 12.7.

## 13.13 Observability (`observability/`)

`tracing.py` configures OpenTelemetry and Langfuse (best-effort; `ruff` per-file ignores document that telemetry failures must never fail a mission); `traces.py` records mission traces served by `GET /v1/missions/{id}/trace` and the admin diagnostics route; `flow.py` shapes flow events; `llm/metering.py` counts tokens.

## 13.14 Reports (`agent/report_tools.py`)

`build_report_pdf(title, body_markdown, …)` renders markdown with `fpdf2` in the house style (D-273): a slate title band (brand · report · date), blue accents, a running header, "Page n of N", a one-row figures table as KPI tiles, slate table headers with zebra rows, and status words coloured as chips (Implemented/Scale green, Not implemented/Reduce red, Overtaken amber, Hold grey, Watch blue). Writers mark meaning with `==action==` (yellow), `!!critical!!` (red) and `++on track++` (green); a paragraph opening with `==` or `!!` becomes a boxed call-out. `build_report_xlsx(title, query_ids)` writes fetched results with `xlsxwriter`. Built files go on `TurnState.attachments`, so bot delivery or a later email can attach them. With `REPORT_PDF_SAVE_DIR` set, every PDF is also copied there as `<IST yyyymmdd-hhmmss>-<name>.pdf`; a failed copy is logged and never fails the report.

## 13.15 Sign-in and access scope (`api/dashboard_auth.py`, `api/access_scope.py`, `voice/grant.py`)

When `DASHBOARD_API_URL` is set, the browser signs in through `POST /v1/auth/login`; the API calls the Dashboard's login, refresh and `/me` endpoints and keeps the tokens in httpOnly cookies `sa_access` and `sa_refresh` (profile cached 15 s). Roles `NONE` and statuses `INVITED`, `SUSPENDED`, `DELETED` are refused. The principal carries the person's Dashboard page permissions as scopes.

`access_scope` maps Dashboard pages to data modules (`commerce`, `webanalytics`, `product`, `attribution`, `paidmedia`; ads delivery follows the attribution permission). `answer_views(principal)` gives the views the person may see; `blocked_query` refuses a query tool call outside them before it reaches Core; `scope_note` tells the model. Admins and people with full access see everything. Approving an ad change needs admin or an ads module (`api/bots.py::_acting_approver`).

`voice/grant.py` signs a short-lived grant naming the person who joined a voice room; it rides in the room metadata, is accepted only on the routes the voice worker needs, and is neither an admin session nor the shared key.

## 13.16 Module index (generated)

Every module under `src/seleric_swarm`, with the first line of its docstring and its public functions and classes, grouped by package. Generated by `documentation/gen_reference.py`.

<!-- gen:modules -->

### `(top level)`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `__init__.py` | — | — |
| `bootstrap.py` | — | `build_runtime` |
| `cancellation.py` | Cooperative cancellation backends. | `CancellationBackend`, `InMemoryCancellationBackend`, `RedisCancellationBackend`, `build_cancellation_backend`, `MissionCancelledError` |
| `main.py` | — | `get_runtime`, `lifespan`, `chatgpt_auth_callback`, `MissionRequest`, `PingRequest`, `root`, `health`, `readyz`, +8 more |
| `paths.py` | — | `repo_root`, `reports_dir` |
| `recovery.py` | Lease-fenced recovery and periodic execution for durable run attempts. | `RecoveryResult`, `WorkerResult`, `RunExecutionResult`, `ResumableRunExecutor`, `RetryableExecutionError`, `RunWorkQueue`, `RunRecoveryService`, `RunRecoveryWorker`, +5 more |
| `runtime.py` | — | `SwarmRuntime` |

### `agent`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `agent/__init__.py` | Seleric V3 agent runtime (Profile A). | — |
| `agent/answer_text.py` | Plain-text clean-ups applied to the final answer (moved from ``agent/validation/answer_audit.py``). | `replace_metric_ids`, `round_long_decimals`, `is_table_delimiter`, `numeric_tokens`, `strip_markdown_tables`, `indian_digit_grouping`, `drop_enumerations`, `with_roundings` |
| `agent/artifacts.py` | Artifact payload schemas — frozen contract, ``docs/refactor/CONTRACTS.md`` §3. | `EvidenceArtifact`, `Finding`, `CausalArtifact`, `PredictionArtifact`, `ForecastArtifact` |
| `agent/auto_chart.py` | A chart for the answer's main result, when the model asked for none. | `has_transcript_chart`, `main_result`, `auto_chart` |
| `agent/dependencies.py` | ``SelericDeps`` — frozen, ``CONTRACTS.md`` §1. | `SelericMcpClient`, `NullMcpClient`, `ExecutionLimits`, `SelericDeps` |
| `agent/email_tools.py` | Email tools: draft a MoM or an ad hoc email from the session, show it for approval, send only what was approved. | `MomAction`, `clean_subject`, `unfilled`, `build_email_tools` |
| `agent/forecast_plan.py` | Compile a typed ForecastPlan from the tool call's metric ids and horizon — code only, no LLM. | `compile_forecast_plan`, `render_forecast_plan` |
| `agent/grounding.py` | Deterministic grounding of an answer's figures against the tool results of the turn (no model call). | `answer_numbers`, `payload_numbers`, `payload_rows`, `placeholders`, `is_query_payload`, `grounding`, `quoted_figures`, `measured_in`, +5 more |
| `agent/limits.py` | Real execution-limit enforcement (Sprint 2 Profile A). | `BudgetVerdict`, `ExecutionBudgetTracker` |
| `agent/live_rows.py` | Live ad-platform envelopes as query results (D-244 bots). | `minor_per_major`, `as_query_result`, `same_hours_args`, `same_hours` |
| `agent/local_tools.py` | The loop's local tools: analysis helpers the model calls when a question needs them (never a forced stage). | `query_id_of`, `ToolView`, `build_local_tools` |
| `agent/loop.py` | The single reasoning loop: one PydanticAI agent run over the Core MCP tools and the local helpers. | `LoopResult`, `history_messages`, `degenerate`, `TurnPolicy`, `run_turn` |
| `agent/mcp_toolset.py` | The Core MCP read tools as PydanticAI tools for the single reasoning loop. | `compact_value`, `compact`, `filter_misuse`, `ist_today`, `flag_partial`, `flag_row_limit`, `with_full_limit`, `with_ads_scope`, +12 more |
| `agent/model.py` | Resolve the pydantic-ai model the V3 agent should run with. | `begin_loop_effort`, `set_loop_effort`, `mark_deep_turn`, `is_deep_turn`, `loop_effort`, `is_reasoning_model`, `EffortModel`, `resolve_loop_model` |
| `agent/model_health.py` | Pydantic-ai bridge over ``llm.service`` reliability. | `StreamStalled`, `HealthGatedChatModel`, `ProviderGatedModel`, `PatientModel`, `ReplayedStreamedResponse` |
| `agent/output.py` | ``ToolResult`` (frozen, ``CONTRACTS.md`` §2) and a draft V3 ``MissionResult``. | `ToolResult`, `MissionResult` |
| `agent/present.py` | The visuals that go with an answer: KPI cards, a table or a chart of the main result, chosen from its shape. | `number`, `query_id_of`, `Source`, `source_of`, `sources_of`, `humanize`, `indian_grouping`, `display_value`, +16 more |
| `agent/progress.py` | Live progress from a running mission, so the UI can show steps as they happen. | `set_progress_sink`, `clear_progress_sink`, `has_progress_sink`, `emit_progress`, `tool_label`, `AnswerStream`, `progress_handler` |
| `agent/prompt.py` | The single reasoning loop's system prompt. | `metric_index`, `calendar`, `system_prompt` |
| `agent/prompt_modules.py` | Loads the agent's prompt modules (markdown under ``prompt_library/``) so behaviour, query-type playbooks and per-domain knowledge live apart. | `Module`, `folder`, `one`, `domains_for` |
| `agent/prompt_slim.py` | What the loop trims from the text it sends on every step (the prefix was ~13.9k tokens; this is ~11k). | `slim_guide`, `slim_defs` |
| `agent/report_tools.py` | Generic PDF / Excel report builders for chat and bots. | `save_local_copy`, `markdown_to_pdf`, `build_report_tools` |
| `agent/runner.py` | Run one mission through the single reasoning loop and persist it where the UI already reads. | `run_v3_mission` |

### `analytics`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `analytics/__init__.py` | Pure analytics functions over already-fetched evidence (Profile C). | — |
| `analytics/chart_vocabulary.py` | Canonical chart vocabulary — the single source of truth for chart forms. | `normalize_chart_type`, `chart_type_catalog`, `chart_type_summary` |
| `analytics/comparison.py` | Period-over-period comparison — the arithmetic behind ``compare_periods``. | `MetricPoint`, `PeriodDelta`, `pair_key`, `period_deltas` |
| `analytics/grain.py` | Grain preconditions for the Analytics toolset — ``CONTRACTS.md`` A1.2 (ACCEPTED). | `period_span_days`, `validate_grain_set` |
| `analytics/visualization.py` | Chart spec construction. | `infer_unit_group`, `unit_groups_for_evidence`, `stacking_allowed`, `stacking_warning`, `DataShape`, `describe_evidence_shape`, `infer_chart_type_from_shape`, `reconcile_chart_type`, +3 more |

### `api`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `api/__init__.py` | API package — HTTP-facing helpers (async missions, etc.). | — |
| `api/access_scope.py` | What a signed-in person may see, taken from the Dashboard access profile. | `modules_for`, `manages_access`, `views_for`, `answer_views`, `scope_note`, `blocked_query` |
| `api/ad_actions.py` | Shared by the routes that run Meta ad actions (alert actions, bot proposals): one MCP client per request, and an action's refusal turned into its HTTP status. | `with_mcp_client` |
| `api/async_missions.py` | Async mission acceptance — seed running placeholder, finish in background. | `request_cancel`, `is_cancel_requested`, `clear_cancel`, `new_mission_id`, `seed_running_mission`, `enqueue_durable_mission`, `publish_durable_mission`, `run_mission_job`, +1 more |
| `api/bots.py` | Bots API (D-244 Phase 1, read-only bots). | `CreateBot`, `UpdateBot`, `NewTrigger`, `TriggerState`, `SkillBody`, `NewNote`, `Decision`, `NewRun`, +52 more |
| `api/business_state.py` | Business-state endpoint. | `BusinessStateRequest`, `business_state` |
| `api/conversations.py` | Ownership-aware conversation HTTP API. | `CreateThreadRequest`, `UpdateThreadRequest`, `SubmitMessageRequest`, `InitiateAttachmentRequest`, `CompleteAttachmentRequest`, `CreateMemoryRequest`, `UpdateMemoryRequest`, `MoveMemoryRequest`, +48 more |
| `api/dashboard_auth.py` | Dashboard login for the Office UI. | `login_attempt_allowed`, `DashboardAuthError`, `LoginBody`, `DashboardSession`, `api_root`, `access_allowed`, `roles_for`, `unwrap_data`, +12 more |
| `api/emails.py` | Email preview card + trusted contacts the Schedules UI manages. | `ApproveRequest`, `ContactBody`, `list_contacts`, `add_contact`, `remove_contact`, `email_status`, `approve_and_send` |
| `api/live_config.py` | Live ads monitor configuration API: rules, thresholds and baselines behind the Monitoring alerts. | `live_schema`, `live_config`, `save_live_config`, `reset_live_config`, `dry_run_live_config`, `live_baselines` |
| `api/mission_access.py` | Ownership policy for legacy mission-backed HTTP surfaces. | `request_principal`, `can_access_mission`, `require_mission_access` |
| `api/model_settings.py` | Settings → Models API (Rakazo-style model selection). | `get_settings`, `connect`, `disconnect`, `browser_origin`, `start_chatgpt`, `chatgpt_status`, `complete_chatgpt`, `connect_claude`, +2 more |
| `api/monitoring.py` | Monitoring panel API: what is watched per domain, how, and what the latest snapshot says. | `state`, `targets`, `config`, `catalogue`, `save_config`, `reset_config`, `refresh` |
| `api/notifications.py` | Notification center API: the live ads monitor's status, findings with their narration, and one-click actions. | `LabelBody`, `PreviewBody`, `feed`, `entity_activity`, `events`, `label`, `preview_action`, `approve_action` |
| `api/office/__init__.py` | Seleric AI Office — read-only spatial UI gateway. | — |
| `api/office/gateway.py` | Read-only HTTP surface for the Seleric AI Office UI. | `office_chart_types`, `list_office_missions`, `office_snapshot`, `office_stream` |
| `api/office/normalize.py` | Pure normalization: persisted mission payload -> office snapshot + UI events. | `normalize_events`, `build_office_snapshot` |
| `api/office/registry.py` | In-process registry of mission ids the office gateway can list. | `register_mission`, `known_mission_ids`, `clear` |
| `api/office/v3_adapter.py` | V3 mission -> office raw dict, for the Office UI's read path. | `v3_raw_snapshot` |
| `api/phase7.py` | Scoped search, run diagnostics and replay metadata APIs. | `search`, `run_diagnostics`, `backend_capabilities`, `replay_metadata` |
| `api/plan.py` | Shadow business planner API. Nothing here can change an ad. | `agent_meters`, `plan`, `PlanInput`, `add_plan_input` |
| `api/ready.py` | Readiness checks for /readyz — dependency surface without secrets. | `check_readiness`, `effective_capabilities` |
| `api/request_id.py` | Request ID correlation middleware. | `RequestIdMiddleware` |
| `api/security.py` | API security — optional API key + per-client rate limiting. | `SlidingWindowRateLimiter`, `ApiSecurityMiddleware` |
| `api/status.py` | Shared mission status helpers — one terminal set for API / runner / tests. | `is_terminal_status`, `coerce_typed_status` |
| `api/v3_state.py` | Process-level V3 mission/artifact stores for ``api/missions.py``. | `configure_v3_persistence`, `configure_v3_postgres`, `get_v3_mission_store`, `get_v3_artifact_store`, `reset_v3_stores` |

### `causal`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `causal/__init__.py` | — | — |
| `causal/diagnosis.py` | Diagnosis engine — why did a metric change, by how much, and how sure are we? | `MetricMeta`, `lineage_from_definitions`, `unit_count_metric`, `descendants`, `lineage_in_degree`, `CalendarFit`, `fit_calendar`, `Identity`, +19 more |
| `causal/dowhy_service.py` | DoWhy boundary. | `DoWhyUnavailable`, `CausalRequest`, `RefuterOutcome`, `DoWhyEstimate`, `DoWhyService`, `TimeSeriesEffect`, `conservative_interval`, `build_time_series_frame`, +1 more |
| `causal/estimate_pool.py` | Run the per-driver DoWhy estimates of one diagnosis in parallel worker processes. | `workers`, `warm`, `estimate_many` |
| `causal/graph_chart.py` | Build a ``causal_graph`` chart_spec from a diagnosis report's DoWhy DAGs. | `build_causal_graph_spec` |

### `config`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `config/__init__.py` | — | — |
| `config/secrets.py` | Secret resolution interface. | `resolve_secret` |
| `config/settings.py` | — | `Settings`, `parse_model_list`, `split_provider`, `helper_chat_model`, `configured_chat_model`, `get_settings` |

### `contracts`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `contracts/__init__.py` | — | — |
| `contracts/lookup.py` | — | `TimeRangeV1`, `CoordinatorClassificationV1`, `MetricMappingV1`, `DimensionMappingV1`, `TraceInfo`, `MissionError`, `ClaimView`, `EvidenceView`, +2 more |

### `conversations`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `conversations/__init__.py` | Conversation platform contracts and policy primitives. | — |
| `conversations/blobs.py` | Secure streaming blob storage used by conversation attachments. | `BlobValidationError`, `MalwareScanStatus`, `MalwareScanResult`, `MalwareScanner`, `UnavailableMalwareScanner`, `ClamAVMalwareScanner`, `BlobWriteResult`, `BlobStore`, +7 more |
| `conversations/context.py` | Deterministic Phase 6 memory, summary, extraction, and context services. | `normalize_memory_content`, `approximate_token_count`, `memory_identity`, `validated_memory`, `ThreadSummaryService`, `MemoryCandidateExtractor`, `memories_contradict`, `MemoryService`, +1 more |
| `conversations/contracts.py` | Canonical contracts for the Seleric conversation platform. | `ContractModel`, `PrincipalAuthMethod`, `Principal`, `ThreadStatus`, `MessageRole`, `MessagePartType`, `RunStatus`, `RunAttemptStatus`, +32 more |
| `conversations/event_mapping_v1.py` | Version 1 mapping from legacy mission events to public activity events. | `canonical_kind`, `event_type_for_mission_kind`, `map_mission_event` |
| `conversations/events.py` | Append-only activity event sink and optional delivery notification ports. | `EventNotifier`, `PollingEventNotifier`, `InMemoryEventNotifier`, `RedisEventNotifier`, `build_event_notifier`, `ActivityEventFields`, `ActivityEventSink` |
| `conversations/file_store.py` | Snapshot in-memory conversation repositories onto local disk. | `snapshot_conversations`, `restore_conversations`, `build_file_repositories` |
| `conversations/memory.py` | Thread-safe in-memory conversation repositories. | `InMemoryThreadRepository`, `InMemoryMessageRepository`, `InMemoryRunRepository`, `InMemoryArtifactRepository`, `InMemoryAttachmentRepository`, `InMemoryMemoryRepository`, `InMemoryFeedbackRepository`, `InMemoryThreadSummaryRepository`, +1 more |
| `conversations/phase7.py` | Scoped search and reciprocal-rank fusion. | `build_query_embedder`, `reciprocal_rank_fusion`, `InMemorySearchRepository`, `PostgresSearchRepository` |
| `conversations/postgres.py` | Postgres implementations of the conversation persistence ports. | `PostgresThreadRepository`, `PostgresMessageRepository`, `PostgresRunRepository`, `PostgresArtifactRepository`, `PostgresAttachmentRepository`, `PostgresMemoryRepository`, `PostgresThreadSummaryRepository`, `PostgresFeedbackRepository`, +2 more |
| `conversations/privacy.py` | Visibility policy primitives for conversation data. | `redact_text`, `redact_data`, `can_view_event`, `event_for_principal` |
| `conversations/repositories.py` | Persistence ports for durable conversation state. | `ThreadRepository`, `MessageRepository`, `RunRepository`, `ArtifactRepository`, `AttachmentRepository`, `MemoryRepository`, `ThreadSummaryRepository`, `SearchRepository`, +4 more |
| `conversations/schema.py` | Generate the public JSON Schemas from canonical Pydantic contracts. | `conversation_json_schema`, `main` |

### `domain`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `domain/__init__.py` | — | — |
| `domain/models.py` | — | `SeriesPoint`, `FeatureValue`, `StateRequest`, `MetricState`, `EvidenceArtifact`, `LeadershipTransfer`, `Claim` |

### `exploration`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `exploration/__init__.py` | Open-ended data exploration: plan a subspace from the catalogue, test it for unusual patterns, rank what survives multiple-testing control. See ``docs/EXPLORATION_MODEL.md``. | — |
| `exploration/engine.py` | Exploration engine — what is worth knowing in this data right now? | `FollowUp`, `Insight`, `ExplorationInput`, `ExplorationReport`, `windows`, `window_value`, `explore` |
| `exploration/insights.py` | Statistical primitives for insight extraction — pure functions, no I/O. | `normal_sf`, `two_sided_p`, `prediction_t`, `t_tail`, `Outstanding`, `outstanding_top`, `Trend`, `trend`, +9 more |
| `exploration/space.py` | The explorable data space, read from the live catalogue. | `configured_scope_ids`, `default_brand_id`, `default_meta_account_id`, `scope_dimensions`, `scope_keys`, `plan_dimensions`, `headline_metrics` |

### `forecasting`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `forecasting/__init__.py` | Governed multi-target forecasting (Chronos-2 + feature framework). | — |
| `forecasting/__main__.py` | CLI: ``python -m seleric_swarm.forecasting run\|explain ...``. | `main`, `explain_forecast` |
| `forecasting/assembler.py` | Point-in-time feature frame via ``semantic.raw_query_metric``. | `assemble_feature_frame`, `content_hash`, `compute_cutoff` |
| `forecasting/backtest.py` | Offline rolling-origin backtest and bundle promotion (P1). | `rolling_cutoffs`, `score_fold`, `propose_bundle_yaml`, `write_report`, `seasonal_naive_bands`, `fetch_daily_series`, `evaluate_target`, `main` |
| `forecasting/bakeoff.py` | Feature-set bake-off for the multivariate Chronos-2 forecast. | `FeatureChoice`, `BakeoffResult`, `run_bakeoff` |
| `forecasting/calendar.py` | Deterministic India calendar covariates — the only known-future features. | `FestivalEntry`, `PaydayConfig`, `CalendarConfig`, `load_calendar_config`, `clear_calendar_cache`, `festival_date_set`, `pre_festival_date_set`, `is_payday`, +4 more |
| `forecasting/calibration.py` | Run-time calibration of horizon-total bands from the series' own rolling-origin errors. | `empirical_total_error` |
| `forecasting/chart.py` | Forecast fan chart as a standard ``chart_spec`` (same widget as every other chart). | `build_forecast_chart_spec` |
| `forecasting/dataset.py` | Explicit dataset-preparation and feature-engineering report. | `describe_dataset` |
| `forecasting/derive.py` | Horizon totals and derived-ratio recomposition (code only, never LLM). | `horizon_totals`, `ratio_from_components`, `aggregate_days` |
| `forecasting/driver.py` | Driver-conditioned level. | `apply_driver_level`, `fetch_candidates` |
| `forecasting/engines.py` | Forecast engines and router ladder (Chronos /predict, ETS path, seasonal-naive). | `EngineForecast`, `RouterDecision`, `ChronosEngine`, `EtsEngine`, `SeasonalNaiveEngine`, `route_and_forecast`, `impute_series` |
| `forecasting/entities.py` | Entity selection for platform/channel/campaign/product/SKU forecasts. | `EntitySelection`, `select_entities`, `entity_filter`, `sum_mismatch_warning` |
| `forecasting/features.py` | Deterministic candidate feature generation for a forecast target. | `FeaturePriors`, `load_feature_priors`, `clear_feature_priors_cache`, `candidate_features`, `module_of` |
| `forecasting/gates.py` | Eligibility and temporal gates — every decision carries a reason code. | `cutoff_for`, `apply_temporal_cutoff`, `check_future_role`, `check_identity`, `check_date_basis`, `check_grain`, `check_unit`, `check_certified`, +4 more |
| `forecasting/horizon.py` | Turn forecast horizon slots into a concrete [start, end] window from as_of. | `resolve_horizon` |
| `forecasting/insights.py` | Generic, metric-agnostic facts about a forecast, computed in code. | `build_insight_facts`, `render_insight_facts` |
| `forecasting/pipeline.py` | Deterministic forecast pipeline — policies → frame → engines → artifact. | `ForecastOutcome`, `run_forecast` |
| `forecasting/policies.py` | Forecast policy registry — load and validate ``config/forecast_policies.yaml``. | `ProvisionalDefaults`, `PolicyDefaults`, `PromotionRules`, `Eligibility`, `EntityPolicy`, `BundleBacktest`, `FeatureBundle`, `TargetPolicy`, +8 more |
| `forecasting/quality.py` | Data-quality gates per series — verdicts: block, mask, drop, warn. | `Incident`, `IncidentsFile`, `load_incidents`, `clear_incidents_cache`, `assess_series`, `is_blocking`, `dropped_features` |
| `forecasting/scope.py` | Workspace brand taken from the principal's context, applied to forecast fetches. | `principal_brand_id`, `brand_filters` |
| `forecasting/score.py` | Score stored forecasts against days that have since matured. | `score_payload`, `is_due`, `mark_ran`, `fetch_actuals`, `load_recent_forecasts`, `write_score`, `main` |
| `forecasting/selection.py` | Data-driven choice of the driver that conditions a forecast's level. | `CandidateScore`, `Selection`, `select_driver`, `selection_facts` |
| `forecasting/types.py` | Shared typed contracts for the forecasting package. | `HorizonWindow`, `GateDecision`, `QualityVerdict`, `FeatureRole`, `DailyPoint`, `TargetForecast`, `FeatureFrame`, `ForecastPlanTarget`, +1 more |

### `llm`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `llm/__init__.py` | — | — |
| `llm/adapters/__init__.py` | — | — |
| `llm/adapters/azure_openai_compatible.py` | — | `normalize_openai_error`, `AzureOpenAICompatibleAdapter` |
| `llm/adapters/fake.py` | — | `hints_from_registry`, `resolve_as_of`, `classify_lookup_query`, `map_metric`, `map_dimension`, `synthesize_response`, `FakeLLMAdapter` |
| `llm/adapters/subscription.py` | Helper-model calls for a ChatGPT plan sign-in or the Claude Code CLI. | `text_from_sse`, `ChatGPTPlanAdapter`, `ClaudeCodeAdapter` |
| `llm/chatgpt_plan.py` | ChatGPT plan sign-in. | `host_id`, `authorize_url`, `credential_from_token`, `callback_redirect`, `begin_login`, `finish_login`, `complete_from_address`, `login_status`, +2 more |
| `llm/circuit_breaker.py` | Per-model health gate for the LLM gateway. | `CircuitBreaker` |
| `llm/claude_code.py` | Claude subscription via the signed-in Claude.ai OAuth credential. | `binary`, `run`, `status`, `ClaudeCodeModel` |
| `llm/errors.py` | — | `LLMErrorCode`, `LLMError`, `LLMStructuredOutputError` |
| `llm/factory.py` | — | `ProviderRouter`, `build_llm` |
| `llm/gateway.py` | LLM Gateway: thin facade over ``llm.service`` for helper / complete() callers. | `LLMGateway` |
| `llm/metering.py` | Per-mission LLM token/latency metering (docs/44 ticket PRD-002). | `MissionUsage`, `MeteredLLMPort` |
| `llm/model_spec.py` | Routing metadata for one candidate model behind the LLM gateway. | `ModelSpec` |
| `llm/models_store.py` | Settings → Models (Rakazo-style): provider connections plus the Main and Helper model lists. | `ModelsError`, `VersionConflict`, `Connection`, `load`, `builtin_connections`, `connections`, `check_base_url`, `add_connection`, +9 more |
| `llm/port.py` | — | `ChatMessage`, `LLMRequestMetadata`, `LLMRequest`, `TokenUsage`, `LLMResponse`, `StructuredLLMResponse`, `LLMPort` |
| `llm/service.py` | Single source of LLM reliability: classify, cool down, retry/wait, and fall back. | `is_overload_error`, `normalize_error`, `is_retryable`, `is_transient`, `cooldown_seconds`, `retry_after_hint`, `ModelHealth`, `wait_seconds`, +1 more |
| `llm/structured.py` | — | `extract_json_object`, `schema_instruction`, `with_schema_instruction`, `parse_structured` |
| `llm/tracing.py` | Translate an :class:`LLMRequest` into LangSmith run metadata + a span name. | `llm_run_metadata`, `llm_run_name`, `enforce_llm_run_metadata` |

### `mail`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `mail/__init__.py` | Session email: MoM and ad hoc drafts, recipients, Excel attachment, and the approve-then-send flow. | — |
| `mail/chart.py` | Email charts: a PNG line chart per time-series dataset, drawn from the stored rows (never from numbers the model typed). | `chartable`, `chart_png` |
| `mail/draft.py` | The two email formats, rendered as styled HTML, a plain-text fallback and the markdown the preview card shows. | `EmailTable`, `EmailChart`, `RenderedEmail`, `ActionItem`, `MoM`, `AdHoc`, `render_mom`, `render_ad_hoc` |
| `mail/evidence.py` | Excel datasets from the evidence a thread's queries stored: the original values, never display strings or numbers the model retyped. A query with nothing stored is returned as missing so the caller can say so instead of  | `datasets_for`, `tables_for`, `charts_for` |
| `mail/excel.py` | The email's Excel attachment, built from the datasets the user picked (never every query result). | `Column`, `Dataset`, `build_workbook` |
| `mail/graph.py` | Send through Microsoft Graph as the configured mailbox (the account ReportAutomation sends its reports from). | `to_mime`, `GraphTransport` |
| `mail/recipients.py` | Recipient resolution: an explicit address or a trusted contact, otherwise a question. Never a guess. | `Contact`, `Resolved`, `Clarify`, `ContactBook`, `resolve` |
| `mail/send.py` | Approve-then-send, with the guarantees that make sending safe. | `SendStatus`, `NotApproved`, `StaleApproval`, `Rejected`, `Aborted`, `Attachment`, `Draft`, `SendReceipt`, +6 more |
| `mail/session.py` | The process's mail wiring: the shared record store, the Graph sender and the trusted contacts. | `MailRuntime`, `set_mail_runtime`, `disable_mail`, `contacts_path`, `allowed_domains`, `load_contacts`, `save_contacts`, `get_mail_runtime` |

### `models`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `models/evaluation.py` | Prediction → actual feedback loop (spec §20, Profile C Sprint 3). | `PredictionError`, `evaluate_prediction`, `pair_predictions_with_actuals`, `summarize`, `wql`, `mase`, `coverage`, `bias`, +2 more |
| `models/service.py` | Forecasting over already-fetched evidence (Profile C, Sprint 3). | `ForecastResult`, `ForecastUnavailable`, `ForecastPathResult`, `forecast_series`, `forecast_path`, `ModelRecord`, `InMemoryModelRegistry`, `YamlModelRegistry`, +1 more |

### `observability`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `observability/__init__.py` | Tracing and flow helpers (``tracing``, ``traces``, ``flow``). | — |
| `observability/flow.py` | Terminal-visible mission flow logging. | `log_mission_event`, `log_mission_step` |
| `observability/traces.py` | One OpenTelemetry span per V3 mission (Sprint 3 Profile A). | `MissionTraceHandle`, `mission_trace` |
| `observability/tracing.py` | — | `redact_value`, `redact_mapping`, `redact_processor`, `configure_logging`, `configure_langfuse_env`, `ensure_openai_tracing`, `configure_langsmith_env`, `configure_opentelemetry`, +10 more |

### `persistence`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `persistence/__init__.py` | — | — |
| `persistence/file_store.py` | Local-disk persistence for chat, missions, and V3 stores. | `dump_v3_mission`, `load_v3_mission`, `FileMissionStore`, `FileV3MissionStore`, `FileV3ArtifactStore`, `FilePaths`, `file_paths` |
| `persistence/memory.py` | — | `MissionStore`, `extract_events`, `filter_events`, `InMemoryMissionStore` |
| `persistence/migrate.py` | Small ordered SQL migration runner for Seleric's Postgres schema. | `run_migrations`, `main` |
| `persistence/postgres.py` | Optional durable Postgres mission store. | `PostgresMissionStore`, `build_store` |
| `persistence/retention.py` | Raw evidence retention: the fetched rows behind answers are kept ``ARTIFACT_RETENTION_DAYS`` (owner 2026-12-17: 30). | `prune`, `run_daily` |
| `persistence/v3_artifacts.py` | Postgres-backed V3 artifact store: evidence, findings, plans and turn records. | `PostgresV3ArtifactStore` |

### `protocols`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `protocols/__init__.py` | — | — |
| `protocols/mcp/__init__.py` | — | — |
| `protocols/mcp/gateway.py` | — | `MCPGateway` |
| `protocols/mcp/servers/__init__.py` | — | — |
| `protocols/mcp/servers/seleric_remote.py` | Streamable-HTTP adapter for the hosted Seleric catalogue/metrics MCP server. | `MCPUnavailableError`, `SelericMCPTransport`, `RemoteToolServer`, `build_seleric_servers` |

### `semantic`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `semantic/__init__.py` | Catalogue knowledge through one port. | — |
| `semantic/_fake.py` | In-memory SemanticPort for tests. No MCP. | `FakeSemanticPort` |
| `semantic/_mcp_port.py` | MCP adapter for SemanticPort. Capability names live only in this module. | `CatalogueCaller`, `McpSemanticPort` |
| `semantic/_port.py` | SemanticPort and the values that cross it. | `CatalogueError`, `ConceptResolution`, `ValueCandidate`, `ValueCandidates`, `MetricDefinition`, `MetricsQueryArgs`, `QueryResponse`, `concept_from_payload`, +4 more |
| `semantic/_read_model.py` | Immutable catalogue read model. Unknown payload fields land in ``extra``. | `MetricRecord`, `DimensionRecord`, `HierarchyRecord`, `ViewRecord`, `BrandRecord`, `SemanticReadModel` |

### `services`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `services/__init__.py` | — | — |
| `services/bots/__init__.py` | — | — |
| `services/bots/contexts.py` | Run contexts: data blocks code reads before a bot run and the record it keeps after, declared, never branched on. | `Prepared`, `Context`, `PlanFigures`, `PilotState`, `declared`, `record` |
| `services/bots/cron.py` | Cron arithmetic for bot schedules. Pure, so the store can validate a schedule without importing the scheduler. | `next_cron` |
| `services/bots/day_forecast.py` | Shared day forecast: forecast_metrics Chronos P50 (+ P10/P90) and order-date return basis. | `today_ist`, `load`, `save`, `is_fresh`, `public`, `as_tool_fc`, `meter_basis`, `compute`, +1 more |
| `services/bots/decisions.py` | D-274 Decision ledger: one record, and one conversation thread, per change to a Meta campaign. | `kind_of`, `title`, `recommend`, `rejected_today`, `reject`, `taken`, `observe`, `drop_overtaken`, +9 more |
| `services/bots/delivery.py` | Where a finished bot run goes besides the Bots page (D-244 B7, B19, B20): the Notification Center feed and email. | `why_notify`, `tables`, `subject`, `recipients`, `schedule_requires_pdf`, `email`, `deliver` |
| `services/bots/finding_handoff.py` | B31: write a bot run's analysis onto ``monitor.findings.diagnosis`` (findings are the record). | `finding_ids_from_run`, `load_findings`, `findings_brief`, `recommend_tool`, `map_proposal_to_action`, `build_patch`, `apply_bot_diagnosis`, `note_not_investigated`, +1 more |
| `services/bots/hindsight.py` | Bot memory on Hindsight Cloud (D-244 B13/B18): learned facts and operator notes, never authored instructions. | `Memory`, `memory`, `new_note_id`, `document_name`, `document_data`, `brand_documents`, `recalled_block`, `learning` |
| `services/bots/hot_attribution.py` | Direct ClickHouse reads of serve.live_orders for the Agent hot-path refresher. | `ch_json_rows`, `query_today`, `query_breakdown`, `query_bars`, `query_funnel_today`, `query_order_list`, `query_google_spend`, `parse_window`, +7 more |
| `services/bots/hot_bot_pack.py` | Fill SQLite bot working pack for Campaign Execution (not the main agent). | `refresh_bot_pack` |
| `services/bots/hot_config.py` | Load config/hot_path.yaml for the Agent hot-path refresher. | `load`, `enabled_brands` |
| `services/bots/hot_debug.py` | Realtime stream reconcile for the Live data page (bots only). | `reconcile` |
| `services/bots/hot_refresher.py` | Hot-path refresher: pull live attribution + Meta + rates into per-brand SQLite. | `refresh_brand`, `refresh_all`, `loop`, `main` |
| `services/bots/hot_store.py` | Per-brand SQLite store for the Agent hot path (Today dashboard). | `hot_dir`, `brand_path`, `open_brand`, `set_snapshot`, `mark_stale_if_needed`, `upsert_sales_day`, `replace_attr_channels`, `replace_attr_campaigns`, +18 more |
| `services/bots/live_state.py` | What is actually running on Meta, and whether a recommendation still fits it (D-274). | `campaign_id`, `delivering`, `annotate`, `latest`, `verdict`, `check_runs` |
| `services/bots/meter_tool.py` | The Marketing bot's reading of A06's meters: one read-only tool, and the table its report shows. | `compact`, `build` |
| `services/bots/peer_meter.py` | D-281 campaign and ad meter: Bad / Average / Good from modelled profit per rupee spent by every Meta campaign (or ad) that spent in the last N complete days, recomputed on each read. D-283: the bands are break-even lines | `SettingsError`, `Conflict`, `load_defaults`, `check`, `settings`, `save`, `latest_plan`, `grade`, +2 more |
| `services/bots/pilot_state.py` | Campaign Pilot: the live state of the piloted campaign, read in code before each run (2026-12-12). | `block`, `changes` |
| `services/bots/plan.py` | D-276 / tool-backed forecast: the Campaign Execution day plan — every figure from tools, not the LLM. | `hour_windows`, `check_config`, `title_date`, `coverage_args`, `stale_sources`, `pending_checkpoint`, `five_pm_cut_ready`, `fetch`, +21 more |
| `services/bots/proposals.py` | D-262: a bot proposes Meta ad changes; a named person approves; only then does the change run. | `normalise`, `brand_defaults`, `ProposalError`, `approvers`, `end_of_ist_day`, `budget_lines`, `clean_calls`, `check_arguments`, +25 more |
| `services/bots/repeats.py` | Repeated recommendations (owner 2026-12-18): only a new or changed recommendation is "action needed". | `key`, `standing`, `read`, `note`, `restate` |
| `services/bots/report.py` | D-253: a run's result as data for the Bots inbox (decisions, checks, movers), stored next to the Markdown answer. | `Proposal`, `Mover`, `Check`, `RunResult`, `read_of`, `code_checks`, `cut_to`, `check_result`, +5 more |
| `services/bots/schedule.py` | Bot triggers: when a cron trigger is due, which new monitoring findings a signal trigger picks up, and whether a watched read changed (the watch check itself calls the live tool in the worker, outside these transactions) | `fire`, `run_now`, `scoped`, `due_cron`, `new_findings`, `tick`, `claim_watches`, `truncated`, +4 more |
| `services/bots/settings_tools.py` | D-257: tools a bot gets when a person talks to it, so "every Monday 9:00 email me the weekly report in this format" sets itself up. Only for chat runs and manual runs with a question (a person is there); scheduled, signa | `gets_settings_tools`, `schedule_view`, `knowledge`, `document_tools`, `build` |
| `services/bots/store.py` | Postgres access for Bots (schema ``bots``, migrations 022-025): registry, triggers, runs, activity, skills. | `BotError`, `VersionConflict`, `engine`, `new_id`, `templates`, `skill_library`, `check_tools`, `check_trigger`, +38 more |
| `services/bots/today_settings.py` | Today page pace settings: daily net-sales goal and the rolling-average window. | `SettingsError`, `Conflict`, `load_defaults`, `check`, `settings`, `save` |
| `services/bots/tracking.py` | D-268: an hourly brief checks the previous brief's decisions against what actually changed on the live accounts. | `snapshot`, `previous`, `diff`, `block`, `matched`, `poisson_side`, `poisson_read`, `windows`, +5 more |
| `services/bots/worker.py` | Bots worker (compose service ``bots-cron``): schedules triggers and executes queued bot runs on the agent runner. | `bots_enabled`, `brief`, `question`, `task`, `skipped_eda`, `settled`, `tool_activity`, `policy`, +8 more |
| `services/business_state/__init__.py` | — | — |
| `services/business_state/detectors.py` | — | `RobustZScoreResult`, `robust_zscore`, `RobustZScoreDetector` |
| `services/business_state/facade.py` | — | `BusinessStateService` |
| `services/business_state/features.py` | — | `compute_features`, `classify_freshness` |
| `services/business_state/formatter.py` | The latest business-state snapshot, as the data the agent loop's ``business_snapshot`` tool returns. | `snapshot_age_hours`, `is_stale` |
| `services/business_state/profiles.py` | — | `ProfileLoader` |
| `services/business_state/series.py` | — | `fetch_series` |
| `services/catalogue_bootstrap.py` | Live Cube catalogue cache — warmed once at startup, refreshed on TTL. | `CatalogueMetricMeta`, `CatalogueSnapshot`, `CatalogueBootstrap` |
| `services/creatives.py` | D-267: an image or video uploaded in a chat becomes a Meta ad creative. | `CreativeError`, `new_key`, `signed_url`, `verify`, `remember`, `lookup`, `recent`, `any_stored`, +2 more |
| `services/domain_health/__init__.py` | Domain health package. | — |
| `services/domain_health/judge.py` | Decide whether a metric's latest daily value needs attention. | `Judgement`, `infer_shape`, `mad_sigma`, `judge` |
| `services/domain_health/models.py` | — | `ResolvedMetric`, `DomainStateSnapshot` |
| `services/domain_health/monitor_config.py` | User-editable monitoring configuration: shipped defaults (config/domain_health_profiles.yaml) plus stored overrides. | `ConfigError`, `VersionConflict`, `OverrideStore`, `validate_domain`, `merge_domain`, `candidates` |
| `services/domain_health/resolver.py` | — | `DomainHealthProfiles`, `display_kind`, `DomainStateResolver` |
| `services/domain_health/scheduler.py` | — | `monitoring_time_range`, `build_headline_snapshot`, `domains_due`, `run_once`, `main`, `cli` |
| `services/domain_health/snapshot_store.py` | — | `SnapshotStore` |
| `services/eda.py` | D-244 B23-B28: the bot's exploratory data analysis, computed in code on every run; the bot reads it and decides (B24). | `normalise_insight`, `percentile`, `today_by_hour`, `daily_totals`, `history_by_day`, `where_today_sits`, `trend`, `drivers`, +7 more |
| `services/elapsed.py` | Today-in-progress facts shared by ``query_metrics`` and the answer validator. | `now_in`, `in_progress_day`, `state_cutoff_hour`, `completed_hours`, `covers_in_progress_day`, `same_span` |
| `services/live_monitor/__init__.py` | Live ads monitor: platform entities discovered every tick, judged by registered and user-written rules. | — |
| `services/live_monitor/actions.py` | One-click actions on a live finding: preview (build the exact MCP calls, let the MCP check its guardrails with validate_only), then approve (run them, collecting the MCP's confirmation token server-side). | `ActionError`, `actions_enabled`, `agent_prompt`, `preview`, `approve` |
| `services/live_monitor/adapters/__init__.py` | — | — |
| `services/live_monitor/adapters/meta.py` | Meta source adapter (reads through Seleric MCP ``meta_*`` tools) and the Meta one-click actions. | `normalise_insight`, `roll_up`, `campaign_entity`, `adset_entity`, `ad_entity`, `MetaAdapter`, `field_catalogue`, `raise_pct` |
| `services/live_monitor/backtest.py` | Replay the last N days of Meta insights and report findings per day per rule. | `day_snapshot`, `run` |
| `services/live_monitor/baselines.py` | Nightly baselines: per entity and level, p10 / p50 / p90 of daily values and the pooled value over the window, plus the account's hour-of-day curves (spend and impressions). Pure computation; storage is in ``store``. | `compute`, `cumulative_curve`, `pixel_by_day` |
| `services/live_monitor/config.py` | Live monitor configuration: shipped YAML defaults plus one user-saved document (versioned, validated). | `AttributionWindow`, `Expectations`, `TenantActions`, `Tenant`, `ManualGuardrails`, `CampaignOverride`, `GuardrailConfig`, `BandConfig`, +15 more |
| `services/live_monitor/core/__init__.py` | — | — |
| `services/live_monitor/core/conditions.py` | User-written rules: a list of (field, op, value) conditions joined by all/any. Interpreted, never evaluated as code. | `ConditionError`, `validate_conditions`, `resolve_value`, `evaluate` |
| `services/live_monitor/core/context.py` | What a rule can see besides its entity: baselines, finance guardrails, tenant config, stats settings, the clock. | `Band`, `BaselineBook`, `Guardrails`, `RuleContext` |
| `services/live_monitor/core/model.py` | Platform-neutral entity model. Adapters normalise their platform into these types; rules read only these. | `derive`, `sum_metrics`, `Entity`, `Snapshot`, `FieldDef`, `Hit`, `Finding` |
| `services/live_monitor/core/registry.py` | Registries: source adapters, rules and actions. Everything the config page and runner know comes from here. | `Params`, `RuleDef`, `register_rule`, `ActionInput`, `ToolCall`, `ActionPlan`, `ActionDef`, `register_action`, +3 more |
| `services/live_monitor/core/schema.py` | The schema the configuration page draws from: rules with their param schemas, actions, fields and operators per platform. The page has no rule-specific code; a rule registered here appears there with its form. | `build` |
| `services/live_monitor/core/stats.py` | Probability judgments for low-volume ad entities. Pure functions. | `gamma_posterior`, `prob_rate_below`, `prob_cpa_above`, `shrunk_aov`, `prob_roas_below`, `prob_zero`, `beta_posterior`, `prob_p_below`, +1 more |
| `services/live_monitor/diagnose.py` | Structured diagnosis for a live finding: deterministic gates + artifacts only (B31). | `gates_from_evidence`, `artifacts_from_evidence`, `pick_recommended`, `fallback_cause`, `fallback_bullets`, `diagnose` |
| `services/live_monitor/engine.py` | Evaluate due rules on a snapshot. Pure: no I/O, so the same code runs live, in the dry-run API and in the backtest. | `finding_id`, `Evaluation`, `active_rules`, `evaluate` |
| `services/live_monitor/guardrails.py` | Finance guardrails, recomputed nightly, and the pixel-vs-store tracking reference. | `compute`, `effective`, `finance_query`, `store_orders_query`, `tracking_reference` |
| `services/live_monitor/mcp.py` | Seleric MCP client for the live monitor: ad-platform reads and the gated writes behind one-click actions. | `McpToolError`, `McpClient` |
| `services/live_monitor/narrate.py` | Plain-language narration of a finding's change (opened, reopened, severity changed, resolved). | `fallback`, `narrate` |
| `services/live_monitor/rules/__init__.py` | — | — |
| `services/live_monitor/rules/compliance.py` | Playbook compliance rules. Setup rules apply only to campaigns whose name matches the tenant's ``compliance_name_pattern`` (campaigns built to the playbook); status, review and pixel rules apply everywhere. | `NoParams`, `in_scope`, `StatusParams`, `status_not_active`, `ad_review_issue`, `missing_campaign_label`, `missing_ig_stream`, `wrong_pixel_or_event`, +3 more |
| `services/live_monitor/rules/performance.py` | P0 performance rules. Every threshold is a param (editable in Seleric Agent); defaults come from brand 20 history. | `daily_budget_inr`, `PacingParams`, `spend_pacing`, `NoPurchaseParams`, `spend_no_purchase`, `CpaParams`, `cpa_above_allowable`, `RoasParams`, +19 more |
| `services/live_monitor/runner.py` | Live ads monitor: every 5 minutes, discover the live tree, run the due rules, reconcile findings, narrate changes. | `due_cadences`, `baselines_due`, `Plan`, `reconcile`, `finding_row`, `frozen_rules`, `pulse`, `evaluate_stored`, +5 more |
| `services/live_monitor/store.py` | Postgres access for the live monitor (schema ``monitor``): state, baselines, findings, events, action requests. | `engine`, `get_state`, `put_state`, `state_updated_at`, `write_baselines`, `load_baselines`, `book_from_rows`, `baselines_view`, +14 more |
| `services/mcp_query.py` | One metrics_query argument builder + call. Used by BSS series, Hybrid fetch, and fetch_series. | `scope_date_axis`, `with_date_axis`, `relabel_undated`, `applied_axes`, `axis_statement`, `row_date`, `dimension_value`, `split_dimension_dict`, +2 more |
| `services/metrics.py` | — | `cadence_stem`, `is_intraday_id`, `MetricDefinition`, `MetricRegistry`, `lead_agent_for_hints`, `is_percent_share_metric`, `percent_points`, `format_metric_value` |
| `services/monitoring/__init__.py` | Unified business monitoring: targets (floor / target / ceiling) judged on the semantic layer's own series. | — |
| `services/monitoring/evaluate.py` | V1 target evaluation: one metric, one day, against a floor / target / ceiling. Pure: no I/O, no metric names. | `MetricDef`, `Band`, `GateConfig`, `DataEvent`, `Evaluation`, `data_events`, `untrusted_days`, `classify`, +4 more |
| `services/monitoring/read.py` | Read side of the monitor schema: what the app shows. No metric names; labels, bands and states come from Postgres. | `shape_state`, `read_state`, `compact_open_findings` |
| `services/monitoring/runner.py` | Evaluate brand targets against the semantic layer's series and record the result in Postgres (schema ``monitor``). | `Loaded`, `Desired`, `load_metrics`, `load_known_days`, `fetch_series`, `default_as_of`, `judged_days`, `changed_definitions`, +8 more |
| `services/ontology.py` | Live OpenMetadata ontology snapshot, fetched from seleric-mcp. | `OntologyPort`, `OntologyService` |
| `services/planning/__init__.py` | — | — |
| `services/planning/a06.py` | An agent's meters: each metric against its goal and against its own history, its composites, and whether it can meet its share of the company goal. Pure functions; the metric definitions come from ``records``. | `Period`, `Entity`, `cpa_anchors`, `meters`, `composites`, `coverage`, `fatigue`, `closure` |
| `services/planning/decide.py` | From a frozen snapshot of facts to a plan. Pure: the same snapshot always gives the same plan, so a stored one can be replayed, and later goal edits or late returns cannot change what was decided. | `digest`, `spare_stock`, `forecast`, `options`, `decide` |
| `services/planning/meters.py` | Reads an agent's figures and returns its meter rows. The Marketing bot, its report, the API and the planner all use this one function, so they show the same numbers. Reads only. | `num`, `period_of`, `read`, `share_of_goal`, `economics` |
| `services/planning/records.py` | Goals, agent objectives and planning policy, and the read-only client planning uses. | `RecordsUnavailable`, `Goal`, `InputSpec`, `Provider`, `Policy`, `Source`, `Metric`, `Composite`, +5 more |
| `services/planning/run.py` | Shadow business planner: collect the facts, decide, record. It applies nothing and can call no tool that would. | `budget_owners`, `collect`, `run`, `main` |
| `services/planning/solver.py` | Which combination of budget changes is worth making, given the cash, stock, dispatch and ad budget every campaign shares. | `Option`, `Limits`, `Target`, `evaluate`, `remaining`, `solve` |
| `services/planning/store.py` | Planning's own records: hand-entered figures and shadow plans. Both are append-only, and nothing else is written. | `people`, `read_inputs`, `known`, `dated`, `add_input`, `latest_plan`, `save_plan` |
| `services/query_enhance.py` | Fast query enhancer — rewrite ambiguous drafts into system-ready questions. | `QueryEnhanceError`, `enhance_query` |
| `services/time_range.py` | — | `as_of_date`, `window_from_query`, `resolve_time_range` |

### `state`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `state/__init__.py` | V3 runtime state stores (Profile A — Sprint 1 scaffolding). | — |
| `state/artifacts.py` | ``ArtifactStore`` — Profile A owns this (``CONTRACTS.md`` §3). | `ArtifactStore`, `InMemoryArtifactStore` |
| `state/cache.py` | ``MissionQueryCache`` (Sprint 3 Profile A). | `MissionQueryCache` |
| `state/missions.py` | V3 Mission model + store (Profile A — Sprint 1 scaffolding). | `Mission`, `MissionStore`, `InMemoryMissionStore` |
| `state/scratchpad.py` | ``Scratchpad`` — per-run working memory (agent tracking). | `Scratchpad` |

### `swarm`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `swarm/__init__.py` | Seleric two-axis dynamic swarm (domain x intelligence). | — |
| `swarm/providers/__init__.py` | Swarm provider ports (anomaly detectors / metric reading types). | — |
| `swarm/providers/base.py` | Provider ports - the seams you plug real data / models into (architecture sec. 3, 5, 10-13). | `MetricReading`, `DomainEvent`, `DataResult`, `AnomalyFinding`, `CausalQuery`, `CausalResult`, `ForecastResult`, `RankedInterventions`, +8 more |

### `toolsets`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `toolsets/__init__.py` | — | — |
| `toolsets/_data.py` | Shared data-access helpers for the diagnosis, composition and exploration tools. | `cache_key`, `cached_metrics_query`, `fetch_failure`, `raw_query_metric`, `evidence_index`, `put_evidence`, `resolve_concept`, `reject_unknown_metric` |
| `toolsets/analytics.py` | Evidence plumbing for the chart tool. | `generate_visualization` |
| `toolsets/catalogue_index.py` | Catalogue LTM — local Qdrant-backed semantic search over the live catalogue. | `point_id`, `compose_embedding_text`, `build_embedder`, `build_client`, `ensure_collection`, `upsert_entry`, `search_catalogue`, `list_catalogue`, +2 more |
| `toolsets/composition.py` | Break an additive metric into the lines it is built from (catalogue ``formula.composition``). | `break_down_metric` |
| `toolsets/diagnosis.py` | DiagnosisToolset — "why did <metric> change?" in one call. | `diagnose_metric_change` |
| `toolsets/entity_audit.py` | Entity audit — the figures behind "which campaigns / products / channels work and which leak money", computed in code. | `Entity`, `Roles`, `pick_roles`, `entities_of`, `Audit`, `audit` |
| `toolsets/exploration.py` | ExplorationToolset — "what is worth knowing in this data?" in one call. | `explore_data` |
| `toolsets/forecasting.py` | ForecastToolset — governed multi-target forecasts for follow-ups. | `forecast_metrics` |
| `toolsets/policy_config.py` | Tool precondition thresholds ported from ``config/*_policies.yaml`` (A1.3). | — |
| `toolsets/sandbox.py` | SandboxToolset — run agent-authored python over already-fetched evidence. | `workspace_key`, `workspace_note`, `run_python` |
| `toolsets/sandbox_child.py` | The sandbox's child process: runs one agent-authored script and prints its outcome as JSON. | `main` |

### `voice`

| Module | Responsibility (first docstring line) | Public functions / classes |
|---|---|---|
| `voice/__init__.py` | Voice agent (LiveKit) — Phase 0. | `room_name_for_thread` |
| `voice/dev_page.py` | A minimal same-origin join page for the Phase 0 transport proof. | `voice_dev_page` |
| `voice/grant.py` | Short-lived proof that a voice worker may act as the person who joined the room. | `grant_secret`, `mint_voice_grant`, `principal_from_grant` |
| `voice/projection.py` | LiveKit-facing context projection for a voice session. | `VoiceProjection`, `project_voice_context`, `fetch_voice_projection` |
| `voice/speech.py` | One voice, one utterance at a time. | `SpeechQueue` |
| `voice/token.py` | ``POST /v1/voice/token`` — mint a LiveKit room JWT for the calling principal. | `VoiceTokenRequest`, `VoiceTokenResponse`, `mint_voice_token`, `mint_room_jwt` |
| `voice/worker.py` | ``seleric-voice`` — the LiveKit agent worker process. | `VoicePrincipal`, `principal_from_metadata`, `LatencyLog`, `build_voice_agent`, `format_spoken_summary`, `split_spoken_chunks`, `ask_reply`, `narration_line`, +4 more |
<!-- /gen:modules -->
