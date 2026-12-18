# Seleric system inventory: what already exists for autonomous D2C marketing (as of 2026-12-16)

Paths are relative to `/opt/seleric/Seleric_Agent` unless they start with `../Seleric_Agent_Core` (= `/opt/seleric/Seleric_Agent_Core`) or `~/work/agent_causal`.

Scope: read-only look at the working tree (uncommitted edits by others included) of `/opt/seleric/Seleric_Agent` (branch `agentic-ai`), `/opt/seleric/Seleric_Agent_Core` (branch `main`) and `~/work/agent_causal` (branch `causal-scm`). Sources are file paths, with line numbers where they help. Nothing was run, built or called live. "Inference" marks a conclusion drawn from the code, not one the code or docs state.

Target flow it is measured against: (1) take an ad creative -> (2) study historical winners and levers (targeting, settings, product, seasonality) -> (3) write a cheat sheet -> (4) launch -> (5) monitor against baselines that allow for launch time -> (6) propose or apply changes only at ad set or ad level, never pausing a campaign -> (7) catch a decline before it loses money -> (8) scale promising, profitable ads on a signal. Plus (9) a causal graph of business drivers.

---

## Q1. Bots: data model, templates, skills, triggers, worker, limits, memory, chat, reports, delivery, decision ledger, proposals

### Takeaway
A full bot platform exists and runs in production. Bots are Postgres rows with templates, skills, triggers (cron, signal, watch, webhook, plus manual and chat), a worker running on the normal agent runner, limits, Hindsight memory, typed run results, email and PDF delivery, a decision ledger that measures impact at 3/24/72 h, and an approval flow with an optional auto-apply. Every write path, though, is built around **campaign-level** budget and status changes. The current Campaign Pilot template can propose **campaign pauses**, which the target flow forbids.

### Cited Findings
**Exists**
- Data model: schema `bots` with tables bots, triggers, runs, activity and skills (migrations 022-036). The bot row carries instructions + version, tools, limits, notify and `scope` — [store.py:2,209-211](src/seleric_swarm/services/bots/store.py); [migrations/022_bots.sql … 036_bot_scope.sql](migrations/)
- Trigger kinds: `TRIGGER_KINDS = ("cron", "signal", "watch", "webhook")`. The watch interval is at least 5 min — [store.py:29-32](src/seleric_swarm/services/bots/store.py)
- Default limits: `{"max_scheduled_runs_per_day": 24, "max_tool_calls": 40, "max_pending_proposals": 5, "auto_apply": 0}` — [store.py:36](src/seleric_swarm/services/bots/store.py)
- No write tool is on the bot read list: "No write tool is ever on this list: D-262 bots get propose_ad_change, which only files a change for a named person to approve" — [store.py:25-28](src/seleric_swarm/services/bots/store.py)
- Pilot scope: `{"campaigns": {id: name}, "max_daily_budget": rupees}`, at most 20 campaigns, and no two enabled bots may pilot the same campaign — [store.py:156-187](src/seleric_swarm/services/bots/store.py)
- Worker (compose service `bots-cron`): "A bot run is an ordinary agent mission (`run_v3_mission`) with the bot's brief and its extra read-only tools". It ticks every 15 s with concurrency 2 and a 480 s turn budget — [worker.py:1-9,47-49,209](src/seleric_swarm/services/bots/worker.py)
- Context the worker builds before each run: Hindsight recall, knowledge documents, a format doc, live snapshot specs (D-268 tracking), plan figures (D-276), and the Pilot LIVE STATE — [worker.py:300-366](src/seleric_swarm/services/bots/worker.py)
- Tools per run: `propose_ad_change` is given **only to chat runs** ("owner 2026-12-08: scheduled briefs advise; changes are filed from chat"). Standing runs get `submit_run_result`, `recommend_action`, meter tools and document tools — [worker.py:374-398](src/seleric_swarm/services/bots/worker.py)
- Schedules: cron is timezone-aware (croniter). Signal is a cursor over `monitor.finding_events`. Watch fingerprints chosen fields of a live read. A run that would go past the daily cap is skipped unless it can fold into a waiting run — [schedule.py:1-2,21-39,139-205](src/seleric_swarm/services/bots/schedule.py)
- Templates: `marketing.yaml` (read-only paid-media watch, cron 09:00, signal `live.meta.`, two watches off); `campaign_execution.yaml` (09:00 plan PDF + hourly tracking, plan config `cap_pct 0.40`, `opening_share 0.80`, `checkpoints [11,14,17,20]`); `campaign_pilot.yaml` (signal `live.meta.custom.pmf_` with `pause_on_hit: true`, morning review, hourly check at :45 from 10 to 23, weekly diagnostics); `blank.yaml` — [config/bots/](config/bots/)
- Pilot instructions allow: "the campaign daily budget: cut it, or raise it back up … pause the campaign, or pause an ad that is wasting spend. Everything else — resuming anything, new ads, creatives, audiences, targeting, bid strategy, ad set changes — you propose for a person" — [campaign_pilot.yaml:62-68](config/bots/campaign_pilot.yaml)
- Skills library: `meta_ads` (live reads + `bot_eda`), `meta_ads_actions` (propose_ad_change, targeting search, identities), `meta_ads_diagnostics` (fatigue, frequency, structure, tracking-sanity checks with default thresholds), `meta_ads_rules` (how to read live-monitor rule hits), `google_ads` — [config/bots/skills/](config/bots/skills/)
- Memory: Hindsight Cloud banks `<prefix>-platform`, `-b<brand>-shared`, `-b<brand>-bot-<id>`. "Memory is context, not evidence and not permission". Only `no_action`/`cleared` verdicts are retained (`RETAINED_OUTCOMES`). Brand documents (SOPs) are uploaded to Hindsight and searched with `search_brand_documents` — [hindsight.py:1-20,250](src/seleric_swarm/services/bots/hindsight.py); [plans/BOTS.md B13,B22](plans/BOTS.md)
- Chat with a bot plus self-configuration: the `bot_settings` tool is available only in chat/manual runs, so "a run cannot rewrite its own schedule" — [settings_tools.py:1-8](src/seleric_swarm/services/bots/settings_tools.py)
- Typed run result: `submit_run_result` with `OUTCOMES = ("action_needed","no_action","cleared","unverified")`, `ACTIONS = ("increase","reduce","pause","resume","keep","watch")`. The Proposal model's `entity` may be "Campaign, ad set or ad", but `current`/`proposed` are described as "Live daily budget" — [report.py:24-48](src/seleric_swarm/services/bots/report.py)
- Delivery (B20): a cron run always reports; any automatic `action_needed` reports; `unverified` reports only after two in a row; chat and manual runs never report. Output goes to the Notification Center plus email to the bot's recipients — [delivery.py:1-12,26](src/seleric_swarm/services/bots/delivery.py)
- Decision ledger (D-274): "one record, and one conversation thread, per change to a Meta campaign … measured in code at 3, 24 and 72 hours (spend, clicks, orders and sales against the same hours of the 7 days before)". `ORDERS_LAG = 90 min`. Verdicts are working / not_working / no_change — [decisions.py:1-33,309](src/seleric_swarm/services/bots/decisions.py)
- Tracking (D-268): snapshot diff of live Meta state between briefs; status of each previous decision decided in code ("Implemented", "Not implemented", "Overtaken", …); Poisson read of impact — [tracking.py:1-10,127-148,402](src/seleric_swarm/services/bots/tracking.py)
- Live state (D-274): "a campaign *delivers* exactly when at least one of its ads can serve". Recommendations are re-checked against live state at approval — [live_state.py:1-8](src/seleric_swarm/services/bots/live_state.py)
- Pilot live state read in code: status, budget, ad sets/ads today, yesterday, and "since launch" (from campaign `created_time`), plus the next allowed change time — [pilot_state.py:51-75](src/seleric_swarm/services/bots/pilot_state.py)
- Finding handoff (B31): the bot's analysis is written onto `monitor.findings.diagnosis`. The recommended action comes only from `recommend_action` calls, "never from the wording of its answer" — [finding_handoff.py:1-8](src/seleric_swarm/services/bots/finding_handoff.py)
- Plan (D-276): Campaign Execution day plan with figures from tools — spend cap = 40% × net forecast, opening ceiling 80%, reserve released from 17:00, campaign profit = margin × sales × (1 − r) − spend, signals Watch / Fund first / Control / Reduce — [plan.py:1-20](src/seleric_swarm/services/bots/plan.py); [plans/D-276_campaign_plan.md](plans/D-276_campaign_plan.md)
- Approval flow: proposals are checked with MCP `validate_only` and stored in `monitor.live_action_requests` (status `previewed`), deduped per target, expiring at end of the IST day; "Approval happens in the API, never in a run" — [proposals.py:1-8,201-277](src/seleric_swarm/services/bots/proposals.py)
- Auto-apply: `auto_apply=1` lets a just-filed proposal run without a person, still gated by `ADS_ACTIONS_ENABLED` — [proposals.py:335-340,724-760](src/seleric_swarm/services/bots/proposals.py)

