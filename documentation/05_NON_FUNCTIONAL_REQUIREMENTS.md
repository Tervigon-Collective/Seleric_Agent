# 6. Non-functional requirements

Each requirement gives the measurable value the code or deployment enforces. Where the owner has set no target, the row says **not set** and gives the measured baseline rather than an invented number. Defaults are code defaults; "deployed" values were read from the containers on 2026-12-18.

## 6.1 Performance (NFR-PERF)

| Id | Requirement | Value | Status |
|----|-------------|-------|--------|
| NFR-PERF-1 | A chat answer should complete fast enough for conversation | Not set. Baseline: completed chat runs p50 24 s, p90 76 s (77 runs, last 30 days) | Measured |
| NFR-PERF-2 | A run shall never exceed the mission hard timeout | `MISSION_TIMEOUT_S` 900 s deployed (api, recovery); 660 s in `bots-cron` | Implemented |
| NFR-PERF-3 | A normal turn's soft budget shall withdraw tools in time to answer | 150 s, 10 steps, 20 tool calls; deep turn: mission timeout − 90 s, 60 steps, 50 tool calls | Implemented |
| NFR-PERF-4 | Answer text shall stream to the client as it is written | `AGENT_STREAM_ANSWER` 1 | Implemented |
| NFR-PERF-5 | Each Core tool call shall be bounded | `AGENT_TOOL_TIMEOUT_S` 45 s; result ≤ 14,000 characters and 60 list rows to the model; up to 100,000 rows fetched | Implemented |
| NFR-PERF-6 | Waiting for a model shall be bounded | HTTP read timeout `AGENT_LLM_TIMEOUT_S` 45 s / 240 s deployed; wait budget 60 s / 90 s deployed; per-request cap 300 s; stall cap 30 s | Implemented |
| NFR-PERF-7 | Repeated identical tool calls in a turn shall not reach Core | Turn cache | Implemented |
| NFR-PERF-8 | Diagnosis driver estimates shall run in parallel processes | Forkserver pool; 7 estimates 9.5 s → 2.0 s (`causal/estimate_pool.py`) | Implemented |
| NFR-PERF-9 | The Today and Live data pages shall never wait on MCP or ClickHouse in the request path | `GET /v1/bots/hot` reads the per-brand SQLite file only; refresher every 60 s, stale after 300 s (`config/hot_path.yaml`) | Implemented |
| NFR-PERF-10 | The live ads monitor shall evaluate its five-minute rules every five minutes | `live-monitor-cron` loop; hourly and daily rules on their cadence | Implemented |
| NFR-PERF-11 | A bot run shall start within one scheduler tick of being due | `BOTS_TICK_S` 15 s; bot turn budget `BOTS_TURN_BUDGET_S` 480 s / 600 s deployed | Implemented |
| NFR-PERF-12 | Readiness probes shall be bounded | `READINESS_TIMEOUT_S` 2 s per check | Implemented |

## 6.2 Reliability and availability (NFR-REL)

| Id | Requirement | Mechanism / value | Status |
|----|-------------|-------------------|--------|
| NFR-REL-1 | An accepted message shall never be lost, even if the API or worker crashes | Run, attempt and outbox rows written in one transaction; Postgres `NOTIFY` plus polling | Implemented |
| NFR-REL-2 | A crashed or stuck worker's run shall be retried by another | Lease 60 s, heartbeat 15 s, fenced by a version; up to 3 attempts; back-off 5 s × 2^(n−1) + jitter | Implemented |
| NFR-REL-3 | A late worker shall not overwrite a newer attempt's result | Compare-and-set on the attempt version; terminal event only after the CAS | Implemented |
| NFR-REL-4 | A deploy shall let running answers finish | Drain `RUN_DRAIN_TIMEOUT_S` 960 s; `recovery` stop grace 17 min | Implemented |
| NFR-REL-5 | A model provider failure shall fall back to the next model | Fallback chain with cooldowns (AI-34) | Implemented |
| NFR-REL-6 | A forecast service failure shall degrade, not fail | Chronos → ETS → refusal with reason codes | Implemented |
| NFR-REL-7 | A bot run that fails on a transient model error shall be requeued | `BOT_LLM_MAX_REQUEUES` | Implemented |
| NFR-REL-8 | An email or ad change shall happen at most once | Email: `SENDING` before awaiting, unknown outcome not retried. Ads: durable request id, read-back before "done" | Implemented |
| NFR-REL-9 | Telemetry failures shall never fail a run | Best-effort tracing (`observability/tracing.py`) | Implemented |
| NFR-REL-10 | Containers shall report health | `api` healthcheck `/readyz` every 15 s; datastores have their own; cron containers have none | Partial |
| NFR-REL-11 | Availability target | **Not set.** Single host, no redundancy | — |
| NFR-REL-12 | A config error in a currency or settings lookup shall never break a live read | Currency lookup falls back to paise (commit 2026-12-16) | Implemented |

