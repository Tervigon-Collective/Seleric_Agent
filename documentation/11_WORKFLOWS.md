# 12. Workflows

## 12.1 Run lifecycle

```mermaid
stateDiagram-v2
  [*] --> QUEUED: submit message (attempt 1 RETRYABLE)
  QUEUED --> RUNNING: worker claims attempt
  RUNNING --> COMPLETED: loop finished, result persisted
  RUNNING --> QUEUED: attempt failed or lease expired, attempts remain (back-off)
  RUNNING --> FAILED: attempts exhausted
  QUEUED --> CANCELLED: cancel
  RUNNING --> CANCELLED: cancel
  COMPLETED --> [*]
  FAILED --> [*]
  CANCELLED --> [*]
```

Enumerations (`conversations/contracts.py`): `RunStatus` = QUEUED, RUNNING, WAITING, COMPLETED, FAILED, CANCELLED. `RunAttemptStatus` = RUNNING, RETRYABLE, COMPLETED, FAILED, CANCELLED.

## 12.2 Submission

1. `POST /v1/threads/{thread_id}/messages` (HTTP 202).
2. Checks in order: thread owned by the caller and `ACTIVE` (409 otherwise); `execution_mode` is `development` (400); optional `parent_message_id` belongs to the thread (422); at least one non-empty `TEXT` part (400); each attachment belongs to the thread, is `READY` and `CLEAN`, and is not yet linked (409/422); the requested date axis in `scope` is valid (422).
3. The context bundle (history, memories, summary) is built and a mission row is seeded as running (503 if it cannot be persisted).
4. One database transaction creates the run (`max_attempts` from settings), attempt 1 as `RETRYABLE`, the user message, an assistant placeholder message with an `AGENT_STATUS` part "Working…", the attachment links, the run metadata (`context_bundle`, `submission` with query, time zone, `as_of`, date axis, request id, execution mode, placeholder id), memory usage records, the thread title (first 80 characters of the query when the title is empty or "Untitled conversation"), and a `submission_outbox` row.
5. Memory candidates are extracted, the `run.queued` event is emitted, and the run is dispatched: the durable queue sends a Postgres `NOTIFY` so a listening worker starts immediately; polling remains the fallback.

## 12.3 Claim, lease, heartbeat, retry

```mermaid
sequenceDiagram
  participant W as Recovery worker
  participant DB as Postgres
  participant X as Executor (runner)
  loop every --interval seconds, or on NOTIFY
    W->>DB: SELECT runnable attempt FOR UPDATE SKIP LOCKED (RETRYABLE, or lease expired), set worker_id, lease_expires_at = now + RUN_LEASE_S, version + 1
    W->>X: execute run in a free slot (up to run_max_concurrency)
    loop every RUN_HEARTBEAT_S
      W->>DB: heartbeat: extend lease only if lease_expires_at > now and version matches
    end
    alt success
      X->>DB: mark attempt and run COMPLETED, emit terminal event
    else retryable error
      W->>DB: transition_failed_attempt: next attempt RETRYABLE after delay
    end
  end
  Note over W,DB: recover_expired() turns RUNNING attempts with an expired lease into retryable or failed
```

- Retry delay: `RUN_RETRY_DELAY_S × 2^(attempt-1)` plus uniform jitter up to `RUN_RETRY_JITTER_S`.
- A cancelled run's expired attempt is moved to `CANCELLED` instead of being retried.
- Concurrency: `run_max_concurrency` (4) missions per worker. Before 2026-10-07 each poll waited for its whole batch; dispatch now claims as many runnable attempts as there are free slots without waiting for running ones.
- Shutdown: on SIGTERM the worker stops claiming and lets running missions finish for up to `RUN_DRAIN_TIMEOUT_S` (default 480 s; deployed 960 s since a mission may take 900 s); the container's `stop_grace_period` is 17 minutes (`RUN_STOP_GRACE_PERIOD`).
- The terminal event is emitted only after the compare-and-set of the terminal state succeeds; every state change is fenced by the attempt `version`.

## 12.4 Cancellation

1. `POST /v1/runs/{run_id}/cancel` records the cancellation (`runs.cancel` with a terminal `run.cancelled` event; 409 if the run is not cancellable) and replaces a pending "Working…" placeholder with "Run cancelled.".
2. The cancellation flag for the run's mission id is set (`cancellation.request(run.mission_id)`; Redis when `CANCELLATION_BACKEND=redis`, deployed).
3. The loop checks the flag before every model request (`PrepareTools.prepare` raises `MissionCancelledError`) and local tools accept an `is_cancelled` callable.
4. The legacy mission route `POST /v1/missions/{id}/cancel` marks a running mission cancelled (best effort).