**Partial (campaign-level bias)**
- `auto_hold`: "Auto-apply covers only campaign daily-budget cuts and pauses, on fresh hourly data, inside the brand's step / floor / gap limits". For a Pilot, `meta_ads_set_status PAUSED` on its own campaign's ads is also allowed. Ad-set budget or status changes are always held — [proposals.py:660-700](src/seleric_swarm/services/bots/proposals.py)
- `calls_from_report` maps report proposals **only** to `meta_campaigns_update_budget` / `meta_campaigns_set_status`; "only daily budget, lifetime budget, or status can be applied from a report" — [proposals.py:383-413](src/seleric_swarm/services/bots/proposals.py)
- The decision ledger, `target()` and `kind_of()` work on one campaign key (`id=<campaign_id>`) — [proposals.py:280-294](src/seleric_swarm/services/bots/proposals.py); [decisions.py:43-58](src/seleric_swarm/services/bots/decisions.py)
- Stop rule: `stop_campaign` files `meta_campaigns_set_status PAUSED` in code when a `pause_on_hit` signal fires — [proposals.py:808-820](src/seleric_swarm/services/bots/proposals.py); [worker.py:569-581](src/seleric_swarm/services/bots/worker.py)
- Ledger entries are opened, and `auto_execute` is called, only for bots with a `plan` config (Campaign Execution): "only the plan's brief (Campaign Execution) opens budget decisions; another bot's brief is advice" — [worker.py:515-534](src/seleric_swarm/services/bots/worker.py)

### Inferences
- Inference: in Pilot cron runs the model does not get `propose_ad_change` (it is chat-only, worker.py:391), yet the Pilot instructions tell it to "propose with propose_ad_change". Standing-run changes travel through `submit_run_result` → report proposals → `approve_report_proposal`, which handles campaign-level fields only. Checked: `tests/unit/bots_tests/test_campaign_pilot.py` (its cron runs never mention `propose_ad_change`) and `prompt_library/playbooks/87-bot-pilot.md` (no mention of `propose`). Nothing grants the tool to standing runs some other way. This mismatch is worth checking against a live run.
- **Missing (inference)** against the target: the never-pause-a-campaign rule (the stop rule pauses campaigns today); ad-set-level budget or status proposals in report, ledger and auto-apply; a per-ad and per-ad-set decision ledger.

### Gaps
- Not checked: the live `bots.bots` rows (which bots are enabled, their `auto_apply` value). Reading them needs a DB read, which was out of scope.

---

## Q2. Guardrails: live_monitor actions, stop rules, auto_apply limits, approvers, scope

### Takeaway
Guardrails sit in three layers: brand action limits in `config/live_monitor.yaml`, bot checks in `proposals.py` (`guardrail`, `auto_hold`, scope, `owned_elsewhere`), and the Core MCP policy (+10% raise cap, budget cap, created-only rule, kill switch, creates always PAUSED, no DELETE). The only stop rule written today pauses the **campaign**.

