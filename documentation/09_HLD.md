# 10. High-level design

## 10.1 Purpose and scope

**Purpose.** Let a business user ask a question in plain language and receive a short, correct, evidence-backed answer with the right visual, without the model ever producing a number the data did not. Run the same reasoning as standing bots that watch live marketing data, brief the team, propose changes a person approves, and measure whether they worked.

**In scope**

1. A conversation API: threads, messages, runs, memories, attachments, feedback, search, events (server-sent).
2. Durable, leased execution of runs by a separate worker, with retries, cancellation and recovery.
3. One reasoning loop (PydanticAI) over the Core MCP tools and local analysis tools.
4. Deterministic verification of the figures in each answer, and deterministic choice of the visual.
5. Analytical engines: diagnosis, exploration, composition, forecasting, entity audit, sandboxed Python, reports.
6. Approval-bound email.
7. Business-health snapshots, target monitoring and a live ads monitor, with a notification center.
8. **Bots**: templates, triggers, typed run results, delivery, memory and knowledge.
9. **Ad change proposals** with approval, guardrails and a decision ledger with outcome measurement.
10. The **hot path**: a per-brand real-time store behind the Today and Live data pages.
11. A shadow business planner.
12. The Office web UI (chat, Marketing pages, Office), Settings → Models, Dashboard sign-in, and a voice channel.

**Out of scope:** the data platform, the metric catalogue and the Cube model (Mage AI platform and Agent Core); the ad-platform guardrail policy itself (enforced in Core); writes to systems other than ad platforms and email.

## 10.2 Logical architecture

```mermaid
flowchart TB
  subgraph EDGE[Edge]
    A1[FastAPI app: conversations, office, monitoring, notifications, bots, plan, model settings, auth, emails, voice token]
    A2[ApiSecurityMiddleware: Dashboard session or API key, webhook and signed-link exemptions; RequestIdMiddleware]
    A3[Office UI static files /ui]
  end
  subgraph DUR[Durable execution]
    D1[(runs, run_attempts, submission_outbox)]
    D2[Recovery worker: claim, lease, heartbeat, retry, retention]
    D3[Redis: cancellation flag, event notifier]
  end
  subgraph BRAIN[Reasoning]
    L1[runner.py: context, model chain, persistence]
    L2[loop.py: PydanticAI agent run, deep turn, keep-going pass]
    L3[Core MCP read tools via MCPGateway]
    L4[Local tools: diagnose, break down, forecast, explore, python, chart, table, audit, snapshot, findings, documents, web, reports, email, escalate]
    L5[grounding.py: figure check and correction pass]
    L6[present.py: KPI cards, table, chart]
  end
  subgraph BOTS[Bots and automation]
    B1[bots worker: triggers, watches, contexts, runs]
    B2[proposals: validate_only, approve, read-back]
    B3[decision ledger: 3, 24, 72 h measurement]
    B4[delivery: inbox, notification feed, email with PDF]
    B5[live monitor: rules every 5 min, findings, one-click actions]
    B6[hot refresher and per-brand SQLite]
    B7[shadow planner]
  end
  subgraph STATE[State]
    S1[(Postgres: public, monitor, bots)]
    S2[(MinIO: attachments, creatives)]
    S3[snapshot and models files on the domain_health volume]
    S4[(Hindsight Cloud banks)]
  end
  A1 --> A2
  A1 --> D1
  D2 --> D1
  D2 --> D3
  D2 --> L1 --> L2
  L2 --> L3
  L2 --> L4
  L2 --> L5 --> L6
  B1 --> L1
  B1 --> B2 --> L3
  B2 --> B3
  B1 --> B4
  B5 --> B1
  B6 --> A1
  L1 --> S1
  B1 --> S1
  B5 --> S1
  B7 --> S1
  A1 --> S2
  L1 --> S3
  B1 --> S4
```

## 10.3 Deployment architecture

Services of the compose project `seleric_agent` (`docker-compose.yml` plus a host-local `docker-compose.override.yml`):

