# 21. Operations

## 21.1 Start, stop, rebuild

```bash
cd /opt/seleric/Seleric_Agent
docker compose up -d                                   # state services, api, recovery and the cron loops
docker compose --profile voice up -d voice             # voice worker (deployed: running)
docker compose build api                               # then name the services; tag rollback-<date>-<name> first
docker compose up -d --no-deps api recovery bots-cron
docker compose up -d --no-deps business-state-cron monitoring-cron live-monitor-cron hot-refresher
docker compose logs -f api recovery bots-cron
curl -s localhost:8090/readyz
```

Read 12.12 before any rebuild: agent runs execute in `recovery` and `bots-cron`, images bake the working tree, and several deployed images are overlays of uncommitted work (GAP-7).

`seleric-migrate` runs in the API container's command before the server starts and applies `migrations/001…036`. Chronos has its own compose file in `chronos/`.

## 21.2 Health and readiness

`GET /readyz` (alias `/ready`) returns `200` with `ready: true` when every required dependency passes its bounded probe (timeout `READINESS_TIMEOUT_S`, default 2 s). All required checks were `ok` on 2026-11-11; on 2026-12-18 the container reports healthy:

| Check | Backend |
|-------|---------|
| `database`, `store` | postgres |
| `redis` | redis |
| `blob` | minio |
| `scanner` | clamav |
| `queue` | `DurablePollingRunQueue` |
| `provider` | mcp (20 capabilities discovered) |
| `mcp` | the Core MCP server |

The compose healthcheck calls `/readyz` every 15 s (5 s timeout, 5 retries, 25 s start period).

## 21.3 Scheduled jobs

See 12.9. The cron containers log to Docker; their outputs are snapshot files (volume `domain_health`), forecast reports (volume `forecast_reports`), the hot SQLite files (volume `hot_sqlite`), and rows in the Postgres schemas `monitor` and `bots`. Only `api` has a compose healthcheck; a stopped cron loop is noticed on the pages it feeds ("Live monitor is not running", stale Today data) and not by an alert (GAP-4).

## 21.4 Observability

| Signal | Where |
|--------|-------|
| Request ids | `RequestIdMiddleware`; every log line and error carries it |
| Activity events | `run_events` table; `/v1/runs/{id}/events` |
| Mission trace and stats | `GET /v1/missions/{id}/trace`; `LoopResult.stats`: LLM calls, tool calls, duplicate calls, prompt and completion tokens, cached tokens, tool milliseconds, per-step LLM timings, time to first token, revisions, degenerate retries, stream fallbacks, errors |
| Admin diagnostics and replay | `GET /v1/admin/runs/{run_id}/diagnostics`, `POST /v1/admin/runs/{run_id}/replay`, `GET /v1/admin/capabilities` |
| Tracing | Langfuse (enabled), OpenTelemetry (`OTEL_ENABLED`), LangSmith (disabled) |
| Feedback | `message_feedback` table via `/v1/threads/{id}/messages/{mid}/feedback` |
| Monitoring panel | Office UI Ops tab and Monitoring page over `/v1/monitoring/*` |
| Bot activity | Bots page timeline over `bots.activity`; `GET /v1/bots/{id}/runs/{run_id}`; `GET /v1/bots/hot/debug` (Live data page) |
| Alerts | Target-monitoring alerts only (`~/seleric-monitoring/alerts/agent-monitoring-alerts.yml`); none for the agent services (GAP-4) |

## 21.5 Useful queries (read-only)

```sql
-- run outcomes
SELECT status, count(*) FROM runs GROUP BY 1 ORDER BY 2 DESC;
-- attempts currently leased
SELECT run_id, attempt_number, worker_id, lease_expires_at FROM run_attempts WHERE status = 'RUNNING';
-- latest monitoring evaluations
SELECT * FROM monitor.evaluations ORDER BY day DESC LIMIT 20;
-- open findings
SELECT * FROM monitor.findings ORDER BY 1 DESC LIMIT 20;
```

```sql
-- bot runs by outcome, last 30 days
SELECT status, outcome, count(*) FROM bots.runs WHERE created_at > now() - interval '30 days' GROUP BY 1,2 ORDER BY 3 DESC;
-- one run's timeline (tool calls, proposals, delivery)
SELECT at, kind, tool, target, outcome, summary FROM bots.activity WHERE run_id = '<run_id>' ORDER BY at;
-- decisions and their checkpoints
SELECT campaign_name, change, state, taken_by, taken_at, checkpoints FROM bots.decisions ORDER BY updated_at DESC LIMIT 20;
-- open findings
SELECT detector, severity, entity_type, entity_id, summary, opened_at FROM monitor.findings WHERE state = 'open' ORDER BY opened_at DESC;
```

Run these inside `BEGIN READ ONLY; … ROLLBACK;` with `docker exec seleric_agent-postgres-1 psql -U seleric -d seleric_swarm`. On 2026-12-18 the first query of the block above returned COMPLETED 1,372; CANCELLED 10; FAILED 3.

## 21.6 Backup and data lifetime

State lives in Postgres (volume `seleric_postgres`), MinIO (`seleric_minio`), the `domain_health`, `forecast_reports`, `hot_sqlite` and `sandbox` volumes, and Hindsight Cloud (bot memory). The repository defines no backup job for these volumes (GAP-13). Evidence rows are deleted after 30 days, sandbox workspaces 30 days after last use, hot-path rows after 45 days (7.4). Conversations have no automatic expiry; deletion happens through the API (`DELETE /v1/threads/{id}`, `DELETE /v1/memories/{id}`, `DELETE /v1/attachments/{id}`).

## 21.7 Troubleshooting

See the table in 12.14. Additional checks:

| Symptom | Check |
|---------|-------|
| `/readyz` returns 503 | The body names the failing check; `provider`/`mcp` failures usually mean `SELERIC_MCP_URL`/`SELERIC_MCP_TOKEN` or Agent Core's host allow-list (an in-network URL is refused with HTTP 421; use the public `https://mcp.seleric.com/mcp`) |
| Streaming answers stall | `agent.stream_fallbacks` in stats; the loop redoes the turn unstreamed after a stalled stream |
| Model errors under load | Per-model cooldowns in `MODEL_HEALTH`; the chain in Settings → Models (13.9); `AGENT_LLM_WAIT_BUDGET_S` |
| Many cancelled runs | Users cancelling, or the UI re-submitting; `run.cancelled` events carry the actor |