## 6.3 Capacity and scalability (NFR-CAP)

| Id | Requirement | Value | Status |
|----|-------------|-------|--------|
| NFR-CAP-1 | Concurrent chat runs per worker | `run_max_concurrency` 4; one `recovery` worker deployed | Implemented |
| NFR-CAP-2 | Concurrent bot runs | `BOTS_CONCURRENCY` 2; one run at a time per bot | Implemented |
| NFR-CAP-3 | Bot run volume | Per bot ≤ `max_scheduled_runs_per_day` (default 24; Campaign Execution 350) | Implemented |
| NFR-CAP-4 | Evidence storage shall not grow without bound | Evidence rows kept `ARTIFACT_RETENTION_DAYS` 30; up to ~1M evidence rows a week; daily delete from `recovery`. Freed space is not returned to the OS without `VACUUM FULL` | Implemented (uncommitted) |
| NFR-CAP-5 | Hot-path data kept | `retention_days` 45 in `config/hot_path.yaml` | Implemented |
| NFR-CAP-6 | Tenants | Brand 20 only (B12); every row carries `brand_id` | Constraint |

## 6.4 Security (NFR-SEC)

Controls are described in chapter 20. Requirements:

| Id | Requirement | Status |
|----|-------------|--------|
| NFR-SEC-1 | Every `/v1` route shall require a signed-in session or (without sign-in configured) the API key; public routes are only health, the UI bundle, auth callbacks, webhooks with their own secret, and signed creative links | Implemented |
| NFR-SEC-2 | A person shall see only their own threads, runs, attachments, drafts and memories | Implemented |
| NFR-SEC-3 | When sign-in is on, a person's answers shall be limited to their Dashboard permissions | Implemented (uncommitted) |
| NFR-SEC-4 | Secrets shall come from the environment; model keys shall be stored encrypted and never returned | Implemented |
| NFR-SEC-5 | Model-written code shall run isolated: empty environment, resource limits, import allow-list, no network, no process creation, no files outside its workspace | Implemented |
| NFR-SEC-6 | Uploads shall be type- and size-checked and malware-scanned before use | Implemented |
| NFR-SEC-7 | Outbound email and ad changes shall be approval-bound (FR-EML-2, FR-ACT-4) | Implemented |
| NFR-SEC-8 | Database and cache ports shall not be reachable from the network | Postgres on 127.0.0.1:5434; Redis unpublished in the override | Implemented |
| NFR-SEC-9 | API rate limiting | Built, **off** in the deployment (`RATE_LIMIT_ENABLED=false`) | Partial |
| NFR-SEC-10 | Secret scanning and dependency audit in CI | **Not built** | — |

## 6.5 Privacy and data protection (NFR-PRIV)

| Id | Requirement | Status |
|----|-------------|--------|
| NFR-PRIV-1 | A memory about a user shall be used only after consent | Implemented (database constraint) |
| NFR-PRIV-2 | Users shall delete threads, memories and attachments | Implemented (`DELETE` routes; soft delete for threads) |
| NFR-PRIV-3 | Raw fetched evidence shall be kept 30 days; answers, findings, charts and forecasts are kept | Implemented (uncommitted) |
| NFR-PRIV-4 | Conversation data has no automatic expiry beyond NFR-PRIV-3 | As designed; no policy set |
| NFR-PRIV-5 | Data sent to model providers and to Hindsight Cloud leaves the server under the provider's terms; the owner accepted this (D-242, B13) | Accepted risk |
| NFR-PRIV-6 | Personal data in prompts is not redacted | As designed (20.3) |
| NFR-PRIV-7 | Signed creative links are public until they expire; anyone holding one can view the creative | Accepted (D-267) |

