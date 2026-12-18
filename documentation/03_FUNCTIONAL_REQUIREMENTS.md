# 4. Functional requirements (SRS)

## 4.1 How to read this chapter

Each requirement has an id, a "shall" statement, a priority, a status on 2026-12-18, its source and the code that meets it.

- **Priority**: **M** must (the product fails without it), **S** should, **C** could.
- **Status**: *Implemented*, *Implemented (uncommitted)*, *Partial*, *Not built*, *Superseded* (1.4).
- **Source**: a decision (D-nnn, B-nn from `plans/BOTS.md`), an ADR, the charter, or "owner <date>" for decisions recorded in the work log.
- Tests for each requirement are in chapter 8.

## 4.2 Conversation (FR-CNV)

| Id | Requirement | Pri | Status | Source | Evidence |
|----|-------------|-----|--------|--------|----------|
| FR-CNV-1 | The system shall keep conversations as threads owned by one user in one workspace, with messages made of typed parts (`TEXT`, `TABLE`, `CHART`, `KPI_GRID`, `SOURCE`, `WARNING`, `APPROVAL`, `AGENT_STATUS`, …) | M | Implemented | Charter | `conversations/contracts.py`, `api/conversations.py` |
| FR-CNV-2 | Submitting a message shall return `202` with a run id at once, and the answer shall be produced by a separate worker | M | Implemented | ADR-005 | `POST /v1/threads/{id}/messages`, `recovery.py` |
| FR-CNV-3 | The client shall see progress while a run works: stages, tool steps, answer tokens, terminal event | M | Implemented | SLIM_LOOP_PLAN | `GET /v1/runs/{id}/events/stream`, `agent/progress.py` |
| FR-CNV-4 | A user shall be able to cancel a running answer; the loop shall stop before its next model request | M | Implemented | — | `POST /v1/runs/{id}/cancel`, `cancellation.py` |
| FR-CNV-5 | A new thread shall take its title from the first 80 characters of the first question | C | Implemented | — | submission transaction (12.2) |
| FR-CNV-6 | Users shall search their threads and messages | S | Implemented | Phase 7 | `GET /v1/search` (lexical, `tsvector`) |
| FR-CNV-7 | Users shall rate an answer up or down with a comment | S | Implemented | — | `/v1/threads/{id}/messages/{mid}/feedback` |
| FR-CNV-8 | The system should offer a rewritten, clearer question before it is sent | C | Implemented | — | `POST /v1/query/enhance` (helper model) |
| FR-CNV-9 | Admins shall see a run's diagnostics and replay metadata | S | Implemented | Phase 7 | `/v1/admin/runs/{id}/diagnostics`, `/replay` |
| FR-CNV-10 | The Office view shall list past missions with their timeline and snapshot | C | Implemented | — | `/v1/office/missions*` |

## 4.3 Answering and analysis (FR-ANS)

