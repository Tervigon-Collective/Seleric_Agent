# 7. Data and interface requirements

## 7.1 Data sources

| Id | Source | What the product reads | Path | Freshness |
|----|--------|------------------------|------|-----------|
| DR-SRC-1 | **Seleric Agent Core catalogue** | Metrics, dimensions, views, compositions, ontology, objectives, server instructions | MCP `catalogue_*`, `catalogue_get_objectives` | Live; cached per process, `tools/list` cached 1 h |
| DR-SRC-2 | **Cube semantic layer** (through Core) | Governed numbers: commerce, P&L, attribution, paid media, web analytics, product, customer, operations, finance | MCP `metrics_query`, `metrics_drilldown`, `build_dataset_query`, `insights_explain` | Orders 40–60 min behind, worst case ~95 min (D-270); hourly completeness from `data_coverage` (D-271) |
| DR-SRC-3 | **Live ad platforms** (through Core) | Meta campaigns, ad sets, ads, live insights; budgets in minor units | MCP `meta_*` read tools (and `google_*`, no production grant) | Live API |
| DR-SRC-4 | **ClickHouse live layer** | `serve.live_orders`, live funnel, Meta and Google hourly | Hot-path refresher only (`hot_attribution.py`, `HOT_CH_*`) | Minutes; live tables keep about 3 days |
| DR-SRC-5 | **Shopify order webhook** | Order events for the hot path | `POST /hooks/hot/shopify` (shared secret `HOT_SHOPIFY_WEBHOOK_SECRET`) | Seconds |
| DR-SRC-6 | **Hindsight Cloud** | Bot memory banks, brand documents (SOPs), bot knowledge | `services/bots/hindsight.py`, `hindsight_api_url` | On write |
| DR-SRC-7 | **Seleric Dashboard API** | Sign-in, the user's profile and page permissions | `DASHBOARD_API_URL` (`api/dashboard_auth.py`) | Per request, session cache 15 s |
| DR-SRC-8 | **Hand-entered planning figures** | Cash, stock, dispatch limits with the date they were true | `POST /v1/monitoring/plan/inputs` | As entered; out of date = unknown |
| DR-SRC-9 | **User uploads** | Files and creatives | MinIO `seleric-attachments` | On upload |

## 7.2 Data contracts

| Id | Requirement |
|----|-------------|
| DR-CON-1 | The product shall hold no metric definitions. Every metric id, label, unit, aggregation, composition and `direction_bad` comes from the catalogue snapshot. Code may not contain metric, dimension, view or brand literals (`scripts/semantic_literal_allowlist.txt` lists the few exceptions) |
| DR-CON-2 | Default date axis is **order date**. Event date (books/P&L) on request (D-282) |
| DR-CON-3 | Business P&L ids are the plain names (`net_sales`, `net_profit`, …); the old `ssot_*` ids are aliases (D-254, D-266) |
| DR-CON-4 | Marketing outcomes (orders, sales, CPA, ROAS) come from Seleric's Shopify attribution (`ad_pnl`), never Meta-reported purchases (B28, B29) |
| DR-CON-5 | Money from ad platforms arrives in minor units and is converted by the account's currency (`live_rows.minor_per_major`); a lookup failure keeps minor units, never breaks the read |
| DR-CON-6 | A live ad-platform envelope becomes a query result (`query_id`, `columns`, `rows`, provenance) so grounding, charts and Python treat it like any other result (`agent/live_rows.py`) |
| DR-CON-7 | Artifacts follow the frozen payload schemas (`agent/artifacts.py`, `docs/refactor/CONTRACTS.md` §3): `EvidenceArtifact`, `Finding`, `CausalArtifact`, `PredictionArtifact`, `ForecastArtifact` |
| DR-CON-8 | A bot run result follows the typed `RunResult` schema (`services/bots/report.py`) |
| DR-CON-9 | Message parts follow the conversation contracts (`conversations/contracts.py`); `seleric-conversation-schema` emits the schema |
| DR-CON-10 | Times are stored in UTC; the business day is the IST calendar day |

## 7.3 Data quality rules

| Id | Rule | Where |
|----|------|-------|
| DR-DQ-1 | A window that includes the still-open day is flagged partial | `flag_partial` |
| DR-DQ-2 | An hour is complete only once every source has passed its end plus a settle time (commerce 0, paid media 60, web sessions 30 min) | Core `hourly_coverage.yaml`, `build_dataset_query` |
| DR-DQ-3 | A checkpoint decision at hour H uses settled data through H:00 | D-287, `plan.settled_pending` |
| DR-DQ-4 | Orders not yet arrived for recent hours show as pending, not zero | D-268 |
| DR-DQ-5 | Days with bulk returns or a spend collapse are set aside by the trust gate; known periods explain a breach | `config/monitoring.yaml`, `monitor.known_periods` |
| DR-DQ-6 | Known data incidents are masked in forecasting | `config/data_incidents.yaml` |
| DR-DQ-7 | A row-limit cut or an evidence cut is flagged on the payload, never silent | `flag_row_limit`, `_flag_evidence_cut` |
| DR-DQ-8 | A live-monitor structure read older than 15 min against its performance read freezes performance rules | D-290 |
| DR-DQ-9 | A data source older than `max_data_age_minutes` blocks auto-apply | `proposals.py`, `plan.stale_sources` |

## 7.4 Retention and deletion