## 6.6 Observability (NFR-OBS)

| Id | Requirement | Mechanism | Status |
|----|-------------|-----------|--------|
| NFR-OBS-1 | Every request and log line shall carry a request id | `RequestIdMiddleware` | Implemented |
| NFR-OBS-2 | Every run shall keep its activity events, trace and stats (LLM calls, tool calls, tokens, cached tokens, time to first token, revisions, retries, errors) | `run_events`, `/v1/missions/{id}/trace`, `LoopResult.stats` | Implemented |
| NFR-OBS-3 | Model calls shall be traced | Langfuse (on); OpenTelemetry optional | Implemented |
| NFR-OBS-4 | Every bot tool call and policy decision shall be on the bot's activity timeline | `bots.activity` | Implemented |
| NFR-OBS-5 | Target monitoring health shall alert | Prometheus rules `AgentMonitoringRunFailed`, `NotRunning`, `CriticalFinding`, `DefinitionChanged` (pushgateway) | Implemented |
| NFR-OBS-6 | API, worker, bots and live-monitor health shall alert | **Not built**: no alert covers them; the Today page shows "live monitor not running" | Partial |

## 6.7 Operability and maintainability (NFR-OPS)

| Id | Requirement | Mechanism | Status |
|----|-------------|-----------|--------|
| NFR-OPS-1 | Behaviour, thresholds, bots, rules, models and contacts shall change without a code deploy | Prompt modules, YAML in `config/`, settings pages, bot settings, live-monitor config API | Implemented |
| NFR-OPS-2 | Schema changes shall be forward-only numbered migrations applied at API start | `migrations/NNN_*.sql`, `seleric-migrate` | Implemented |
| NFR-OPS-3 | Every deploy shall be reversible | Image tags `rollback-<date>-<name>` taken before each deploy (house convention) | Implemented by practice |
| NFR-OPS-4 | Code shall pass lint (ruff), type check (mypy), unit tests and the semantic-literal lint | `make lint typecheck test validate`; `Jenkinsfile.eval` static gates and unit tests | Implemented |
| NFR-OPS-5 | Deployed code shall equal committed code | **Not met**: overlay deploys ship uncommitted work (1.3, 12.12) | Gap (GAP-7) |

## 6.8 Usability and accessibility (NFR-UX)

| Id | Requirement | Status |
|----|-------------|--------|
| NFR-UX-1 | Answers and pages shall use plain words: metric labels, not ids; rupees with Indian grouping; outcomes in words | Implemented |
| NFR-UX-2 | Pages shall work from phone to desktop: activity panel beside the content from 1280 px, below it on narrow screens; 44 px touch targets on coarse pointers | Implemented (bots UI) |
| NFR-UX-3 | Status shall never be shown by colour alone; reduced motion honoured; keyboard focus visible; light and dark themes | Implemented (`docs/office-ui/14_ACCESSIBILITY.md`, `phase7Accessibility.test.tsx`) |
| NFR-UX-4 | A WCAG 2.1 AA audit of the Marketing pages | **Not done** | — |

## 6.9 Compatibility (NFR-CMP)

| Id | Requirement | Value |
|----|-------------|-------|
| NFR-CMP-1 | Python | ≥ 3.11 (images 3.12.12) |
| NFR-CMP-2 | Browser | Evergreen browsers; the UI is React 18 built by Vite |
| NFR-CMP-3 | Model providers | Any OpenAI-compatible chat endpoint, OpenAI, Anthropic, Gemini, OpenRouter, Azure OpenAI |

## 6.10 Cost (NFR-COST)

| Id | Requirement | Status |
|----|-------------|--------|
| NFR-COST-1 | Model spend under the company cap (under $100 a month, D-242) | Not measured in the product (AI-38) |
| NFR-COST-2 | Prompt prefix kept stable for provider caching; trimmed prompt (~11k tokens, from ~13.9k) | Implemented |
| NFR-COST-3 | Bot run volume capped per bot per day | Implemented |
