# Hardcoded analysis in the Seleric agent and bots (2026-12-17)

Question: which analyses are fixed in code rather than done by the model, and can the agent and bots handle any tool or
data they are given, above all by running python in the sandbox over a file, a fetch or data handed to them?

Short answer: **not yet.** The sandbox (`run_python`) is well built and safe, but it only reads rows from the
semantic-layer query tools. Uploaded files never reach it. Most other tool outputs can't reach it either. Its results
can't be charted, tabled or exported. Around it sit about a dozen fixed analysis engines, and the prompt tells the
model which engine to use for which kind of question.

## 1. What the sandbox can and can't do today

| Capability | Status | Where |
|---|---|---|
| Run model-written python (numpy, pandas, scipy, statsmodels) in an isolated child process | Yes | `toolsets/sandbox.py`, `sandbox_child.py` |
| Read `metrics_query` / `metrics_drilldown` / `build_dataset_query` rows | Yes | `agent/mcp_toolset.py:48,600,699` |
| Read live ad reads (`meta_*`, `google_*`) and `bot_eda` | Yes, but only those ads tools (`ADS_READ_TOOLS`) | `mcp_toolset.py:675,699` |
| Read any **other** MCP tool output (a catalogue result, any non-query tool added later) | **No.** It is never written as evidence | `mcp_toolset.py:699` |
| Read the raw rows a helper fetched (`diagnose_metric_change`, `explore_data`, ...) | Yes, but only by calling `run_python` with no `query_ids`. That loads every evidence row in the mission | `sandbox.py:270` |
| Read a helper's **computed** result (labels, decomposition, forecast values, the `break_down_metric` table) | **No.** Only its summary text reaches the model | `local_tools.py` `_view`, `state.tables` |
| Read a **user-uploaded file** (CSV, JSON, PDF, text) | **No.** Uploads are scanned and stored, then only images and videos are mentioned to the model (as ad creatives). The file is never copied into WORKDIR | `api/conversations.py:2135-2151`, `services/creatives.py:115` |
| Read a CSV once it is in WORKDIR | **Yes (tested):** `pd.read_csv("t.csv")` works in the real child. `import csv` is blocked. `openpyxl` is installed, so `pd.read_excel` should work (not tested) | `sandbox_child.py` |
| Upload xlsx | **Blocked.** The settings default and `.env.example` leave out the xlsx MIME type (the deployed `.env` doesn't set it), though the blob store's own default includes it | `config/settings.py:49`, `bootstrap.py:97` |
| Compute over bot context blocks (PLAN FIGURES, LIVE STATE, DECISIONS) | Only by retyping them into the script. They are prompt text, not evidence, so the result cites nothing and grounding can't trace it | `services/bots/contexts.py`, `worker.py:310-345` |
| Chart, table or xlsx a **computed** result | **No.** `show_chart` turns a finding back into the raw evidence it cites; `show_table` and `build_report_xlsx` take only fetched query ids | `toolsets/analytics.py:367`, `agent/report_tools.py:502` |
| Make its own plot (matplotlib) | No. Not on the import allowlist | `sandbox.py:58` |
| `csv`, `io`, `openpyxl` | Not on the allowlist (inferred from the list, not tested) | `sandbox.py:58` |
| Scratch files carried into a follow-up question | **No.** WORKDIR is keyed by `mission_id`, and every message gets a new one | `sandbox.py:_workdir`, `api/async_missions.py:71` |
| Calls per turn | 10 (`max_python_calls`). Bots don't raise it | `agent/dependencies.py:60`, `worker.py:216` |
| Literal guard | A script that types in a number equal to a fetched value (≥1000 or fractional) is refused. This is right as a guard, but it also blocks a target or threshold the user typed that happens to match | `sandbox.py:121` |

## 2. Inventory of fixed analysis (calculation and decision code only, not plumbing)

| Engine | File(s), approx. lines | Who runs it | What is fixed in code | Could `run_python` do it today? |
|---|---|---|---|---|
| Why-did-it-move diagnosis (same-weekday baseline, decomposition, segments, DoWhy drivers, labels) | `causal/diagnosis.py` 3029, `causal/dowhy_service.py` 698, `toolsets/diagnosis.py` 1677 | Agent tool; the prompt **requires** it first for why-questions | Baseline method, windows, label thresholds, candidate plan | Partly. DoWhy isn't on the allowlist; the statistics are |
| Exploration ("anything unusual?") | `exploration/` + `toolsets/exploration.py` ~1260 | Agent tool | Subspace plan, insight scoring | Yes, given the rows |
| Forecasting (Chronos, backtest, bake-off, gates) | `forecasting/` + toolset ~5850 | Agent tool; bots through `day_forecast` | Engines, horizon, gates | No. The model weights live outside the sandbox. Keep this as a tool |
| P&L composition / waterfall | `toolsets/composition.py` | Agent tool | Reads the catalogue's `formula.composition` | Yes. It's a signed sum |
| Entity audit (ROAS, spend with no orders, concentration, best/worst with enough orders) | `toolsets/entity_audit.py` | Agent tool; the prompt **requires** it after performance queries | Role picking, the "enough orders" cut, wording | Yes |
| Bot EDA (where today sits by hour, p10/p50/p90 bands, drivers, funnel, fatigue) | `services/eda.py` 451 | Bot tool. The worker flags runs that skip it, and `settle()` gives the code's own verdict on signal runs | `COVERAGE=0.02`, fixed measure lists, `TOP_K`, banded rules | Yes, given the rows |
| **Campaign Execution day plan** (forecast basis, cap, opening share, cushion, weights, checkpoints, campaign actions, SKU windows) | `services/bots/plan.py` 961 | Bot pre-run context, before the model starts | `DEFAULTS`: `cap_pct 0.40`, `opening_share 0.80`, `cushion 5000`, weekday weights `0.5/0.25/0.25`, checkpoints `11/14/17/20`, `sales_platform shopify`, the action **wording** | Yes for the arithmetic. It was moved into code after a bad model sum (2026-12-07) |
| Decision tracking (what changed since the last brief, Poisson impact read, status) | `services/bots/tracking.py` 536 | Bot pre-run | Diff rules, Poisson test, status wording | Yes |
| Campaign/ad meter (Good/Average/Bad from profit per ₹) | `services/bots/peer_meter.py` 222 | Bot tool / UI | Break-even bands (`good_at 0`, `bad_below -0.50`), profit model | Yes |
| Same-hours comparison (today and yesterday over the same complete hours), attached automatically | `agent/live_rows.py:129-160`, called from `mcp_toolset.py:677-683` | Every `meta_insights_live` call whose window reaches today. The toolset makes an extra hourly fetch the model never asked for | Totals only (no per-campaign split), the cut at the running hour | Yes, given the hourly rows. Added after a −35% vs −11% misread (2026-11-21) |
| Live-finding diagnosis | `services/live_monitor/diagnose.py` 159 → `finding_handoff.py` | Cron / bot signal runs | "Deterministic gates" written onto findings | Partly |
| Today-page pace | `services/bots/today_settings.py`, `hot_store.py` | UI | Daily goal, rolling-average window | n/a. Dashboard |
| Pilot live state | `services/bots/pilot_state.py`, `live_state.py` | Bot pre-run | What counts as "delivering", the change log | Not analysis. It's a fact read. Keep it |
| Result checks (budget step %, floor, ownership) | `services/bots/report.py` | Bot `submit_run_result` | Step and floor checks | Guard. Keep it |
| Live monitor rules (performance, compliance), baselines, guardrails | `services/live_monitor/rules/*`, `baselines.py`, `guardrails.py` | Cron every 5 min | Thresholds are params, with defaults "from brand 20 history" | n/a. Rule-based alerting is fine |
| Targets / domain health / business-state detectors | `services/monitoring/`, `domain_health/`, `business_state/` | Cron, plus `business_snapshot` | Floor/target/ceiling, judge rules | n/a. Alerting |
| Shadow planner (A06 meters, solver) | `services/planning/` ~1190 | CLI / scheduled | Solver, policy | n/a. Not on the agent path |
| Visual choice (KPI cards, table, chart by shape) | `agent/present.py`, `auto_chart.py`, `analytics/visualization.py` | After every answer | Shape → visual rules | n/a. This is presentation |
| Grounding (every figure checked against tool results) | `agent/grounding.py` | After every answer | Matching rules | Guard. Keep it |

Leftover: `src/seleric_swarm/diagnosis/` has only empty subfolders (no `.py`). Git doesn't track it, so it is a local leftover.

## 3. Prompt-level routing (hardcoding done in prose)

`prompt_library/behaviour/helper_tools.md` picks the method for the model:
- Why-questions: call `escalate` and `diagnose_metric_change` first, then use queries "to confirm, not to replace it".
- Performance questions: **never** diagnose first. Run ONE `metrics_query` by entity, then `audit_entities`, then write in a fixed analysis form.
- Row-level/pairwise: catalogue → `build_dataset_query` → `run_python` "in the NEXT turn".
- Bots: "Compute every derived figure with run_python". But the plan figures are already computed in code and handed over as text.

These rules work, but they make the model follow a decision tree instead of choosing a method.

## 4. Two kinds of hardcoding: treat them differently

**A. Guards added after dated incidents.** Grounding, the literal refusal, `pilot_state`, the result-tool checks, and
`plan.py` figures (added after the 2026-12-07 product-split mis-sum). These exist because the model got numbers wrong.
**Keep them, but as verifiers:** let the model do the analysis in the sandbox, then let code check it (reconcile totals,
grounding, ownership). Don't drop them back to "trust the model".

**B. Business constants and method choices in code or prompt.** `plan.DEFAULTS` (weights, checkpoints, action wording,
`shopify`), the INR/₹ default in `audit_entities`, brand-20 rule defaults, `eda` measure lists, meter bands, and the
routing in `helper_tools.md`. Move these to per-brand config, data or the catalogue. In the sandbox the model can then
take them as inputs.

## 5. Recommended changes, generic and ranked (proposals: bot changes need approval)

1. **Uploaded files → sandbox.** pandas already reads a CSV in WORKDIR (tested), so most of the fix is plumbing: when
   a message carries READY+CLEAN CSV, JSON, text or xlsx attachments, copy them into the turn's WORKDIR and list their
   names, columns and first rows to the model (the way `creatives.describe` does for images). Add the xlsx MIME type to
   the settings default and `.env`. Optional: add `csv`/`io` to the allowlist. PDF text extraction is a separate step.
   Values from a file aren't fetched evidence, so grounding needs to treat a file-derived result as citable.
2. **Any tool result → evidence.** Write every tabular MCP result (not only `QUERY_TOOLS` + `ADS_READ_TOOLS` + `bot_eda`)
   as evidence under a query id. Also give the helpers' **computed** tables (`diagnose`, `forecast`, `break_down`,
   `explore`) a query id, so the model can work further on them. Their raw rows are already readable.