### Cited Findings
**Exists**
- Brand action limits: `budget_step_pct: 20`, `max_raise_pct: 10`, `max_daily_budget_minor: 100000`, `min_daily_budget_minor: 50000`, `min_hours_between_changes: 3`, `max_data_age_minutes: {commerce: 180, paid_media_hourly: 120, web_sessions: 120}` — [config/live_monitor.yaml:22-28](config/live_monitor.yaml)
- Finance guardrails are recomputed nightly (`mode: auto`, `target_roas_multiple: 1.3`; manual fallback break-even ROAS 2.2, target 2.9, allowable CPA 1200) — [config/live_monitor.yaml:30-35](config/live_monitor.yaml); [live_monitor/guardrails.py:1-6](src/seleric_swarm/services/live_monitor/guardrails.py)
- Stop rule `pmf_test_ctr_stop`: level **campaign**, name contains "-PMF", today's spend ≥ 0.0014 × `daily_budget` (paise, so about 14% in rupees), CTR < 1.05 × the account's p50 link CTR, severity critical, action `open_agent` — [config/live_monitor.yaml:73-90](config/live_monitor.yaml)
- `guardrail()` enforces the floor, the step % and min hours since `updated_time` on the live campaign row — [proposals.py:470-507](src/seleric_swarm/services/bots/proposals.py)
- "Your limits" are rendered into the brief from config ("never restate other numbers") — [proposals.py:612-636](src/seleric_swarm/services/bots/proposals.py)
- Approvers: `approvers()` reads the `ADS_APPROVERS` env var (comma separated); `check_approver` accepts a name from that list, or "the signed-in person the route already checked" (`trusted=True`). "No login yet (B9): the name is recorded, not verified". There is no login (B9: "authentication will be handled later, now open for all") — [proposals.py:94,307](src/seleric_swarm/services/bots/proposals.py); [plans/BOTS.md B9,B14](plans/BOTS.md); [planning/store.py](src/seleric_swarm/services/planning/store.py) ("a name is chosen from this list and recorded, not verified")
- Core MCP budget check: "A cut (below the live value) is always allowed; otherwise the cap and the +10 % rule apply. An update whose live budget of the same kind is unknown is refused (fail closed)". So the absolute cap `META_MAX_BUDGET_MINOR` (lifetime = 30×) applies to **creates and raises**, not to cuts — [Core ads/meta/policy.py:33-62](../Seleric_Agent_Core/src/seleric_mcp/ads/meta/policy.py)
- Core MCP: `MAX_RAISE_PCT = 10`, `LIFETIME_CAP_MULTIPLE = 30`; "existing Meta entities are read-only (META_WRITE_TARGETS=created_only)" unless set to `all`. Creates are `CreateStatus = Literal["PAUSED"]`; there is no DELETED write — [Core ads/meta/policy.py:1-13,86-94](../Seleric_Agent_Core/src/seleric_mcp/ads/meta/policy.py); [Core ads/meta/schemas.py:6-22](../Seleric_Agent_Core/src/seleric_mcp/ads/meta/schemas.py)
- Core envelope order: "scope -> hard budget policy -> validate_only -> kill switch -> idempotency"; approval token single use — [Core ads/envelope.py:5,206-221](../Seleric_Agent_Core/src/seleric_mcp/ads/envelope.py)
- Settings configured in `.env` files (checked with `grep -Hn`; not verified in the running containers): `../Seleric_Agent_Core/.env:6 WRITE_ENABLED=true`, `:29 META_MAX_BUDGET_MINOR=100000` (₹1,000), `:31 META_WRITE_TARGETS=all`; `Seleric_Agent/.env:97 ADS_ACTIONS_ENABLED=true` (compose default false, [docker-compose.yml:124](docker-compose.yml)). Core `config.yaml` itself has `write_targets: all` and `write_enabled: false`, and the env overrides it — [Core config.yaml](../Seleric_Agent_Core/config.yaml); [Core config.py:321-326,383-386](../Seleric_Agent_Core/src/seleric_mcp/config.py)
- Owner policy history: B2 "Every write needs human" (2026-11-21); auto-execute was added for Campaign Execution cuts and pauses (commit 60e04ac); then "Campaign Pilot: propose only — every change, stop-rule pause included, waits for a person" (f31f0bd, 2026-12-15) — [plans/BOTS.md D-table](plans/BOTS.md); `git log`
- Ontology requirements: "R-D4 Every action is approved by a named human before it runs"; "Out of scope for v1 … autonomous execution without approval" — [plans/ONTOLOGY_REQUIREMENTS_2026-12-02.md:82,134](plans/ONTOLOGY_REQUIREMENTS_2026-12-02.md)

### Inferences
**Partial / Missing (inference)**
- The guardrail numbers (20% step, 3 h gap, ₹500 floor) are per brand and keyed to campaign budget fields (`guardrail()` reads campaign rows).
- Inference from policy.py: with `META_MAX_BUDGET_MINOR=100000`, any **raise** that ends above ₹1,000/day is refused, and any **create** above ₹1,000/day is refused. Cuts always pass, which is why live campaigns at ₹2,600–₹20,000/day can still be cut. So scaling a campaign or ad set already above ₹1,000/day is blocked, and launches start at ≤ ₹1,000/day per entity unless the cap is raised (the config comment says "every budget. Env: META_MAX_BUDGET_MINOR").
- Missing: an ad-set-level stop rule; a "never pause a campaign" constraint (the only stop rule does the opposite).
- A user memory note (2026-12-15) says "every bot change, Pilot included, waits for a person". Any autonomy beyond that needs owner approval, so it is a policy gap, not only a code gap.

### Gaps
- Whether Meta ad-set budgets (ABO) are guarded by the same step and gap logic. `guardrail()` only reads campaign rows, so they appear not to be (inference), though the MCP's +10%/cap check applies to any budget write.

---

## Q3. Meta execution tools and the launch path

### Takeaway
Core MCP has a broad Meta write surface: create campaign, ad set, ad and creatives, upload image/video, update budget, status and targeting at campaign, ad set and ad level. A launch flow exists (D-267/D-269/D-278): an uploaded creative plus a Launch form become one multi-step proposal planned from the team's SOP documents. A person approves it and it publishes. Bot-side automation (auto-apply, report mapping, ledger), however, works only at campaign level.