## 12.5 Streaming progress to clients

`GET /v1/runs/{id}/events` returns stored activity events; `GET /v1/runs/{id}/events/stream` (and `/v1/threads/{id}/events/stream`) serve the same as server-sent events. A Redis notifier wakes streaming readers when new events are appended (`EVENT_NOTIFIER_BACKEND=redis`). Event types seen in the code include `run.queued`, `agent.stage`, `agent.revising` (with reason `grounding` or `degenerate`), tool progress events, answer-token events from `AnswerStream`, `run.cancelled` and terminal events. Events carry a visibility (`USER`, `ADMIN`, `INTERNAL`).

## 12.6 One turn inside the loop

```mermaid
flowchart TD
  S[run_turn] --> B[Create Agent: model chain, instructions, tools = MCP tools + local tools, PrepareTools]
  B --> R1[run question with history, streaming on]
  R1 --> D{degenerate output?}
  D -- yes --> R2[one retry: redo only the last step if tools already ran, else whole turn]
  D -- no --> DP
  R2 --> DP{deep turn and budget left?}
  DP -- yes --> KG[keep-going pass: trace causes, add actions, or KEEP]
  KG --> G[grounding check of the figures]
  DP -- no --> G
  UL[UsageLimitExceeded] --> LIM[Answer: ran out of working budget, narrow the question]
  R1 -. budget .-> UL
  G --> I{issues and AGENT_VERIFY_NUMBERS?}
  I -- yes --> C[one corrective run with the exact problems]
  I -- no --> F
  C --> K{rewrite lost verified content?}
  K -- yes --> F[keep draft]
  K -- no --> F2[take rewrite]
  F --> U[append unverified note if issues remain]
  F2 --> U
  U --> T[replace metric ids, round decimals, Indian digit grouping]
  T --> P[present.attach: KPI cards, table, chart]
  P --> O[LoopResult: status completed, partial or failed]
```

A turn becomes **deep** when the model calls `escalate` or any `run_python`, or when the caller's `TurnPolicy.deep` is set (bot standing runs). A deep turn's soft limits rise to `AGENT_DEEP_MAX_STEPS` (60), `AGENT_DEEP_MAX_TOOL_CALLS` (50) plus `max_python_calls` (50), and mission timeout − 90 s; its completion cap is `AGENT_DEEP_MAX_TOKENS` (8,000) and the write-up effort drop does not apply.

Budgets: the PydanticAI `UsageLimits` are `request_limit = AGENT_MAX_STEPS + 6` and `tool_calls_limit = AGENT_MAX_TOOL_CALLS + 8` (hard backstops); the soft budget (`_Budget`) withdraws the tools and tells the model to answer from the evidence once steps, tool calls or `AGENT_TURN_BUDGET_S` are spent.

## 12.7 Email approval

1. The model calls `draft_mom_email` or `draft_ad_hoc_email`; recipients are an explicit well-formed address or a name in `config/email_contacts.yaml` (otherwise the agent asks); `EMAIL_ALLOWED_DOMAINS` (default `seleric.ai`) restricts free addresses.
2. A preview record is stored in the shared record store; the UI renders an `APPROVAL` card.
3. The user approves through the card (`POST /v1/emails/{id}/approve`) or by spoken or typed approval via `send_email`. `send_email` refuses a version the user has not seen (produced by the same run), a stale version, another user's draft, and a cancelled run.
4. `send` marks the record `SENDING` before awaiting the transport; retries return the current record; a definite refusal (`FAILED`) may be retried with the same approval; an unknown outcome (timeout) is never retried automatically; `SUBMITTED` means the provider accepted the message, not that it was delivered.

## 12.8 Voice session

1. The browser calls `POST /v1/voice/token`; the API mints a LiveKit JWT scoped to one room derived from a thread the caller owns, with the principal as participant metadata.
2. The `seleric-voice` worker joins the room. Its conversational voice model is instructed (in `voice/worker.py`) to answer small talk itself and to call the tool `ask_seleric` with the user's complete question for anything analytical, then speak the result; email requests also go through `ask_seleric`, and spoken confirmation words ("send", "yes", "go ahead") trigger approval of an already shown draft.
3. `voice/projection.py` gives the voice model a short projection (last turns, durable preferences), never tool payloads or evidence.
4. `SpeechQueue` plays one utterance at a time: answers keep their order, status chatter is dropped when something is speaking, and the user can talk over speech, which drops the rest and everything queued.
5. The worker is a client of the same conversation API (`SELERIC_API_URL`), including `POST /v1/runs/{id}/cancel`.