3. **Sandbox output is a first-class result.** Register a `run_python` result (a list of dicts) as a query id, so
   `show_chart`, `show_table` and `build_report_xlsx` accept it. That closes the loop between computing a ranking and
   showing it.
4. **WORKDIR per thread, not per mission.** Key it by thread id (bots: by bot id). Follow-ups and the next scheduled
   run can then reuse files. The 3-day pruning already exists.
5. **Bot context blocks as rows.** Write PLAN FIGURES / LIVE STATE / tracking as query-shaped evidence as well as text,
   so the model can compute over them instead of only quoting them.
6. **Turn method routing into advice.** In `helper_tools.md`, describe what each engine is good at and let the model
   pick. Fallback: `run_python` over the fetched rows.
7. **Constants to config.** Move `plan.DEFAULTS`, the meter bands, the `eda` measure lists and the currency to
   per-brand config. Retire the parts of `plan.py`/`eda.py` whose arithmetic the sandbox can do, once a reconciliation
   check covers them.
8. Make `max_python_calls` part of the bot policy (a standing review needs more than 10). Delete the empty
   `diagnosis/` folders.

## 6. Live findings (missions + bots, last 7–14 days, read-only DB)

Scope: 1,035 missions in 14 days (completed 803, failed 179, partial 53); 107 bot runs in 7 days.