| Id | Requirement | Pri | Status | Source | Evidence |
|----|-------------|-----|--------|--------|----------|
| FR-ANS-1 | The agent shall answer one turn with one tool-calling loop over the Core MCP read tools and local helpers | M | Implemented | ADR-005, SLIM_LOOP_PLAN | `agent/loop.py::run_turn` |
| FR-ANS-2 | The agent shall read metric and dimension definitions from the live catalogue at run time, never from code | M | Implemented | D-247, rule 22.3 | `services/catalogue_bootstrap.py`, `scripts/lint_semantic_literals.py` |
| FR-ANS-3 | The agent shall answer on the order-date basis unless the user or the scope asks for another date axis | M | Implemented | D-282 | `scope_date_axis`, Core `default_date_axis` |
| FR-ANS-4 | The agent shall use the thread's history, its summary, consented memories and the figures of earlier turns | M | Implemented | — | `agent/runner.py` (11.2) |
| FR-ANS-5 | The agent shall say when a window includes the still-open day or a row limit cut the result | M | Implemented | — | `flag_partial`, `flag_row_limit` in `agent/mcp_toolset.py` |
| FR-ANS-6 | Every figure in an answer shall be checked in code against the turn's tool results (AI-1…AI-4) | M | Implemented (uncommitted changes) | ADR-003 | `agent/grounding.py` |
| FR-ANS-7 | The answer shall name metrics by their catalogue labels and use Indian digit grouping | S | Implemented | — | `agent/answer_text.py` |
| FR-ANS-8 | The agent shall answer "how's the business?" from the latest health snapshot when it is fresh, otherwise by querying | S | Implemented | — | `business_snapshot`, `POST /v1/business-state` |
| FR-ANS-9 | For "why did X change?" the agent shall run the four-layer diagnosis (event, decomposition, localisation, drivers) | M | Implemented | D-247 | `diagnose_metric_change` (14.1) |
| FR-ANS-10 | The agent shall break a P&L metric into its catalogue composition and reconcile it on one basis | S | Implemented | — | `break_down_metric` (14.3) |
| FR-ANS-11 | The agent shall forecast only through the forecast pipeline and refuse with reason codes when gates fail | M | Implemented | Forecasting plan | `forecast_metrics` (14.4) |
| FR-ANS-12 | The agent shall run model-written Python over fetched rows in a sandbox (50 scripts per turn, one workspace per thread, a work log read back each turn) | S | Implemented (uncommitted) | Owner 2026-12-17 | `toolsets/sandbox.py`, `agent/dependencies.py` |
| FR-ANS-13 | The agent shall be able to raise its own reasoning effort (`escalate`), which turns the turn into a deep turn with larger budgets | S | Implemented (uncommitted) | Owner 2026-12-17 | `agent/model.py`, `agent/loop.py` |
| FR-ANS-14 | On a deep turn the agent shall make one keep-going pass over its draft: trace each material change to its cause and end in an action with the money at stake, or reply KEEP | S | Implemented (uncommitted) | Owner 2026-12-17 | `DEEPEN_NOTICE` in `agent/loop.py` |
| FR-ANS-15 | The agent shall find statistically unusual patterns on request ("anything unusual?") | S | Implemented | — | `explore_data` (14.2) |
| FR-ANS-16 | The agent shall audit entities (spend without orders, return on spend, best and worst with enough orders) in code | S | Implemented | — | `audit_entities`, `toolsets/entity_audit.py` |
| FR-ANS-17 | The agent may search the public web for outside context (news, outages, holidays), never for figures | C | Implemented | — | `web_search` (LangSearch, else DuckDuckGo) |
| FR-ANS-18 | The agent shall read the brand's documents (SOPs, playbooks) when a question needs them | S | Implemented | D-260 | `search_brand_documents` (Hindsight, the deployment's brand only) |
| FR-ANS-19 | The agent shall read open monitoring findings and bot learnings when relevant | S | Implemented | B31 | `get_open_findings`, `recall_bot_insights` |
| FR-ANS-20 | When Dashboard sign-in is on, the agent shall answer only on the data views the signed-in person may see on the Dashboard | M | Implemented (uncommitted) | — | `api/access_scope.py::blocked_query` |

## 4.4 Visuals and reports (FR-VIS, FR-RPT)

| Id | Requirement | Pri | Status | Source | Evidence |
|----|-------------|-----|--------|--------|----------|
| FR-VIS-1 | Code shall choose KPI cards, a table or a chart from the shape of the main result, with no model call | M | Implemented | D4 (10.5) | `agent/present.py`, `agent/auto_chart.py` |
| FR-VIS-2 | The model may ask for a specific chart or table of a fetched result | S | Implemented | — | `show_chart`, `show_table` |
| FR-VIS-3 | A diagnosis shall be able to show the causal graph its drivers were estimated on | C | Implemented | — | `causal/graph_chart.py` |
| FR-VIS-4 | A cell a joined view lacks shall show as empty (unknown), never as zero | M | Implemented | — | `agent/present.py` |
| FR-RPT-1 | The agent and bots shall build a PDF report from markdown with the house style (title band, KPI tiles, meaning colours `==action==`, `!!critical!!`, `++on track++`) | S | Implemented | D-272, D-273 | `agent/report_tools.py::build_report_pdf` |
| FR-RPT-2 | The agent and bots shall build an Excel file from fetched query results | S | Implemented | — | `build_report_xlsx` |
| FR-RPT-3 | Built report PDFs may be copied to a local folder for analysis, switched off by an empty `REPORT_PDF_SAVE_DIR` | C | Implemented | D-272 | `report_tools.save_local_copy` |