| Data | Kept | Deleted by |
|------|------|-----------|
| Raw evidence rows (`v3_artifacts` type `evidence`, `evidence_artifacts`) | 30 days (`ARTIFACT_RETENTION_DAYS`; 0 disables) | Daily job in `recovery` (`persistence/retention.py`) |
| Answers, messages, findings, charts, forecasts, decisions, bot runs | No expiry | API deletes (threads, memories, attachments, bots) |
| Hot-path SQLite | 45 days | Refresher |
| Sandbox workspaces (`.data/sandbox/thread-<id>`, volume `sandbox`) | 30 days after last use (`WORKDIR_KEEP_S`; each use resets the clock) | Pruned when any workspace is opened (`toolsets/sandbox.py`) |
| Attachments (MinIO) | Until deleted | `DELETE /v1/attachments/{id}` |
| Hindsight banks | Until deleted | `DELETE /v1/bots/{id}/memory/{doc}`, `/knowledge/{doc}` |
| Domain-health snapshots, forecast reports | No expiry (volumes) | — |

## 7.5 External interfaces

| Id | Interface | Direction | Protocol and auth | Failure behaviour |
|----|-----------|-----------|-------------------|-------------------|
| IF-1 | Seleric Agent Core | Out | MCP streamable HTTP, `SELERIC_MCP_URL`, bearer `SELERIC_MCP_TOKEN` (the public `https://mcp.seleric.com/mcp`; in-network URLs get 421) | Tool error returned to the model; `/readyz` reports it |
| IF-2 | Model providers | Out | OpenAI-compatible HTTPS; Azure, OpenAI, ChatGPT plan, Anthropic (Claude Code OAuth), Gemini, OpenRouter | Fallback chain, cooldowns |
| IF-3 | Microsoft Graph | Out | OAuth client credentials; MIME `sendMail` from the configured mailbox | Email reported failed or not set up |
| IF-4 | LiveKit | Both | JWT per room; voice worker grant | Voice only |
| IF-5 | Chronos-2 | Out | HTTP `CHRONOS_BASE_URL` (`seleric_agent-chronos-1:8112`) | Ladder falls back to ETS |
| IF-6 | Hindsight Cloud | Out | HTTPS, API key | Bot runs continue without recall |
| IF-7 | Dashboard API | Out | HTTPS; login, refresh, `/me`; tokens in httpOnly cookies `sa_access`, `sa_refresh` | Sign-in fails; no fallback to the shared key |
| IF-8 | ClickHouse | Out | HTTP 8123 through the DB tunnel (`SELERIC_CH_*`) | Hot path serves its last data, marked stale after 300 s |
| IF-9 | Shopify webhook | In | `POST /hooks/hot/shopify` with the shared secret in header `x-hot-secret` (constant-time compare) | 404 without a configured or matching secret |
| IF-10 | Bot webhooks | In | `POST /hooks/bots/{trigger_id}` with the per-trigger secret in header `x-bot-secret` | Unknown trigger, paused bot and wrong secret all answer 404, so the URL reveals nothing |
| IF-11 | Meta (creatives) | In | `GET/HEAD /public/creatives/{exp}/{sig}/{key}`, signed and expiring | Refused after expiry |
| IF-12 | Web search | Out | LangSearch API (key), else DuckDuckGo | Tool returns no results |
| IF-13 | Pushgateway / Prometheus | Out | Target-monitoring run metrics | Alerts fire on absence |
| IF-14 | ChatGPT sign-in callback | In | `GET /auth/callback` with the OAuth state | Login fails |

## 7.6 HTTP interface

The full route list is chapter 17 (151 routes). Interface rules:

| Id | Rule |
|----|------|
| IF-API-1 | Long work returns `202` and a run id; progress comes from events (SSE) |
| IF-API-2 | Errors use HTTP status: 400 bad input, 401 unauthenticated, 403 forbidden, 404 not found or not owned, 409 conflict (state or optimistic version), 422 invalid reference, 429 rate limited, 503 dependency down |
| IF-API-3 | Configuration documents (monitoring config, live-monitor config, bot settings) use optimistic versions and return 409 on a stale save |
| IF-API-4 | Webhooks and signed links authenticate themselves; every other non-public route needs a session or key |

## 7.7 User interface inventory

| Page | Route (`?…` in `/ui`) | Requirements |
|------|----------------------|--------------|
| New chat / thread | default, `?thread=` | FR-CNV-*, FR-ANS-*, FR-VIS-* |
| Search | Ctrl/Cmd-K | FR-CNV-6 |
| Today | `?ops=dashboard` | FR-MKT-1, FR-MKT-2, FR-DEC-6 |
| Campaigns | `?ops=campaigns`, `?campaign=`, `?launch` | FR-MKT-3, FR-ACT-10 |
| Bots | `?ops=bots`, `?bot=`, `?run=`, `?settings=` | FR-BOT-* |
| Schedules | `?ops=schedules` | FR-BOT-2, FR-EML-4 |
| Live data | `?ops=live` | FR-MKT-5 |
| Notification center | panel | FR-MON-11…13 |
| Office | `?office=1` | FR-CNV-10 |
| Settings → Models | menu | FR-ADM-1…4 |
| Diagnostics (admin) | menu | FR-CNV-9 |
| Sign-in | before the app when Dashboard login is on | FR-ADM-5 |

Old links (`?notifications=1`, `?bots`, `?ops=monitoring`) still open the page that replaced them (D-278).