| # | Finding | Evidence | Kind |
|---|---|---|---|
| 1 | The literal guard in `run_python` refuses mostly legitimate constants. Its tolerance is an absolute ±0.005 for small values, so round thresholds collide with some fetched value | ~102 refusals; top literals `0.4` ×54 (the plan's cap), 3000, 1000, 4000, 4800, 0.5, 0.02. Only a handful were real typed-in values (39182, 26942.7) | Bug, wasted steps |
| 2 | The sandbox blocks timezone data | 7× `PermissionError: reading '/usr/share/zoneinfo/UTC'` (pandas tz ops) | Bug |
| 3 | Scripts crash on `None` values in evidence | 7× `TypeError ... NoneType` | Behaviour (docs) |
| 4 | The model asks for hourly data on day-only views | ~90 `Granularity 'hour' is not available` errors (pnl, ad_pnl, finance, product_profit) | Behaviour, wasted calls |
| 5 | Wrong field names in live Meta reads | 17× `link_clicks` / `daily_budget is not valid for fields param` | Behaviour, tool schema |
| 6 | `audit_entities` fails for bots | 45 of 48 bot calls returned "Nothing to audit" | Bug or misuse, to investigate |
| 7 | Some PDF tables crash the PDF build | 7× `Invalid value provided width=…: effective page width` (`report_tools.py:385`: the loop stops at page + 0.1) | Bug (file also has someone's uncommitted edits) |
| 8 | Arithmetic written in the answer text, not in python | 53 partial answers (UNVERIFIED_FIGURES), e.g. "figures you calculated in the text" | Behaviour |
| 9 | Campaign Execution almost always says action needed, and code keeps overriding the model | 97 of 106 runs action_needed. ~370 "Added '<campaign>': Reduce signal, missing from the list" notes; the same campaigns 20–34× a week | Behaviour, alert fatigue |
| 10 | Bots skip their EDA | 82 of 106 runs "did not read its EDA" | Behaviour |
| 11 | Bots barely analyse | 106 runs: run_python 3 calls, metrics_query 5; average 2 tool calls per run (figures come in as pre-computed text) | Behaviour |
| 12 | Checkpoint runs wait for settled data | 61 requeues a week (10 min each) | Bottleneck |
| 13 | No circuit breaker on an LLM outage | 2026-12-05/06: 156 bot missions failed with APIError while schedules kept firing | Resilience |
| 14 | Artifact store growth with no retention | `v3_artifacts` 3.4 GB, about 1M evidence rows in one week; no pruning code found | Bottleneck |
| 15 | Chat timeout limits deep analysis | `MISSION_TIMEOUT_S=420` leaves about 330 s for a deep turn | Config decision |

Fixed and deployed 2026-12-17 (overlay, rollback tag `rollback-20261217-sandbox-fixes`): #1 the literal guard ignores round
constants (fewer than three significant digits); #2 the sandbox may read `/usr/share/zoneinfo`; #6 `audit_entities` picks roles
by catalogue label + unit when the ids aren't listed (ad P&L view); #3 a `None` hint on errors, plus docs.
#7 (PDF width) was already fixed on 2026-12-05 (`2fb0df3`); every failure predates that.

## 8. Round 3 (2026-12-17, owner decisions)

| # | Item | Done |
|---|------|------|
| 15 | Chat deep turns cut at ~330 s | MISSION_TIMEOUT_S 900, drain 960, recovery stop grace 17 min. Deployed. |
| 14 | v3_artifacts growth | 30-day retention of raw evidence (`persistence/retention.py`, daily in recovery). Answers, findings, charts, turn records kept. Deployed; first pass removed ~395k rows from each evidence table. Disk space is reused, not returned (VACUUM FULL not run). |
| 12 | Checkpoint requeue | No wait: the H:30 run decides on the last complete hour and says the next update confirms the H check. Deployed to bots-cron. |
| 12b | Hot path for today's hours | live_orders `gross_revenue + total_discounts`, exchanges out, equals Cube `total_sales` in 35/35 hours (orders 34/35). Spend and sessions are already the same tables. The cut is held by paid-media's 60-min settle, so the hot path cannot bring the checkpoint hour forward. Not wired. |
| 9 | Repeated unapplied recommendations | Causal loss not computable (spend -> profit unidentified). Attributed check for 16 Dec: 3 of 7 repeated campaigns had zero spend; the 4 "reduce" campaigns returned net +Rs 1,405 attributed after 09:00. |