## 4.5 Memory, attachments and documents (FR-MEM, FR-ATT)

| Id | Requirement | Pri | Status | Source | Evidence |
|----|-------------|-----|--------|--------|----------|
| FR-MEM-1 | The system shall extract memory candidates from messages; a memory becomes active only with consent | M | Implemented | Doc 47 | `memories.status`, constraint on `consented_at` |
| FR-MEM-2 | Users shall list, pin, confirm, move, archive and delete memories | S | Implemented | — | `/v1/memories*` |
| FR-MEM-3 | Each run shall record which memories it used | S | Implemented | — | `run_memory_usage` |
| FR-MEM-4 | Bot memory shall keep learned facts and operator notes apart from authored instructions; only calm verdicts and operator notes are retained | S | Implemented | B13, B18, B22 | `services/bots/hindsight.py` |
| FR-ATT-1 | Users shall attach files (JSON, PDF, CSV, text, images; video for creatives) up to the size limit; each file is malware-scanned before use | M | Implemented | — | `/v1/threads/{id}/attachments`, ClamAV |
| FR-ATT-2 | A message shall reference only `READY` and `CLEAN` attachments of its own thread | M | Implemented | — | submission checks (12.2) |
| FR-ATT-3 | Uploaded data files should reach the Python sandbox | S | **Not built** | Audit 2026-12-17 | GAP-6 |
| FR-ATT-4 | Users shall upload documents into a bot's or the brand's knowledge | S | Implemented | D-257 | `POST /v1/bots/{id}/knowledge` |

## 4.6 Email (FR-EML)

| Id | Requirement | Pri | Status | Source | Evidence |
|----|-------------|-----|--------|--------|----------|
| FR-EML-1 | The agent shall draft a minutes-of-meeting or an ad hoc email from the session, with tables and charts of fetched results | S | Implemented | — | `agent/email_tools.py` |
| FR-EML-2 | A draft shall be shown as an approval card and sent only after the user approves that exact version | M | Implemented | D9 (10.5) | `POST /v1/emails/{id}/approve`, `mail/send.py` |
| FR-EML-3 | Recipients shall be an explicit address in an allowed domain or a trusted contact; otherwise the agent asks | M | Implemented | — | `mail/recipients.py`, `EMAIL_ALLOWED_DOMAINS` |
| FR-EML-4 | Admins shall manage trusted contacts without a deploy | S | Implemented | — | `/v1/emails/contacts` |
| FR-EML-5 | A draft shall be handed to the mail transport at most once; an unknown outcome is never retried by itself | M | Implemented | — | `mail/send.py` |
| FR-EML-6 | An email may quote only verified figures | M | Implemented | — | `figures()` pool (13.5) |

## 4.7 Voice (FR-VOI)

| Id | Requirement | Pri | Status | Source | Evidence |
|----|-------------|-----|--------|--------|----------|
| FR-VOI-1 | A signed-in user shall start a voice session bound to one of their threads | S | Implemented | — | `POST /v1/voice/token` |
| FR-VOI-2 | The voice agent shall handle small talk itself and send every analytical question to the same agent loop | S | Implemented | — | `voice/worker.py` (`ask_seleric`) |
| FR-VOI-3 | Speech shall play one utterance at a time; the user can talk over it | S | Implemented | — | `SpeechQueue` |
| FR-VOI-4 | Spoken confirmation shall approve an email draft that was already shown | C | Implemented | — | `send_email` |
| FR-VOI-5 | The voice worker shall act as the person who joined the room through a short-lived grant, not the shared key | M | Implemented (uncommitted) | — | `voice/grant.py` |