The module docstring of `voice/worker.py` still describes "Phase 0: echo only"; the code and prompts it contains implement the conversational agent.

## 12.9 Scheduled jobs

| Job | Container | Cadence | Output |
|-----|-----------|---------|--------|
| Bot scheduler, watches, decision checkpoints | `bots-cron` | tick every `BOTS_TICK_S` (15 s); cron triggers by their own time zone | Bot runs, `bots.activity`, decisions, emails |
| Live ads monitor | `live-monitor-cron` | every 5 min; rules on 5 min, hourly or daily cadence; nightly baselines and guardrails | `monitor` live findings, events, narration |
| Hot-path refresh | `hot-refresher` | every 60 s; bot working pack every 300 s | Per-brand SQLite |
| Domain-health scheduler | `business-state-cron` | loop of 60 s; the scheduler decides what is due | JSON snapshots in the `domain_health` volume |
| Forecast scoring | `business-state-cron` | `--if-due`, once a day | Reports in the `forecast_reports` volume |
| Target monitoring | `monitoring-cron` | hourly, about 5 min past the hour | `monitor.evaluations`, `findings`, `finding_events`; pushgateway metrics |
| Shadow planner | `monitoring-cron` | after each monitoring run, when `BUSINESS_PLANNER_ENABLED=true` | Plans in `monitor` |
| Evidence retention | `recovery` | daily | Deletes evidence rows older than 30 days |
| Campaign Execution brief (bot data, not code) | `bots-cron` | `0 9 * * *` plan; `30 10-23 * * *` update | PDF + email |
| Catalogue → Qdrant sync | manual (`scripts/sync_catalogue_to_qdrant.py`) | | Optional vector index |
| Business-state backfill | manual (`scripts/backfill_business_state.py`) | | |

## 12.10 Ad change approval

```mermaid
sequenceDiagram
  participant B as Bot run
  participant P as proposals.py
  participant M as Core MCP
  participant DB as bots and monitor tables
  participant U as Approver (Today Decide, Bots inbox)
  participant Meta as Meta Ads
  B->>P: propose_ad_change(calls, summary, reason)
  P->>P: tenant limits: step 20 %, raise 10 %, floor, 3 h gap, owned by another Pilot?
  P->>M: each call with validate_only (brand allow-list, write targets, caps, live state)
  M-->>P: valid or refused with reason
  P->>DB: proposal filed (expires end of IST day), decision opened
  alt auto_apply on and every step allowed and data fresh
    P->>M: apply
  else default (auto_apply 0)
    U->>P: approve (signed-in person with ads permission, or a name from ADS_APPROVERS)
    P->>M: run the calls in order, MCP confirmation token kept server-side
  end
  M->>Meta: change
  P->>M: read back live value
  P->>DB: done only if success and read-back match, decision taken, activity recorded
```

A live-monitor finding's one-click action follows the same preview → approve path (`services/live_monitor/actions.py`): preview builds the exact calls and lets MCP check them with `validate_only`; Approve runs them.

## 12.11 Creating and configuring a bot

1. `POST /v1/bots` from a template (`GET /v1/bots/templates`). A Campaign Pilot needs `scope = {campaigns: {id: name}, max_daily_budget}`; the store refuses a Pilot without one, and a campaign another enabled Pilot owns.
2. Triggers: `POST /v1/bots/{id}/triggers` with kind `cron` (cron + time zone + task + title + email), `signal` (detector prefix, severities), `watch` (a live read and the fields to watch) or `webhook` (a secret is generated). `POST …/triggers/{tid}/run` runs one now (a run-now with no message enqueues as `cron` and emails).
3. Skills: add from the library (`POST /v1/bots/{id}/skills/library/{key}`); edit to take a bot's own copy; "Update to the ready-made version" restores the library text.
4. Knowledge: upload documents (`POST /v1/bots/{id}/knowledge`) to the bot's bank or the brand's shared bank.
5. Limits: `PATCH /v1/bots/{id}` with `limits` (`max_scheduled_runs_per_day`, `max_tool_calls`, `max_pending_proposals`, `auto_apply`).
6. From chat with the bot: "every Monday 9:00 email me …" calls `save_schedule`; the bot says what it changed.

## 12.12 Deployment

There is no CI/CD pipeline that deploys this repository: `Jenkinsfile.eval` runs static gates and unit tests only. The compose project is built and started on the host.

