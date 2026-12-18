# 14. Analytical engines

All engines are pure calculation over series that a toolset has already fetched through the certified Core path. Nothing in the engines names a metric, dimension, value or business threshold; the catalogue supplies lineage and structure.

## 14.1 Diagnosis: "why did it change?" (`toolsets/diagnosis.py`, `causal/diagnosis.py`, `causal/dowhy_service.py`)

**Division of labour.** The toolset `diagnose_metric_change` plans candidates from catalogue metadata (the outcome's `formula.depends_on`, ratios built on it, segments by dimension), fetches about two months of daily history per candidate through the same path as `metrics_query`, writes evidence, and passes the series to the engine. Fetching and calculation are one tool call because handing hundreds of evidence ids through the model corrupted them.

The engine reports four layers separately so an arithmetic decomposition is never presented as a behavioural cause:

| Layer | Question | Method |
|-------|----------|--------|
| 1. Event | Is the change real? | The event is compared with the same weekday in recent weeks (outlier weeks skipped), judged against a robust day-of-week plus trend fit (`fit_calendar`, Huber). `Referencer` builds level-adjusted same-weekday references; `SeasonalProfile` measures normal deviation on a log scale with median/MAD over windows that touch no abnormal day. A change inside normal variation is reported as such |
| 2. Decomposition (what changed) | Which accounting parts moved? | Candidates from catalogue lineage in both directions, accepted only when the data verify them day by day (`Y = k × Π X_i^e_i` with constant `k`); additive bridges found by `discover_bridge_tree` (signed sums of up to six terms, meet-in-the-middle over random projections, each accepted only if it reproduces the metric on every history day); the change is split with exact, order-independent **Shapley values** (`shapley`); approximate rate chains (`metric ≈ k × rate × base`) are reported as approximate |
| 3. Localisation (where) | Which segments? | Segment decomposition over catalogue dimensions: additive metrics split exactly; a rate splits into a mix effect and a within-segment rate effect (where Simpson's paradox shows); a ratio of two sums splits exactly; each dimension's segment-specificity is compared with the specificity a normal day shows, and identifier-like dimensions are ignored |
| 4. Drivers (why) | Which upstream candidates, with what evidence? | DoWhy on an explicit time-series DAG (`estimate_time_series_effect`): calendar and lagged pre-treatment variables only, HAC intervals, refuters plus temporal-precedence tests. Contribution = effect × how far the driver itself moved from its reference |

Driver classification is rule-based and conservative: `supported_cause` (identified effect, confidence interval excludes 0, every refuter passes, the driver moved at the event in the explaining direction, and past driver values predict the outcome while the reverse does not); `likely_contributor` (same, but direction rests on an assumption); `correlation` (adjusted effect indistinguishable from 0, a placebo refuter fails, or the outcome feeds back into the driver); `insufficient_evidence`. A driver in lockstep with the outcome's own unit count is treated as a measurement of the same events, not a cause (`unit_count_metric`, `_lockstep_correlation`). `DoWhyService` requires a registered causal question; any failure raises `DoWhyUnavailable` so the caller falls back to a metadata-only audit.

Fixes from the live RCA re-check of 2026-11-26 (D-247): an outage day is never used as the reference; no bridge is built through lines that are themselves built on the outcome's twin; short compare windows are sized against daily noise; idle days are handled (`test_diagnosis_idle_days.py`). The reviewed causal graph and SCM what-if live on the unreleased `causal-scm` branch (3.6).

Output: `DiagnosisReport` with a headline, exact bridge lines reconciled to the total, narrative sentences in the outcome's own units, and the driver findings.

## 14.2 Exploration: "what is worth knowing?" (`toolsets/exploration.py`, `exploration/`)

`space.py` plans the subspace (metrics × dimensions) from catalogue metadata; `engine.py` runs a batch of hypothesis tests:

| Test | Scope |
|------|-------|
| `period_change` | each metric's window against the previous window, judged against window-to-window moves in its own history |
| `trend`, `change_point` | each metric's fetched daily history |
| `distribution_shift` | each additive metric × dimension: Adtributor explanatory power plus surprise over the window change |
| `outstanding` | one segment far larger than the rest predict |
| `co_movement` | day-to-day changes across metrics, skipped for pairs the catalogue already relates (lineage or the same units measured twice) |

Every test yields a p-value under its own null; Benjamini–Hochberg across **all** tests (not only the reported ones) holds the false-discovery rate at `EXPLORE_FDR` (0.10, a constant in `toolsets/policy_config.py`); survivors must clear a practical-size floor and are ranked by `kind prior × impact × significance`. Each insight carries typed `follow_ups` (a registered tool and arguments) so a later turn can drill into the segment or diagnose the move. All insights are observations except co-movement, which is an association; none is a cause. `_dedupe` keeps one insight per movement.

## 14.3 Composition (`toolsets/composition.py`)

`break_down_metric` walks a metric's catalogue `formula.composition` tree (for example net profit = contribution margin − ad spend), fetches every line in one query per period on the metric's own view and basis, and checks the reconciliation itself, so breakdowns, waterfalls and period bridges never mix bases.

## 14.4 Forecasting (`toolsets/forecasting.py`, `forecasting/`, `chronos/`)

```mermaid
flowchart LR
  P[forecast_metrics: metric ids, horizon] --> PL[compile_forecast_plan]
  PL --> G1[gates: eligibility and temporal gates with reason codes]
  G1 --> FR[feature frame: history, calendar, known-future and past covariates, masked data incidents]
  FR --> SEL[selection: driver that conditions the level, kept only if it beats the baseline in a rolling-origin backtest]
  SEL --> ENG[engine router ladder]
  ENG --> CAL[calibration: horizon-total bands from rolling-origin errors]
  CAL --> ART[ForecastArtifact]
```

- **Policies:** `config/forecast_policies.yaml` (defaults: daily grain, `context_days` 1,095, `min_history_days` 120, `cutoff_lag_days` 2, `max_horizon_days` 90, quantiles 0.1/0.5/0.9, provisional `folds` 4 with engine `chronos-2-small`), `forecast_features.yaml`, `calendar_in.yaml` (Indian calendar effects), `data_incidents.yaml` (known outages masked), `prediction_policies.yaml`, `skeptic_policies.yaml`, `model_registry.yaml`.
- **Ladder (`engines.py`):** approved bundle engine (preferred) → provisional univariate Chronos with calendar → ETS if an approved ETS model id exists → `ForecastUnavailable` with reason codes. `SeasonalNaiveEngine` is the baseline. Chronos runs as the separate service in `chronos/` (`CHRONOS_BASE_URL`).
- **Quality machinery:** `backtest.py` (offline rolling-origin backtest and bundle promotion, writes `reports/forecasting/<date>/<target>.json|.md` and proposes a YAML bundle for human approval), `bakeoff.py` (feature-set bake-off: calendar vs none, then each candidate past covariate, then a second covariate; a feature stays only if it lowers held-out error), `calibration.py`, `gates.py`, `score.py` (scores stored forecasts against matured days; run daily by the cron).
- Only the `ForecastArtifact` supplies numbers to the answer.

## 14.5 Domain health and business state (`services/domain_health`, `services/business_state`)

`business_state` computes per-metric features (period delta, rolling means, anomaly detectors in `detectors.py`) over daily series according to `config/business_state_profiles.yaml`. `domain_health` resolves the metrics of each domain (`config/domain_health_profiles.yaml`, overridable by users through the monitoring API) into snapshots and judges the latest value (`judge.py`): change is reported in the unit that fits the metric's shape (percent for additive metrics, percentage points for ratios, absolute for signed ones); severity requires the move to go the metric's bad way, and a metric without `direction_bad` can only be watched, never alerted; the band accounts for weekday seasonality and does not go below zero for metrics that cannot be negative.

## 14.6 Target monitoring (`services/monitoring`)

`evaluate()` is pure: one metric, one day, against a band (`floor`, `target`, `ceiling`).

| Concept | Rule |
|---------|------|
| `MetricDef` | `metric_id`, `direction_bad` (`up`, `down`, `both`, `none`), `eval_window` (`day` or `trailing_7d_pooled`), `kind` (`catalogue` or `ratio` with numerator, denominator, weight ids), `settles_after_days` |
| Pooled ratios | A ratio is judged on pooled parts (sum of numerator over sum of denominator across the window), never on an average of daily ratios |
| Status | `classify`: for `down` metrics `below_floor` then `below_target`; for `up` metrics `above_ceiling` then `above_target`; for `both`, floor and ceiling; the good side of a one-way metric is reported as info, never as a breach; `ok`, `untrusted`, `no_data` also exist |
| Severity | `severity_of`: hard breach of the bad side is `critical`, soft breach `warning`, good side `info`; `both` metrics give `warning`; a day explained by a recorded known period is lowered to `info` and carries `explained_by` |
| Provisional data | Days younger than `settles_after_days` before the latest data day are `provisional` |
| Trust gate (`GateConfig`, `config/monitoring.yaml`) | `bulk_return`: a day whose closed returns exceed `return_max_share` (0.25) of that day's gross sales; metrics that settle late are untrusted that day. `spend_collapse`: spend below `spend_min_share` (0.25) of the median of the prior `spend_lookback_days` (14) days with at least `spend_min_history_days` (7) of history; reported on its own and does not set business metrics aside because the fall in orders that follows is real. Days already flagged are excluded from the baseline so a long outage does not become its own normal |
| Pooling | `pooling.window_days` 7 |

Persistence: tables of schema `monitor` (chapter 18): `metrics`, `target_versions`, `evaluations`, `findings`, `finding_events`, `labels`, `known_periods`. The runner reads `monitor.metrics`, `monitor.targets_current`, `monitor.known_periods`; writes evaluations, findings and finding events. API: `/v1/monitoring/*` (chapter 17).

Seventeen `direction_bad` values are still set in `config/domain_health_profiles.yaml` until the Core catalogue ships them (GAP-11).

## 14.7 Live ads monitor (`services/live_monitor`)

A platform-neutral rules engine over the live Meta tree. Adapters normalise a platform into entities (account, campaign, ad set, ad) with their attributes and today-so-far metrics (`core/model.py`); rules read only those. `engine.py` is pure, so the same code runs live, in the dry-run API and in the backtest.

| Part | Rule |
|------|------|
| Cadence | `runner.py` loops every 5 min; each rule declares `5m`, `1h` or `daily`. Structure cache 30 min; a structure read more than 15 min apart from the performance read freezes performance rules (D-290) |
| Rules | 8 **compliance** rules (status not active, review issues, missing campaign label, missing Instagram placement, wrong pixel or event, existing-customer cap, attribution window, missing display link or headline; setup rules apply only to campaigns matching the tenant's `compliance_name_pattern`) and 13 **performance** rules (spend pacing, spend with no purchase, CPA above allowable, ROAS below target or break-even, CPM spike, CTR drop, creative fatigue, landing break, conversion drop, tracking gap, delivery stall, learning limited, scale candidate). Custom rules are condition lists (`field op value`, joined by all or any) with references such as `{"ref": "guardrail.allowable_cpa", "multiply": 1.5}`, interpreted, never evaluated as code (`core/conditions.py`) |
| Statistics | Purchases are a Poisson process in spend; the prior is a Gamma with the parent's historical rate and the weight of `prior_events` (2) purchases, so a new ad with one purchase on ₹300 is pulled toward its ad set. A ratio rule fires only when the probability beyond the line is at least `stats.confidence` (0.8). Ads younger than `learning_min_age_days` (3) are in learning (`core/stats.py`) |
| Baselines | Nightly per entity: p10, p50, p90 of daily values over 14 days (weekday-aware, at least 5 days), plus the account's hour-of-day curves for spend and impressions over 28 days (`baselines.py`) |
| Guardrails | Nightly: finance break-even ROAS converted to Meta's scale (`be_roas_platform = be_roas_net × meta_aov / net_aov`), target ROAS = 1.3 × break-even, allowable CPA; manual values when finance data is missing (`guardrails.py`) |
| Findings | Reconciled per tick (open, update severity, resolve) in `monitor` tables; narration only on a state change, quiet hours 23:00–08:00, cooldown 2 ticks, at most 20 narrations a tick (`narrate.py`) |
| Diagnosis | Deterministic gates and artifacts only; cause, bullets and recommendation come from a bot's signal run (`diagnose.py`, `bots/finding_handoff.py`). No bot has a signal trigger on 2026-12-18 (GAP-18) |
| Actions | Each rule lists allowed actions (`pause`, `budget_down`, `budget_up`, `set_label`, `add_ig_stream`, `swap_creative`, `open_agent`). Budget actions move by `budget_step_pct`, raise at most `max_raise_pct`, never below `min_daily_budget_minor` or above `max_daily_budget_minor` (`adapters/meta.py`) |
| Configuration | `config/live_monitor.yaml` defaults plus one saved, versioned, validated document on the shared volume; the configuration page is drawn from the registry schema, with no rule-specific UI code (`core/schema.py`, `/v1/monitoring/live/*`) |
| Backtest | `backtest.py` replays the last N days of Meta insights, evaluating at 18:00 local with each day's spenders as the tree; compliance rules that need live Graph fields are skipped |

## 14.8 Shadow planner and meters (`services/planning`)

| Part | Rule |
|------|------|
| Records | Goals, agent objectives (A06 Marketing) and planning policy live in Agent Core `catalogue_src/objectives.yaml`, read through `catalogue_get_objectives` (`records.py`); hand-entered figures and plans are append-only (`store.py`) |
| Meters (`a06.py`, `meters.py`) | Each metric against its goal and its own history (at least 14 comparable periods, 6 same weekdays), banded Excellent, Good, Moderate, Bad, Critical; composites; whether the agent can meet its share of the company goal. The bot, its report, the API and the planner call the same function |
| Decide (`decide.py`) | Pure: a frozen snapshot of facts gives one plan, so a stored plan replays exactly and later edits cannot change what was decided. Expected gains use the Gamma posterior of each campaign's order rate; a bad case assumes every campaign does badly at once. Assumptions are stated on the plan |
| Solver (`solver.py`) | Chooses the combination of budget changes (raise, reduce, reallocate; one change per budget owner) worth making under the limits every campaign shares: cash, stock, dispatch and the ad budget. `None` means unknown, and an unknown limit blocks any change that needs it |
| Run (`run.py`) | Collects facts read-only, decides, records. It loads no write module and can call no write tool. `--scheduled` runs only with `BUSINESS_PLANNER_ENABLED=true` |