| Service | Command / image | Network and ports | Notes |
|---------|-----------------|-------------------|-------|
| `api` | `seleric-migrate && seleric-api`; target `runtime` | host `0.0.0.0:8090` → 8000 | Health `GET /readyz` every 15 s; volumes `domain_health`, `hot_sqlite`, `sandbox` |
| `recovery` | `seleric-recover … --interval 5` | internal | Executes chat runs; `stop_grace_period` 17 min (`RUN_STOP_GRACE_PERIOD`), above the 960 s drain; volumes `domain_health`, `sandbox` |
| `bots-cron` | `python -m seleric_swarm.services.bots.worker` | internal | `stop_grace_period` 30 s; mounts the host report folder (override) |
| `live-monitor-cron` | `python -m seleric_swarm.services.live_monitor.runner --loop` | internal | Image `seleric_agent-live-monitor-cron:latest` |
| `hot-refresher` | `python -m seleric_swarm.services.bots.hot_refresher --loop` | internal | Volume `hot_sqlite`; reaches ClickHouse through `seleric-db-tunnel` |
| `business-state-cron` | loop: `seleric-domain-health`; `forecasting.score --if-due`; sleep 60 | internal | Volumes `domain_health`, `forecast_reports` |
| `monitoring-cron` | loop: `services.monitoring.runner --brand 20`; `services.planning.run --brand 20 --scheduled`; sleep to :05 | internal | Image `seleric_agent-monitoring-cron:latest` (`pull_policy: never`) |
| `voice` | `seleric-voice start`; target `voice-runtime`; profile `voice` | internal | Running |
| `postgres` | `postgres:16` | `127.0.0.1:5434` (override) | No pgvector extension |
| `redis` | `redis:7-alpine` | not published (override) | |
| `minio` | `minio/minio:RELEASE.2025-04-22T22-12-26Z` | internal | Bucket `seleric-attachments` |
| `clamav` | `clamav/clamav:1.4` | internal | |
| `chronos` | `chronos/Dockerfile`, own compose file | `127.0.0.1:8112` | CPU inference |