## 4.8 Monitoring (FR-MON)

| Id | Requirement | Pri | Status | Source | Evidence |
|----|-------------|-----|--------|--------|----------|
| FR-MON-1 | The system shall snapshot each business domain's selected metrics and judge the latest value against a weekday-aware band | S | Implemented | — | `services/domain_health` (14.5) |
| FR-MON-2 | Users shall choose which metrics each domain watches, without a deploy | S | Implemented | — | `/v1/monitoring/config/{domain}` |
| FR-MON-3 | A metric without a known bad direction shall be watched, never alerted | M | Implemented | — | `judge.py` |
| FR-MON-4 | The system shall evaluate target bands (floor, target, ceiling) hourly and record findings | S | Implemented | — | `services/monitoring` (14.6) |
| FR-MON-5 | Days with a known data event (bulk returns, spend collapse, recorded known period) shall not raise false alerts | M | Implemented | — | trust gate, `monitor.known_periods` |
| FR-MON-6 | A ratio shall be judged on pooled parts, never on an average of daily ratios | M | Implemented | — | `evaluate.py` |
| FR-MON-7 | The live ads monitor shall check the live Meta tree every five minutes with compliance and performance rules | M | Implemented | Live monitor plan | `services/live_monitor/runner.py` (14.7) |
| FR-MON-8 | Rule thresholds shall be parameters editable in the app, validated and versioned, with a dry run | S | Implemented | — | `/v1/monitoring/live/config`, `/dry-run` |
| FR-MON-9 | Low-volume ratio judgements shall use a probability against a prior from the parent entity, never a raw comparison | M | Implemented | — | `core/stats.py` |
| FR-MON-10 | Outcomes in alerts shall use Seleric's own Shopify attribution, not Meta-reported purchases | M | Implemented | B28, B29 | `guardrails.py`, `ssot_ad_pnl` |
| FR-MON-11 | A finding shall be narrated in plain words only when its state changes, with quiet hours | S | Implemented | — | `narrate.py`, `notify.quiet_hours` |
| FR-MON-12 | A finding shall offer one-click actions: preview the exact calls, then approve | S | Implemented | — | `/v1/notifications/{id}/actions/{a}/preview`, `/actions/{r}/approve` |
| FR-MON-13 | Users shall label a finding (useful, noise) to tune rules | C | Implemented | — | `/v1/notifications/{id}/label` |

## 4.9 Bots (FR-BOT)