### Cited Findings
**Exists**
- `propose_ad_change` accepts these write tools (`META_WRITE_TOOLS`): asset uploads; `meta_campaigns_{set_status,update_budget,update,create}`; `meta_adsets_{set_status,update_budget,update,update_targeting,create}`; `meta_ads_{set_status,create}`; `meta_creatives_create_{image,video}`. So chat and launch proposals **can** target ad sets and ads — [proposals.py:34-40,134-158](src/seleric_swarm/services/bots/proposals.py)
- Core Meta tools found (grep of tool names): `meta_campaigns_{list,get,create,update,update_budget,set_status}`, `meta_adsets_{list,get,create,update,update_budget,update_targeting,set_status}`, `meta_ads_{list,get,create,set_status}`, `meta_creatives_{create_image,create_video,preview}`, `meta_assets_upload_{image,video}`, `meta_targeting_search`, `meta_identities_list`, `meta_insights_live`, `meta_attribution_{orders,total_sales}`; Google: `google_campaigns_{list,get,create,set_status}`, `google_budgets_create`, `google_query_gaql` — [Core src/seleric_mcp/ads/meta/tools.py](../Seleric_Agent_Core/src/seleric_mcp/ads/meta/tools.py)
- No duplicate/copy tool was found in Core ads (grep `duplicate|copy` gave nothing relevant) — [Core ads/meta/](../Seleric_Agent_Core/src/seleric_mcp/ads/meta/)
- Bot read tools: `ADS_READ_TOOLS` = Meta insights, accounts, campaigns, ad sets, ads, targeting search, identities, plus Google reads — [protocols/mcp/servers/seleric_remote.py:66-71](src/seleric_swarm/protocols/mcp/servers/seleric_remote.py)
- Launch via proposal: "A create is one proposal with its steps in order (campaign, then ad set with from_steps …, then creative, then ad)"; "file ONE proposal with every step, ending with the campaign, ad sets and ads set ACTIVE … so the approval publishes it"; the plan is built from `search_brand_documents` — [config/bots/skills/meta_ads_actions.yaml:19-33](config/bots/skills/meta_ads_actions.yaml)
- `proposals.MAX_CALLS = 20` ("a video launch with two ad sets is 13 steps"); creative upload tools are checked against the blob store — [proposals.py:30,45,227-245](src/seleric_swarm/services/bots/proposals.py)
- Creatives (D-267): a chat upload becomes a Meta creative; a signed, short-lived URL is made at approval (`LINK_TTL_S = 3600`) — [services/creatives.py:1-22](src/seleric_swarm/services/creatives.py)
- Launch UI (D-278): steps "Creative", "Product & audience", "Budget", "Review"; it builds a chat message: "Launch a new Meta campaign with the uploaded creative … following our Meta Ads setup SOP … file it for approval" — [office-ui/src/components/marketing/Launch.tsx:13-37](office-ui/src/components/marketing/Launch.tsx)
- Main chat can propose too (D-267) — [agent/runner.py:452](src/seleric_swarm/agent/runner.py)
- Live-monitor one-click actions: `pause` (campaign/adset/ad), `budget_down` (campaign/adset/ad), `budget_up` (campaign/adset), `set_label`, `add_ig_stream`, `swap_creative` — [live_monitor/adapters/meta.py:476-483](src/seleric_swarm/services/live_monitor/adapters/meta.py)
- Commits: d775381 "D-269: live lookups and tool settings for ad launches", f38b8ec "D-269: the agent plans ad launches from the team's guides, not from rules in code" — `git log`

### Inferences
**Partial / Missing (inference)**
- Ad-set and ad writes are reachable only through a person-driven chat proposal. The automated paths (report → calls, ledger, auto-apply) are campaign-level (Q1).
- The launch path always creates a **new campaign** (the Launch.tsx message says "Launch a new Meta campaign"). Inference: there is no path for "add this creative as a new ad in an existing winning ad set" and no template for a test ad set inside an existing campaign.
- The launch plan comes from SOP documents plus the person's input, not from analysis of historical winners (see Q5).

### Gaps
- Whether ad-set-level proposals get the same launch-age or learning checks before approval: none were found in `propose()` beyond the MCP `validate_only`.

---

## Q4. Monitoring and baselines

### Takeaway
Monitoring is rich. A 5-minute live monitor runs registered rules (pacing, no-purchase, CPA, ROAS, CPM, CTR drop, fatigue, landing break, conversion drop, tracking gap, stall, learning-limited, scale candidate) plus user rules, against nightly per-entity p10/p50/p90 baselines (weekday-aware) and an account hour-of-day spend curve. Launch time is handled in two places: same-day pacing starts from launch, and entities younger than `learning_min_age_days` (3) are treated as learning. A SQLite hot path refreshes live attribution every 60 s. Missing: a baseline indexed by hours-since-launch (a new-ad trajectory curve) and per-entity hour curves.

### Cited Findings
**Exists**
- Live monitor layers: core, adapters (Meta via MCP), rules, runner, "every 5 minutes" — [live_monitor/__init__.py](src/seleric_swarm/services/live_monitor/__init__.py); [runner.py:1-8](src/seleric_swarm/services/live_monitor/runner.py)
- Rules with levels: `spend_pacing` (account, campaign), `spend_no_purchase` (campaign, adset, ad), `cpa_above_allowable` and `roas_below` (campaign, adset), `cpm_spike` (campaign, adset), `ctr_drop` (ad), `creative_fatigue` (ad, daily), `landing_break`, `conversion_drop`, `tracking_gap`, `delivery_stall`, `learning_limited` (adset), `scale_candidate` (campaign, adset, daily) — [live_monitor/rules/performance.py](src/seleric_swarm/services/live_monitor/rules/performance.py)
- Launch-aware pacing: "launched today: only the part of the day since it went live" — [performance.py:71](src/seleric_swarm/services/live_monitor/rules/performance.py)
- Learning guard: an entity is "in Meta's learning phase or younger than the guard age" (`learning_min_age_days` default 3) — [core/context.py:121-131](src/seleric_swarm/services/live_monitor/core/context.py); [config.py:166](src/seleric_swarm/services/live_monitor/config.py)
- Baselines: "per entity and level, p10 / p50 / p90 of daily values … plus the account's hour-of-day curves (spend and impressions)". Config: `window_days: 14`, `curve_days: 28`, `weekday_aware: true`, `min_days: 5`; a new entity falls back to its parent and then to defaults — [baselines.py:1-2,30-65](src/seleric_swarm/services/live_monitor/baselines.py); [config/live_monitor.yaml:37-62](config/live_monitor.yaml); [skills/meta_ads_rules.yaml:13-15](config/bots/skills/meta_ads_rules.yaml)
- Bayesian priors for sparse data: `prior_events 2.0`, `prior_orders 3.0`, `prior_trials_ctr 2000`, `prior_trials_cvr 300`, `confidence 0.8` — [config/live_monitor.yaml:64-70](config/live_monitor.yaml)
- Backtest: "Replay the last N days of Meta insights and report findings per day per rule" — [live_monitor/backtest.py](src/seleric_swarm/services/live_monitor/backtest.py)
- Bot EDA (`bot_eda`): where today sits vs a 56-day same-hour band, trend, drivers, ads under movers, funnel to attributed orders, fatigue, concentration, edits — [services/eda.py](src/seleric_swarm/services/eda.py); [plans/BOTS.md "EDA for bots"](plans/BOTS.md)
- Domain health judge: robust MAD (`MAD_TO_SIGMA = 1.4826`), weekday-aware, direction-aware severity — [domain_health/judge.py:1-10,22,69-96](src/seleric_swarm/services/domain_health/judge.py)
- Hot path: per-brand SQLite with `refresh_interval_s: 60`, live attribution from ClickHouse `serve.live_orders`, Meta live spend, Chronos forecast, campaign grade — [config/hot_path.yaml](config/hot_path.yaml); [hot_refresher.py:1-10](src/seleric_swarm/services/bots/hot_refresher.py); [hot_attribution.py:1-5](src/seleric_swarm/services/bots/hot_attribution.py)
- Peer meter (D-281/D-283): Bad / Average / Good per campaign **or ad** from modelled profit per ₹ (Good ≥ ₹0 per ₹, Bad < −₹0.50 per ₹), over 14 days — [peer_meter.py:1-30](src/seleric_swarm/services/bots/peer_meter.py); [config/hot_path.yaml:18-22](config/hot_path.yaml)
- Day forecast: shared Chronos P50/P10/P90 net sales with a 1 h TTL — [day_forecast.py:1-5](src/seleric_swarm/services/bots/day_forecast.py)
- A06 meters: each metric against its goal and its own history, bands Excellent through Critical — [planning/a06.py](src/seleric_swarm/services/planning/a06.py); [planning/meters.py](src/seleric_swarm/services/planning/meters.py)