The API, `recovery` and `bots-cron` also join the networks `laya_default`, `seleric-mcp` and `seleric-mcp_default` (Agent Core's networks).

## 10.4 Quality attributes and mechanisms

| Attribute | Requirement | Mechanism |
|-----------|-------------|-----------|
| Numeric faithfulness | AI-1…AI-6 | `grounding.py` classifies each figure as measured, derived, misbound or unmatched; one corrective pass; residual failures carry a visible note |
| Bounded cost and latency | NFR-PERF-2, 3 | 10 steps, 20 tool calls, 150 s soft per normal turn; deep turn 60 / 50 + 50 scripts / mission timeout − 90 s; `MISSION_TIMEOUT_S` 900 s hard |
| Depth | FR-ANS-13, 14 | `escalate` → deep turn with escalated effort (high deployed); keep-going pass |
| Durability | NFR-REL-1…4 | Run, attempt and outbox rows; lease 60 s, heartbeat 15 s, version fencing; 3 attempts with back-off; drain 960 s |
| Responsiveness | NFR-PERF-4 | Answer streaming; per-model cooldowns; stalled streams redone unstreamed; hot path never calls MCP in a request |
| Safety of actions | FR-EML-2, FR-ACT-1…7 | Email approval bound to a content hash; ad changes filed as proposals, validated by MCP, approved by a named or permitted person, confirmed by read-back |
| Isolation | NFR-SEC-2, 3 | Dashboard sign-in; principal on every route; ownership checks; access scope on answers |
| Observability | NFR-OBS-* | Request ids, activity events, traces, Langfuse, bot activity timeline, admin diagnostics |
| Change without deploy | NFR-OPS-1 | Prompt modules, YAML, settings pages, bot settings, live-monitor config API |

## 10.5 Principal design decisions

| # | Decision | Reason |
|---|----------|--------|
| D1 | One reasoning loop, not a graph of specialist agents | user → model ⇄ tools → answer; fewer hand-offs, lower latency (SLIM_LOOP_PLAN) |
| D2 | Heavy analyses (diagnosis, exploration) are single composite tools that fetch and compute | Passing hundreds of evidence ids through the model corrupted them |
| D3 | Figure verification is deterministic code, not a critic model | Reproducible, no model latency |
| D4 | Visuals are chosen from the result's shape by code | No model call; labels and units agree with the table builder |
| D5 | No metric, dimension, view or brand literal in code | Everything from the live catalogue; lint enforced |
| D6 | The API enqueues; a separate worker executes | Runs survive API restarts; one place controls concurrency and drain |
| D7 | Attempts are leased and fenced by a version | A late worker cannot overwrite a newer attempt |
| D8 | Per-model health cooldown in the fallback chain | Without it a rate-limited model made a 10 s answer take 60–120 s |
| D9 | Email approval bound to the exact content | Any edit voids the approval; at most one hand-off |
| D10 | **A bot run is an ordinary agent mission** with a brief, extra tools and a turn policy | One engine; bots get every chat improvement (B1, D-262) |
| D11 | **Bots propose, people approve**; the model never holds a write tool | B2, D-262; owner 2026-12-15 "propose only" |
| D12 | **Facts code can read are read by code** before a run (plan figures, live state, decisions) and stated by code | The model misquoted live state and summed product-split rows (D-276, 2026-12-12) |
| D13 | **Run contexts are declared** (trigger `plan`, bot `scope`), never branched on bot type | One worker for every template (2026-12-16) |
| D14 | **A bot hands over a typed result** checked in code | Prose parsing broke; decisions must be complete (D-253, 2026-12-15) |
| D15 | **Our attribution everywhere** for marketing outcomes | One basis for monitor, bots and pages (B29) |
| D16 | **Hot path in SQLite per brand**, filled by one writer | The Today page must never wait on MCP or ClickHouse |
| D17 | **Settings that change often live in files on a shared volume** (models, monitoring overrides, live-monitor config) | A save in the UI reaches the next run without a restart |

## 10.6 Deployed configuration snapshot (2026-12-18)

| Setting | Deployed value |
|---------|----------------|
| `APP_ENV` | `production` |
| Persistence / cancellation / event notifier / blob / scanner | `postgres` / `redis` / `redis` / `minio` / `clamav` |
| Run execution | `RUN_LEASE_S` 60, `RUN_HEARTBEAT_S` 15, `RUN_MAX_ATTEMPTS` 3, `RUN_RETRY_DELAY_S` 5, `RUN_DRAIN_TIMEOUT_S` 960 |
| Mission and model timeouts | `MISSION_TIMEOUT_S` 900 (api, recovery), 660 (bots-cron); `AGENT_LLM_TIMEOUT_S` 240; `AGENT_LLM_WAIT_BUDGET_S` 90 |
| Models | Settings → Models file (2.8): main `gpt-6.2-astra` (ChatGPT plan) → `gpt-5-mini` → `gpt-4o-code` → `haiku`; helper `gpt-6.2-sol` → Llama-4-Maverick → `gpt-5-mini`. Server default `AZURE_OPENAI_MODELS = ["gpt-5-mini","gpt-4o-code"]` |
| Reasoning effort | `AGENT_REASONING_EFFORT` low; `AGENT_ESCALATED_EFFORT` **high**; `AGENT_WRITEUP_EFFORT` low |
| Agent switch | `V3_AGENT_ENABLED=true` |
| Authentication | `DASHBOARD_API_URL` set (Dashboard sign-in); `RATE_LIMIT_ENABLED=false` |
| Ads | `ADS_ACTIONS_ENABLED=true`; approver list set; every bot `auto_apply: 0` |
| Bots | `BOTS_ENABLED=true`, `BOTS_TURN_BUDGET_S` 600; `REPORT_PDF_SAVE_DIR` set |
| Planner | `BUSINESS_PLANNER_ENABLED=true` (shadow) |
| Voice | `VOICE_ENABLED=true` |
| Tracing | `LANGFUSE_TRACING=true`, `LANGSMITH_TRACING=false` |
| Business-state refresh in the API process | `BUSINESS_STATE_REFRESH_ENABLED=0` (the cron container owns refreshes) |

Live volumes: 1,385 chat runs (1,372 completed, 10 cancelled, 3 failed), 2,135 threads; one bot (Campaign Execution) with 276 runs.

## 10.7 Known limitations (verified)

1. API rate limiting exists in code but is off (GAP-5).
2. `POST /v1/threads/{id}/messages` accepts only `execution_mode=development`; `POST /v1/missions` accepts only `read_only` mode.
3. Memory vector retrieval is unavailable without pgvector; retrieval is lexical by design.
4. `config/diagnostic_policies.yaml` and `config/experiment_registry.yaml` are read by no Python file in `src/`.
5. The deployed code includes uncommitted work (GAP-7).
6. The open gaps are listed in 8.6.