| Id | Requirement | Pri | Status | Source | Evidence |
|----|-------------|-----|--------|--------|----------|
| FR-BOT-1 | Users shall create a bot from a template (Blank, Marketing, Campaign Execution, Campaign Pilot), rename it, edit its goal and instructions, enable, disable and delete it | M | Implemented | D-244, D-257 | `/v1/bots`, `config/bots/*.yaml` |
| FR-BOT-2 | A bot shall run on cron (time-zone aware), a monitoring signal, a watched live read that changed, a webhook with a secret, or on demand; any combination | M | Implemented | B8 | `services/bots/schedule.py`, `store.TRIGGER_KINDS` |
| FR-BOT-3 | A bot run shall be an ordinary agent mission with every main-chat tool plus the bot's own tools and skills | M | Implemented | D-262, owner 2026-12-17 | `services/bots/worker.py` |
| FR-BOT-4 | One run at a time per bot; automatic triggers that arrive while one is queued shall merge into it | M | Implemented | B10 | `store.enqueue` (`merged`) |
| FR-BOT-5 | Per-bot limits shall apply: scheduled runs per day (default 24), tool calls per run (40), pending proposals (5), `auto_apply` (0) | M | Implemented | B10 | `store.DEFAULT_LIMITS` |
| FR-BOT-6 | A global switch shall stop every bot | M | Implemented | B10 | `BOTS_ENABLED` |
| FR-BOT-7 | A bot shall hand over its result as typed data (outcome `action_needed`, `no_action`, `cleared` or `unverified`, decisions, checks, movers), checked in code before it is accepted | M | Implemented | D-253, owner 2026-12-15 | `services/bots/report.py::submit_run_result` |
| FR-BOT-8 | A run that cannot verify shall end `unverified`, which is not an alert | M | Implemented | B17 | `report.OUTCOMES` |
| FR-BOT-9 | A signal run shall write its analysis onto the monitoring finding it covered | S | Implemented; no signal trigger live (GAP-18) | B31 | `services/bots/finding_handoff.py` |
| FR-BOT-10 | Every tool call of a run shall appear on the bot's activity timeline with trigger, tool, target and outcome | M | Implemented | D-244 | `bots.activity`, `GET /v1/bots/{id}/activity` |
| FR-BOT-11 | Users shall chat with a bot; a chat run may change the bot's own schedules and goal and says what it changed; automatic runs may not | S | Implemented | D-257 | `services/bots/settings_tools.py` |
| FR-BOT-12 | A bot shall have a skills library (Meta Ads, Meta Ads actions, diagnostics, rules, Google Ads); a library skill follows the library until edited for the bot | S | Implemented | D-257, D-260 | `config/bots/skills/`, `bots.skills.edited` |
| FR-BOT-13 | A bot shall compute its exploratory data analysis in code each run (trend, outliers, funnel, fatigue, concentration) and decide from it | S | Implemented | B23–B28 | `services/eda.py` |
| FR-BOT-14 | Code shall read declared run contexts before a run (day-plan figures from the trigger; live state of piloted campaigns from the bot's scope) and never branch on bot type | M | Implemented | Owner 2026-12-16 | `services/bots/contexts.py` |
| FR-BOT-15 | A Campaign Pilot shall not be created without a scope (campaigns and an approved daily-budget ceiling), and no two enabled bots pilot the same campaign | M | Implemented | Owner 2026-12-16 | `store.create_bot(scope=)` |
| FR-BOT-16 | A recommendation already made today and still unapplied shall be marked "still waiting since …", not raised again as new action | S | Implemented (uncommitted) | Owner 2026-12-18 | `services/bots/repeats.py` |
| FR-BOT-17 | A transient model failure shall requeue the same run up to a cap | S | Implemented | D-277 | `worker.llm_transient_failure` |
| FR-BOT-18 | Bot delivery shall follow B20: scheduled runs always report; automatic runs report when `action_needed`; `unverified` reports only after two in a row; failed runs are not emailed; chat and manual runs are not delivered | M | Implemented | B20, D-277 | `services/bots/delivery.py` |
| FR-BOT-19 | A schedule may require a PDF; a run that did not build it shall retry once | S | Implemented | D-279 | `delivery.schedule_requires_pdf` |

## 4.10 Ad actions and approvals (FR-ACT)

| Id | Requirement | Pri | Status | Source | Evidence |
|----|-------------|-----|--------|--------|----------|
| FR-ACT-1 | A bot shall change ads only by filing a proposal (`propose_ad_change`); the model never sees a write tool or a confirmation token | M | Implemented | D-262 | `services/bots/proposals.py` |
| FR-ACT-2 | Every proposal shall be checked against the live Seleric MCP guardrails with `validate_only` before it is filed | M | Implemented | D-262 | `proposals.check_arguments` |
| FR-ACT-3 | Bot proposals shall respect the tenant limits: budget step ≤ 20 %, raise ≤ 10 %, floor ₹500 a day, at least 3 h between changes on one campaign | M | Implemented | Owner 2026-12-11 | `config/live_monitor.yaml` `actions`, `proposals.py` |
| FR-ACT-4 | With Dashboard sign-in, only a signed-in admin or a person with attribution or paid-media permission shall approve, recorded by their email; without sign-in, only a name from `ADS_APPROVERS` (recorded, not verified) | M | Implemented (uncommitted) | D-262, B9, B14 | `api/bots.py::_acting_approver`, `proposals.check_approver` |
| FR-ACT-5 | A proposal shall expire at the end of the IST day it was made for | S | Implemented | — | `proposals.end_of_ist_day` |
| FR-ACT-6 | A change shall count as done only when the platform reports success **and** a read-back shows the new value | M | Implemented | D-264 | `proposals.approve_report_proposal` |
| FR-ACT-7 | A proposal shall apply without a person only when the bot's `auto_apply` limit is on and every step is allowed | M | Implemented; off for every bot (owner 2026-12-15) | D-274, owner 2026-12-15 | `proposals.maybe_auto_apply` |
| FR-ACT-8 | Permission modes and allow/ask/deny rule lists per bot, with managed rules a bot cannot loosen | S | **Superseded / not built** (replaced by the `auto_apply` limit) | D-274 | — |
| FR-ACT-9 | No other bot shall act on a campaign that a Pilot owns, and a Pilot shall act on nothing else | M | Implemented | Owner 2026-12-11 | `proposals.owned_elsewhere`, `auto_hold` |
| FR-ACT-10 | A creative uploaded in chat or bot chat shall become a Meta launch proposal; on approval upload → campaign → ad set → creative → ad run in order and go ACTIVE | S | Implemented | D-267 | `services/creatives.py`, `/v1/bots/{id}/creatives` |
| FR-ACT-11 | Meta shall fetch the creative through a short-lived signed public link; the model never sees a link | M | Implemented | D-267 | `/public/creatives/{exp}/{sig}/{key}` |
| FR-ACT-12 | Launches shall follow the team's Meta Ads SOP (targeting, naming, placements) | S | Implemented | D-269 | SOP in Hindsight, `meta_ads_actions` skill |
| FR-ACT-13 | A PMF stop rule hit on a piloted campaign shall file its pause for approval before the bot's run | S | Implemented | Owner 2026-12-15 | `worker` signal path, `proposals.stop_campaign` |

## 4.11 Decision ledger and measurement (FR-DEC)

| Id | Requirement | Pri | Status | Source | Evidence |
|----|-------------|-----|--------|--------|----------|
| FR-DEC-1 | Every recommended change to a Meta campaign shall open one decision record and one conversation thread | M | Implemented | D-274 | `services/bots/decisions.py` |
| FR-DEC-2 | A decision is *taken* when an approval applies it or a watch sees it on Meta (a person in Ads Manager, a new campaign going live) | M | Implemented | D-274 | `decisions.py`, `tracking.py` |
| FR-DEC-3 | Taken decisions shall be measured in code at 3, 24 and 72 hours | M | Implemented | D-274 | `decisions.measure` |
| FR-DEC-4 | The 24 h verdict shall compare orders since the change with the same hours on the 7 days before (Working / Not working / No clear change); 72 h confirms (Kept / Not working); before 24 h it reads Measuring | M | Implemented | D-280 | `decisions.py` |
| FR-DEC-5 | "Did it work" shall list real decisions only (budget, launch, campaign pause), one row per campaign; ad delivery on/off stays on the campaign timeline | S | Implemented | D-280 | `GET /v1/bots/decisions` |
| FR-DEC-6 | When bots disagree on a campaign, Decide shall show one row with each option and its reason; approving one rejects the others for the day | S | Implemented | D-280 | `decisions.ledger` |
| FR-DEC-7 | "Delivering" shall mean an ad, its ad set and its campaign are all on; status checks shall use delivery, not the ACTIVE flag | M | Implemented | D-288, D-289 | `services/bots/live_state.py` |
| FR-DEC-8 | An hourly brief shall check the previous brief's decisions against what changed on the live accounts, decided in code | S | Implemented | D-268, D-279 | `tracking.decisions` |

## 4.12 Marketing pages (FR-MKT)

| Id | Requirement | Pri | Status | Source | Evidence |
|----|-------------|-----|--------|--------|----------|
| FR-MKT-1 | Today shall be the team's home: on-track bar, day forecast with range and pace marker, critical alerts, decisions waiting, meter summary | M | Implemented | D-275, D-278, D-281, D-284 | `office-ui/src/components/ops/TodayView.tsx` |
| FR-MKT-2 | The day forecast shall be one shared number (Chronos P50 with P10–P90, order-date return basis) used by the dashboard, meter and Campaign Execution | M | Implemented | D-281, D-286 | `services/bots/day_forecast.py`, `GET /v1/bots/forecast` |
| FR-MKT-3 | Each campaign and ad shall show a Bad / Average / Good meter from modelled profit per rupee spent over the last N days, with break-even bands as settings | S | Implemented | D-281, D-283 | `services/bots/peer_meter.py`, `/v1/bots/meter*` |
| FR-MKT-4 | Today's pace settings (daily net-sales goal, rolling window) shall be editable | C | Implemented (uncommitted) | — | `services/bots/today_settings.py` |
| FR-MKT-5 | Live data shall reconcile Meta live spend, Shopify orders and attribution per campaign, from a per-brand store the request path reads without calling MCP | S | Implemented | D-245 | `services/bots/hot_store.py`, `GET /v1/bots/hot*` |
| FR-MKT-6 | Sidebar items Today, Campaigns and Bots shall always open their landing view; Back from a bot returns to the cards | S | Implemented | D-285 | `office-ui/src/components/AppFrame.tsx` |
| FR-MKT-7 | Every page shall show money and figures in the same basis as the chat (our attribution, order date) | M | Implemented | B29, D-282 | — |

## 4.13 Planner (FR-PLN)

| Id | Requirement | Pri | Status | Source | Evidence |
|----|-------------|-----|--------|--------|----------|
| FR-PLN-1 | A shadow planner shall collect facts, decide a plan from a frozen snapshot and record it; it applies nothing and loads no write tool | S | Implemented | D-264, D-265 | `services/planning/run.py`, `decide.py` |
| FR-PLN-2 | A figure with no data source shall be entered by hand with the date it was true; an out-of-date figure counts as unknown, and an unknown limit blocks any change that needs it | M | Implemented | D-264 | `/v1/monitoring/plan/inputs`, `solver.py` |
| FR-PLN-3 | An agent's meters shall show each metric against its goal and its own history; bot, report, API and planner shall read the same function | S | Implemented | D-265 | `services/planning/meters.py`, `/v1/monitoring/meters` |

## 4.14 Administration, settings and sign-in (FR-ADM)

| Id | Requirement | Pri | Status | Source | Evidence |
|----|-------------|-----|--------|--------|----------|
| FR-ADM-1 | Admins shall connect model providers (OpenAI, Anthropic, Google Gemini, OpenRouter, OpenAI-compatible URL) with a key that is checked by listing models | M | Implemented | D-243 | `/v1/model-settings/connections` |
| FR-ADM-2 | Admins shall set the main model with up to 10 fallbacks (thinking on the first) and a helper model with fallbacks; the next run uses them without a restart | M | Implemented | D-243 | `PUT /v1/model-settings/roles`, `llm/models_store.py` |
| FR-ADM-3 | Keys shall be stored encrypted and never returned | M | Implemented | D-243 | Fernet with `SELERIC_MODELS_KEY` |
| FR-ADM-4 | Subscription sign-in for ChatGPT and Claude Code shall be available as connections | C | Implemented | D-242 (declined for shared use; see GAP-1) | `llm/chatgpt_plan.py`, `llm/claude_code.py` |
| FR-ADM-5 | Users shall sign in with their Dashboard account; tokens stay in httpOnly cookies; blocked roles and suspended accounts are refused | M | Implemented (uncommitted) | — | `api/dashboard_auth.py` |
| FR-ADM-6 | When sign-in is configured, the shared API key shall not authenticate a person | M | Implemented (uncommitted) | — | `api/security.py` |
| FR-ADM-7 | Admin diagnostics shall be visible only to admins | S | Implemented | — | `principal.is_admin` |