### Inferences
**Partial / Missing (inference)**
- "Detect decline before losses" is partly covered by `ctr_drop`, `creative_fatigue`, `cpa_above_allowable` and `spend_no_purchase` with Bayesian probabilities. These are threshold rules, not trend or change-point detection on ad-level profit. Inference: there is no leading-indicator model (CTR/CPM/hook decay → expected CPA crossing break-even).
- Hour-of-day curves exist only at **account** level (baselines.py:60-65). Ad or ad-set pacing uses the account curve. There is no "hours since launch" curve for new ads.

### Gaps
- Hourly order data lags 40–95 min ([decisions.py:31](src/seleric_swarm/services/bots/decisions.py); [plans/D-276_campaign_plan.md](plans/D-276_campaign_plan.md)), which limits how early an intraday decline can be confirmed on profit.

---

## Q5. Historical analysis: winners, creative attributes, targeting, product mapping, seasonality, experiments

### Takeaway
The warehouse has the raw material: ad/ad-set/creative dimensions, `creative_type`, `ad_format`, `campaign_objective`, age, gender and breakdowns, ad→product views (`product_ads`, `product_profit`) and video metrics (hook/hold/thruplay). Generic analysis tools exist (`audit_entities`, metrics_query, diagnostics skill). There is **no** module that mines historical winning ads/campaigns, scores creative attributes, links targeting settings to outcomes, or produces a cheat sheet. The experiment registry is empty on purpose. The seasonality calendar feeds forecasting only.

### Cited Findings
**Exists (raw material and generic tools)**
- Catalogue dimensions include `ad_id`, `ad_name`, `adset_id`, `adset_name`, `ad_format`, `creative_type`, `campaign_objective`, `age`, `gender`, `breakdown_type`, `hour_of_day`, `landing_page_path`, `first_order_sku` …, across views `paid_media`, `paid_media_breakdowns`, `paid_media_changes`, `product_ads`, `product_profit`, `ad_pnl` — [Core catalogue/dimensions/core.yaml](../Seleric_Agent_Core/catalogue/dimensions/core.yaml); [Core catalogue/views.yaml:35-66](../Seleric_Agent_Core/catalogue/views.yaml)
- Creative metrics: `active_creatives`, `hook_rate`, `hold_rate_15s`, `thruplays`, `video_completion_rate`, plus `product_*` variants — [Core catalogue/metrics/](../Seleric_Agent_Core/catalogue/metrics/)
- `audit_entities`: "the figures behind 'which campaigns / products / channels work and which leak money', computed in code" (best/worst with enough orders, share of spend that bought nothing) — [toolsets/entity_audit.py:1-10](src/seleric_swarm/toolsets/entity_audit.py)
- The diagnostics skill computes each ad's "best window" vs current, gives replace/refresh/watch/keep verdicts, frequency inflection, creative depth, and scale/cut candidates (cost per order 20% better or 50% worse than the account) — [config/bots/skills/meta_ads_diagnostics.yaml:99-145](config/bots/skills/meta_ads_diagnostics.yaml)
- Product mapping by name: `label_from_name: "^(TH-\\d+-[A-Z0-9]+)"` (SKU-style label from the campaign name) and a `set_label` action — [config/live_monitor.yaml:20-21](config/live_monitor.yaml); [adapters/meta.py:417-428](src/seleric_swarm/services/live_monitor/adapters/meta.py)
- Seasonality: `config/calendar_in.yaml` (payday, month-end, festivals 2023–2027, `pre_festival_days: 3`) is read only by `forecasting/calendar.py` ("the only known-future features") — [config/calendar_in.yaml](config/calendar_in.yaml); [forecasting/calendar.py:1,45](src/seleric_swarm/forecasting/calendar.py)
- Experiment registry: `experiments: []`; "No A/B test has been run through this system. Seeding plausible-looking entries would be fabricating experimental history" — [config/experiment_registry.yaml:10-17,52](config/experiment_registry.yaml)
- Ontology wants "creative age, creative fatigue, winning-creative ratio, spend on out-of-stock items" and asks "Q4 Creative metrics (fatigue, winning ratio, approval backlog): is there a source …?" — [plans/ONTOLOGY_REQUIREMENTS_2026-12-02.md:53-57,142](plans/ONTOLOGY_REQUIREMENTS_2026-12-02.md)