```bash
cd /opt/seleric/Seleric_Agent
docker compose build api
docker compose up -d api recovery bots-cron business-state-cron monitoring-cron live-monitor-cron hot-refresher   # voice: --profile voice
```

Rules that follow from how the images are built:

1. **Agent runs execute in `recovery` (chat) and `bots-cron` (bots), not in `api`.** After an agent change, rebuild and restart `api`, `recovery` and `bots-cron` together, then check the symbol in the container that runs it (`docker exec seleric_agent-recovery-1 grep -c <symbol> /app/.venv/lib/python3.12/site-packages/seleric_swarm/…`).
2. **Images bake the working tree**, uncommitted edits included (there is no source mount). When the checkout holds someone else's uncommitted work, compare the dirty files per container (md5 against HEAD and the working tree), rebuild containers that already carry that work from the main tree, and build the others from a clean worktree (`git worktree add --detach <dir> HEAD`, `.env` linked, `docker compose -p seleric_agent --project-directory <dir> -f <dir>/docker-compose.yml build <svc>`), then `up -d --no-build` from the main folder.
3. **Overlay deploys.** When a rebuild would take away live work, the house practice is an overlay image `FROM` the running service image with only the changed files copied in, checked by diff against the live files. This is why deployed code can differ from git (GAP-7).
4. **Rollback tags.** Tag the running images `rollback-<date>-<name>` before every deploy.
5. `monitoring-cron`, `live-monitor-cron` and `hot-refresher` reuse images by tag (`pull_policy: never`); rebuild or retag them before recreating.
6. `seleric-migrate` runs at API start and applies pending SQL migrations.
7. A `compose up` of one service can recreate others from older images (incident 2026-12-09, D-284). Name the services and use `--no-deps` where you can.

## 12.13 Evaluation

`make eval` runs `eval/regress/run_regression.py eval/regress/test_agent6.json eval/regress/results/latest 1`. Larger sets: `regression.json` (82 questions), `replay11.json` (11), `analysis.json`, `dip_ads.json`: a fixed question set replayed against the deployed API on port 8090, with numbers cross-checked in ClickHouse. Run only the questions relevant to a change. Static gates: `make lint`, `make typecheck`, `make test`, `make validate`, `make office-ui-test`.

## 12.14 Troubleshooting

| Symptom | Likely cause | Check |
|---------|--------------|-------|
| `202` returned, nothing happens | Recovery worker not running or cannot claim | `docker compose ps recovery`; `runs` and `run_attempts` rows |
| Run stuck `RUNNING` | Lease not expired yet, or worker lost | `run_attempts.lease_expires_at`; `recover_expired` runs in the worker |
| Answer says data could not be fetched | MCP unreachable or token wrong | `/readyz` checks `provider` and `mcp` |
| Failed run with a generic message | Provider error classified by `_user_facing_agent_failure` | Mission `failure_detail` (exception types and HTTP status codes only) and `GET /v1/admin/runs/{id}/diagnostics` |
| "unverified" note on an answer | Figures not found in tool results | Run trace; usually a derived figure computed without `run_python` |
| Upload never becomes READY | Scan not completed | ClamAV container; `attachments.scan_status` |
| No forecast | Policy gate, too little history, Chronos down | Reason codes in the forecast artifact; `CHRONOS_BASE_URL` |
| Monitoring panel empty | `monitoring-cron` not running or `monitor` schema not migrated | Cron logs; migrations 016–018 |
| Bot never runs | `BOTS_ENABLED`, bot disabled, trigger paused, over `max_scheduled_runs_per_day`, or a run already queued (merged) | `bots.triggers.next_run_at`, `bots.runs` status and `merged`; `docker logs seleric_agent-bots-cron-1` |
| Bot run `unverified` | The bot did not hand over `submit_run_result` after retries, or could not read its data | The run's activity timeline |
| Every bot run fails with 0 tool calls | Main model rejects a parameter or a key is wrong (D-259) | Settings → Models; `docker logs`; `llm/service.py` cooldowns |
| Proposal refused | Tenant limit, owned by another Pilot, or MCP guardrail | The refusal text names the rule |
| Today shows stale data | `hot-refresher` down or ClickHouse tunnel down | `docker logs seleric_agent-hot-refresher-1`; `seleric-db-tunnel` |
| "Live monitor is not running" on Today | `live-monitor-cron` down | `docker logs seleric_agent-live-monitor-cron-1` |
| 401 with the API key | Dashboard sign-in is configured; the key no longer authenticates | Sign in, or read-only `psql` for checks |