### Inferences
**Missing (inference)**
- A historical-winner study (rank past ads/ad sets by settled profit per ₹ with a minimum spend, by product, objective, format, audience and season); extraction of creative attributes (hook, offer, format, length, from the asset or the creative's text); a targeting/settings-to-outcome table; a cheat-sheet artifact type and store. The calendar is not used by bots or by monitoring baselines (inference from grep: only forecasting modules reference it).
- Targeting settings (interests, age, placements as configured) are not in the catalogue as dimensions of the configuration. Only delivery breakdowns are. Inference: past targeting configs would have to be read live from Meta (`meta_adsets_get`) or snapshotted.

### Gaps
- No creative image or video content analysis exists anywhere (grep found nothing). Whether Meta creative text or asset ids are in the warehouse was not checked.

---

## Q6. Causal graph, diagnosis, SCM, profit bridge

### Takeaway
A reviewed causal graph exists in Core (`causal_priors.yaml`: tiers 0–10 from intervention to profit, mechanism and feedback edges with lags). The main branch has a diagnosis engine (decomposition, localisation, DoWhy drivers). The `causal-scm` branch (local only, not to be pushed per the user) adds an SCM with identification, a graph page and an exact profit bridge. The lever effects that matter are **unidentified**: spend→profit and discounts→profit, with creative_quality latent. The ads-off backtest failed. The graph has no creative-attribute, targeting or seasonality nodes beyond latent placeholders.

### Cited Findings
**Exists (main: priors + diagnosis; branch only: SCM, graph page, profit bridge)**
- Priors: "Mechanism edges are PRIORS: the direction is business knowledge, the existence and size of the effect … are for the data to show". Tiers 0 intervention … 10 profit. Edges such as `budget_changes→ad_spend`, `ad_spend→impressions (rate cpm)`, `impressions→clicks (rate ctr)`, `impressions→thruplays (hook_rate)` … down to `orders→returned_orders`; feedback `net_sales→ad_spend` — [Core catalogue_src/causal_priors.yaml (322 lines)](../Seleric_Agent_Core/catalogue_src/causal_priors.yaml)
- Diagnosis engine (4 layers): event vs same weekday; exact Shapley decomposition; segment localisation (mix vs rate); DoWhy drivers classed `supported_cause` / `likely_contributor` / `correlation` / `insufficient_evidence` — [causal/diagnosis.py:1-40](~/work/agent_causal/src/seleric_swarm/causal/diagnosis.py) (same module on main: [src/seleric_swarm/causal/diagnosis.py](src/seleric_swarm/causal/diagnosis.py))
- SCM (branch): built from the vendored `dependency_graph.json` (Core b2ca238); lag nodes; latents projected out for fitting; "`identify` asks DoWhy whether the effect is identified … and names the latent confounders when it is not"; day-by-day counterfactual — [~/work/agent_causal/src/seleric_swarm/causal/scm.py:1-30](~/work/agent_causal/src/seleric_swarm/causal/scm.py)
- Graph: 356 nodes, 409 edges. Latent/context nodes: `market_demand`, `auction_pressure`, `creative_quality`, `competitor_promotions`, `site_experience`, `price_level`, `assigned_budget` — [~/work/agent_causal/src/seleric_swarm/causal/data/dependency_graph.json](~/work/agent_causal/src/seleric_swarm/causal/data/dependency_graph.json)
- Business questions: Q1 budget→profit ("The headline gap. A daily snapshot of the budget set in Meta and Google would supply the first; demand needs a measured stand-in"); Q2 discounts; Q3 "Creative quality is not a measured series. Pick a measured stand-in (for example a per-creative click-through rate)"; Q4 site experience; Q5 COD — [causal/data/causal_questions.yaml](~/work/agent_causal/src/seleric_swarm/causal/data/causal_questions.yaml)
- Profit bridge: "Exact parts: profit's change splits over its verified composition tree … orders × contribution per order … Causal parts … answer is 'unknown' with the test that would give it, never a number" — [causal/profit_bridge.py:1-7](~/work/agent_causal/src/seleric_swarm/causal/profit_bridge.py)
- Live today vs usual same weekday, split over visits × ATC × cart-to-order × AOV — [causal/live.py:1-7](~/work/agent_causal/src/seleric_swarm/causal/live.py)
- Status (user memory note, 2026-12-15/16): "ad_spend -> net_profit and discounts -> net_profit are unidentified … Ads-off backtest (2026-09-15..22) FAILS: linear model predicts 318 orders vs 178 actual … Do not quote the +20% spend counterfactual"; 48 proposed edges await owner review; branch not deployed, do not push — memory file `causal-scm-plan-state-2026-12-15.md`
- Branch is 21 commits ahead of `agentic-ai` and has uncommitted edits in `causal/live.py` and its test — `git -C ~/work/agent_causal status/log`

### Inferences
**Partial / Missing (inference)**
- The graph is campaign/account aggregate and daily. Inference: it cannot yet attribute ad-level outcomes to creative attributes or targeting, and seasonality enters only as calendar covariates inside DoWhy estimates (diagnosis.py: "calendar and lagged pre-treatment variables").
- Without experiments (empty registry) and with unidentified spend effects, "scale on a signal" cannot lean on causal estimates today. It must use observational profit per ₹ with priors (as `scale_candidate` and peer_meter do).

### Gaps
- No `assigned_budget` time series is recorded yet (named as the missing stand-in for Q1).

---

## Q7. Agent runtime: loop, tools, MCP toolset, missions, recovery, evals, observability

### Takeaway
One PydanticAI loop (`run_v3_mission` → `run_turn`) with budgets, grounding checks and durable runs executed by the `recovery` container. Bots reuse this loop. Evals cover chat answers only. There are 27 bot unit test files, but no replay or simulation harness for bot decisions.

### Cited Findings
**Exists**
- Architecture: "One PydanticAI agent runs one loop per turn over the Core MCP tools and a few local analysis helpers"; budgets `AGENT_MAX_STEPS` 10, `AGENT_MAX_TOOL_CALLS` 20, `AGENT_TURN_BUDGET_S` 150; grounding: "every figure in the answer must be in a tool result" — [docs/CURRENT_ARCHITECTURE.md:1-40](docs/CURRENT_ARCHITECTURE.md) (dated 2026-10-14, before bots)
- MCP read allowlist for chat: catalogue_*, `metrics_query`, `metrics_drilldown`, `insights_explain`, `build_dataset_query`. Bots add ads read tools via `extra` — [agent/mcp_toolset.py:42-47,551](src/seleric_swarm/agent/mcp_toolset.py)
- Durable missions: [api/async_missions.py](src/seleric_swarm/api/async_missions.py) ("seed running placeholder, finish in background"); [recovery.py](src/seleric_swarm/recovery.py) ("Lease-fenced recovery and periodic execution for durable run attempts")
- Compose services: api, recovery, bots-cron, voice, business-state-cron, monitoring-cron, live-monitor-cron, hot-refresher — [docker-compose.yml](docker-compose.yml)
- Bot playbooks: `85-bot-standing-task`, `86-bot-plan-figures`, `87-bot-pilot` — [agent/prompt_library/playbooks/](src/seleric_swarm/agent/prompt_library/playbooks/); [worker.py:56-58](src/seleric_swarm/services/bots/worker.py)
- LLM transient handling: rate-limited requeue waits ≥ 60 s — [worker.py:228-276](src/seleric_swarm/services/bots/worker.py)
- Evals: `eval/regress/run_regression.py` drives the real API on chat Q&A sets (`test_agent6.json`, `replay11.json`, `regression.json`) — [docs/CURRENT_ARCHITECTURE.md §6](docs/CURRENT_ARCHITECTURE.md); [eval/regress/](eval/regress/)
- Bot tests: 27 files in `tests/unit/bots_tests/` (proposals, decisions, pilot_state, campaign_pilot, eda, live_state, hot_*, report …) plus `tests/unit/test_bot_plan.py`, `test_bot_tracking.py` — [tests/unit/](tests/unit/)
- Observability: one OTel span per mission (no-op unless `otel_enabled`); `trace.steps` / `trace.stats` / `trace.grounding` on each run; Langfuse — [observability/traces.py:1-15](src/seleric_swarm/observability/traces.py); [docs/CURRENT_ARCHITECTURE.md §5](docs/CURRENT_ARCHITECTURE.md)
- Shadow planner (D-264): "collect the facts, decide, record. It applies nothing"; solver for raise/reduce/reallocate under cash, stock, dispatch and budget, where `owner` may be "a campaign or an ad set" — [services/planning/run.py, solver.py](src/seleric_swarm/services/planning/)

### Inferences
**Partial:** bot evals are unit tests only. **Missing (inference):**
- An offline decision-replay harness (feed historical days to a bot or rule set, score proposals against what followed). `live_monitor/backtest.py` replays rules only. The decision ledger measures impact after the fact (3/24/72 h).

### Gaps
- Not verified whether `BUSINESS_PLANNER_ENABLED` is on in production.

---

## Q8. Docs that state intent and open gaps

### Takeaway
The docs set the intent as human-approved, profit-based marketing bots (BOTS.md), a goal-driven ontology with a reviewed cause graph and named-human approval (ONTOLOGY_REQUIREMENTS), and a tool-backed daily spend plan (D-276). `docs/OPEN_ISSUES.md` is stale (last updated 2025-10-12, planner-template tests) and does not track bot work. `docs/BOTS.md` does not exist; the plan is `plans/BOTS.md`.

### Cited Findings
- BOTS.md requirement: bots configured per domain, cron/signal/manual triggers, "Before changing a campaign the bot re-verifies the condition on live data", activity timeline, reliable execution. Owner decisions B2 "Every write needs human", B10 limits, B13 Hindsight Cloud, B28 "Shopify-attributed orders" as the outcome basis, B29 "Our attribution everywhere" — [plans/BOTS.md:8-150](plans/BOTS.md)
- BOTS.md known issues: "shared 24-run daily cap (dropped a critical alert 11-24)"; "fact-check makes ~1/3 runs partial"; "campaign-level pacing still model-judged" — [plans/BOTS.md:316](plans/BOTS.md)
- D-276 open items: "Campaign ranking now uses modelled profit (brand margin, not per-campaign COGS)"; "No hourly gross ex-GST or hourly campaign sales exist in Cube. Orders arrive 40–95 min late"; #10 product-split double count open (data layer); #14 "The AI's decisions skip Reduce campaigns … should code propose the list from the signals?" — [plans/D-276_campaign_plan.md](plans/D-276_campaign_plan.md)
- Ontology: goal ₹5 Cr monthly net sales / ₹50 L profit / ₹5 L cash floor (proposed); R-C4 unbroken path lever → profit; R-S1 rupee sensitivity per metric; R-D2 decision space with "±20 % budget, 72 h cooldown"; R-D3 "campaign net profit after ads … never ROAS alone"; R-L1 every action scored at 1d/3d/7d/30d; v1 = Meta Ads (A05/A06) — [plans/ONTOLOGY_REQUIREMENTS_2026-12-02.md](plans/ONTOLOGY_REQUIREMENTS_2026-12-02.md)
- CURRENT_ARCHITECTURE is dated 2026-10-14 and says "no write actions"; it predates bots and proposals — [docs/CURRENT_ARCHITECTURE.md:3-5](docs/CURRENT_ARCHITECTURE.md)
- OPEN_ISSUES: "Last Updated: 2025-10-12", 10 open planner/eval test issues — [docs/OPEN_ISSUES.md](docs/OPEN_ISSUES.md)

### Inferences
**Exists:** intent docs for bots, the ontology and D-276. **Partial:** architecture doc stale (pre-bots). **Missing (inference):**
- No doc states the target flow (creative → winners study → cheat sheet → launch → ad-level management → scale). The closest are the Launch form (D-278) and Campaign Pilot (2026-12-11).

### Gaps
- `/opt/seleric/ssot-docs/docs/DECISIONS.md` (the D-number log) was not read.

---

## Q9. Recent git history themes (last 60 commits on agentic-ai)

### Takeaway
The direction is clear: Campaign Pilot as a generic, scope-driven bot (Dec 11–16); propose-only autonomy after a short auto-execute phase; a decision ledger and tracking (D-268/D-274/D-280); a launch flow from SOP guides (D-267/D-269/D-278); Marketing pages; the hot-path SQLite refactor; profit meters (D-281/D-283).

### Cited Findings
- Pilot: c126cdb "Campaign Pilot bot: one bot runs TH-554-AVOCATNIPTOY-9DEC-PMF end to end"; a75cc31 live state in code; 946863c "scope lives on the bot row"; b803735 "Campaign Pilot is a generic template"; 46beb15 "Create API takes a Campaign Pilot's scope (campaigns + ceiling)" — `git log --oneline -60`
- Autonomy: 60e04ac "Auto-execute Campaign Execution cuts and pauses behind the freshness gate" → f31f0bd "Campaign Pilot: propose only — every change, stop-rule pause included, waits for a person"
- Stop rules: 741e299 "Stop rules follow each campaign's own numbers"; c997d51; 4930a8a
- Typed results: c99cb1d "Bots hand over a typed run result instead of prose the code parses"; 1aaa6b6 "Bot limits live in config once"
- Launch: d775381, f38b8ec (D-269), 0e54e90 "bot ad actions, planner phase 2, campaign upload"
- Ledger/UI: 1c7fdef (D-268), 6fa00a4/e4a3d86 (D-278/D-280 "Did it work verdicts"), 635dbb6 (D-276)
- Infra: 9ea4cdc "Hot path refactor: SQLite-backed real-time attribution"; 7e98d48 one shared MAD statistic; b41bbf6 currency-aware budgets
- causal-scm branch (separate): profit bridge, causal graph page, diagnosis on the reviewed graph — `git -C ~/work/agent_causal log`

### Inferences
- The team has been moving toward more code-decided facts (live state, stop rules, limits in config, typed results) and away from model-parsed prose. That direction fits an ad-level autonomous loop.

### Gaps
- None material.

---

## Q10. Gap table against the target flow

### Takeaway
Monitoring, guardrails, approval, the ledger and launch plumbing are strong. The biggest gaps are (a) a historical winner/lever study and cheat sheet, (b) ad-set/ad-level action plumbing in the report, ledger and auto-apply paths, with the campaign-pause stop rule replaced, (c) launch-age-aware baselines for new ads plus leading-indicator decline detection, (d) a scale-on-signal loop with caps that allow scaling, and (e) identified causal effects (needs experiments or a budget series).

### Cited Findings
| Target step | Exists (path) | Partial | Missing |
|---|---|---|---|
| 1 Take a creative | Chat/Launch upload → blob store → Meta creative ([creatives.py](src/seleric_swarm/services/creatives.py), [Launch.tsx](office-ui/src/components/marketing/Launch.tsx)) | Launch always means a new campaign | Add creative to an existing ad set; creative attribute extraction |
| 2 Study winners and levers | Warehouse dims (creative_type, ad_format, objective, age/gender, product_ads) ([Core dimensions/core.yaml](../Seleric_Agent_Core/catalogue/dimensions/core.yaml)); `audit_entities`; diagnostics skill | Generic analysis only; product = campaign-name label | Winner-mining module; targeting-config history; calendar not used outside forecasting; experiments registry empty |
| 3 Cheat sheet | SOP docs in Hindsight via `search_brand_documents` ([hindsight.py](src/seleric_swarm/services/bots/hindsight.py)) | Hindsight memory keeps only calm verdicts | Cheat-sheet artifact (schema, store, versioning, link to launch) |
| 4 Launch | Multi-step proposal campaign → ad set → creative → ad, SOP-planned, one approval ([meta_ads_actions.yaml](config/bots/skills/meta_ads_actions.yaml), [proposals.py](src/seleric_swarm/services/bots/proposals.py)) | Creates capped at `META_MAX_BUDGET_MINOR=100000` (₹1,000/day, set in Core .env) ([Core policy.py:33-62](../Seleric_Agent_Core/src/seleric_mcp/ads/meta/policy.py)) | Launch-to-pilot handoff (auto-create a Pilot scope for the new entities) — not found |
| 5 Monitor vs launch-aware baselines | 5-min rules, nightly p10/p50/p90, weekday-aware, account hour curve, launch-today pacing, 3-day learning guard ([live_monitor/](src/seleric_swarm/services/live_monitor/)) | Parent/default fallback for new entities | Hours-since-launch trajectory baseline; per-entity hour curves |
| 6 Changes only at ad set / ad | MCP tools for ad set/ad budget and status, all accepted by chat `propose_ad_change` ([proposals.py:34-40](src/seleric_swarm/services/bots/proposals.py)); live-monitor `pause`/`budget_down` at ad set/ad ([adapters/meta.py:476-483](src/seleric_swarm/services/live_monitor/adapters/meta.py)) | `auto_hold` allows ad pauses for Pilot | Report → calls, ledger, auto-apply are campaign-only ([proposals.py:383-413,660-700](src/seleric_swarm/services/bots/proposals.py)); stop rule pauses the campaign ([config/live_monitor.yaml:79-90](config/live_monitor.yaml), [proposals.py:808-820](src/seleric_swarm/services/bots/proposals.py)) |
| 7 Detect decline before losses | ctr_drop, creative_fatigue, cpa_above_allowable, spend_no_purchase with Bayesian priors; Poisson impact reads | Threshold rules; order data lags 40–95 min | Leading-indicator / change-point model on ad profit trajectory |
| 8 Scale profitable ads on a signal | `scale_candidate` (campaign/ad set, P(ROAS above 1.3 × break-even) ≥ 0.8); peer_meter Good/Bad per ad; planner solver (shadow) | `budget_up` only at campaign/ad set; +10% per raise and no raise may end above ₹1,000/day (MCP cap), so entities already above ₹1,000/day cannot be raised; scale is propose-only | Ad-level scale action (duplicate into a scale ad set, or raise the ad set budget) with ledger; no duplicate tool in Core |
| 9 Causal driver graph | Reviewed priors (Core), diagnosis engine (main), SCM + profit bridge (branch) | Branch not merged or deployed; 48 edges unreviewed | Identified spend/creative effects; budget series; experiments |
| Governance | Named-approver list, propose-only policy, kill switches | No login (B9) | Owner approval for any autonomy (policy, not code) |

### Inferences
- Smallest-change reading (inference): extend existing seams rather than adding engines. Add ad-set/ad branches to `calls_from_report`, `decisions.kind_of`/`target` and `auto_hold`. Add an ad-set-level stop rule in `live_monitor.yaml` (the rule schema already has `level`). Add a winners-study tool beside `bot_eda`. Add a launch-age dimension to `baselines.compute`.

### Gaps
- Live data checks (how many ads or ad sets per campaign, ABO vs CBO share) were not run, by instruction. They would size the ad-set-level work. The stop-rule comment notes it "Needs a campaign-level daily budget (CBO)" ([config/live_monitor.yaml:78](config/live_monitor.yaml)).
