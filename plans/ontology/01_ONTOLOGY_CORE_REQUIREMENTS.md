# 01 — Ontology core requirements (shared by every agent)

Status: DRAFT for owner review · 2026-12-02 · decision log D-263
Applies to: every agent A01–A40. The first agent built on it is A06 Meta Ads ([02](02_A06_META_ADS_PHASE1_REQUIREMENTS.md)).
Language: "shall" = required; "should" = expected unless a reason is recorded.

These are the rules every node, metric and meter follows, so that 40 agents can be added without 40 designs.
The owner's two briefs (D-263) are the source; numbers in them are placeholders until calibrated (§6).

---

## 1. Layers

The briefs describe the same stack two ways. This is the mapping used in all ontology documents.

| Layer | Brief A (7 layers) | Brief B (5 graphs) | Holds |
|---|---|---|---|
| L0 | Enterprise goal | Goal graph | Company targets for sales, profit and cash, per scenario |
| L1 | Business drivers | Goal graph | The equation terms that make up the goal (sessions, CVR, AOV, realisation, cost lines) |
| L2 | Department objectives | Goal graph | Objective per department, derived from L1 |
| L3 | Individual (agent / employee) objectives | Goal graph | Objective per agent or person, derived from L2 |
| L4 | Processes and activities | Dependency graph | The work, who does it, what it depends on |
| L5 | Atomic and composite metrics | Metric graph | Meters that say whether the work produces the outcome |
| L6 | Decision intelligence | Sensitivity + decision graphs | Rupee effect per change, allowed actions, when to escalate |
| — | Execute → measure → update | Feedback | Outcome scoring and learning |

"Phase 1" of an agent means **objective + metrics**: L0–L3 for its own chain and L5 for its own metrics. It is a build phase, not the layer L1 (business drivers) in the table above. It does not include cause walks, rupee response curves, the decision engine or learning ([02 §2](02_A06_META_ADS_PHASE1_REQUIREMENTS.md)).

## 2. Enterprise goal scenarios (L0)

C-1. The system shall hold goal scenarios as separate, named objects. Only one scenario is active at a time; the others stay available for what-if comparison.

| Scenario | Net sales | Net profit | Margin | Period | Source |
|---|---|---|---|---|---|
| G1 near-term | ₹3,00,000 / day (₹90 L / 30 days) from a ₹1 L / day baseline | ₹30,000 / day | ≥ 10 % | 30 days | Brief B §2 |
| G2 long-term | ₹5 Cr / month | ₹50 L / month | ≥ 10 % | monthly | Briefs A and B |
| Cash floor | bank balance never below ₹5 L | | | always | Brief A §1 |

Actuals, brand 20 (ClickHouse `serve.ssot_pnl_daily`, read 2026-12-02):

| Month | Net sales | Net profit (SSOT) | Ad spend | Orders |
|---|---:|---:|---:|---:|
| 2026-07 | ₹50.2 L | ₹7.1 L | ₹24.0 L | 2,641 |
| 2026-08 | ₹28.1 L | −₹9.3 L | ₹23.0 L | 2,139 |
| 2026-09 | ₹8.8 L | −₹9.5 L | ₹12.5 L | 1,293 |
| 2026-10 | ₹25.8 L | −₹2.9 L | ₹17.8 L | 1,589 |
| 2026-11 | ₹31.3 L | ₹1.5 L | ₹16.7 L | 1,634 |

November averaged about ₹1.04 L / day, which matches G1's baseline. G2 is about 16× November. Brief A's targets are therefore not usable as operating ranges today; G1 is the scenario to calibrate against first (owner to confirm, Q-C1).

C-2. SSOT `net_profit` is profit after ad spend and order-level costs. It does not include salaries, rent or other fixed costs. A "10 % net margin" goal needs those costs from finance (Q-C2). Until then the system shall label its profit as "SSOT net profit (before fixed costs)".

## 3. Node schema

C-3. Every node (goal, department, agent, employee, process, metric, composite) shall be stored as one record with the fields below. A node missing a required field is rejected at review.

| Field | Required | Meaning |
|---|---|---|
| `node_id` | yes | Stable id, e.g. `A06`, `A06.M.cpa`, `CM-005` |
| `node_type` | yes | goal · driver · department · agent · employee · process · metric · composite |
| `name` | yes | Plain-English name |
| `parent` | yes (not L0) | The node whose objective this one serves |
| `objective` | yes | One sentence with a direction and a number, e.g. "keep Meta CPA below contribution per order" |
| `objective_function` | agents | What is maximised or minimised, and subject to what |
| `owner` | yes | Accountable agent and/or person |
| `inputs` / `outputs` | processes | What it needs and what it produces |
| `metrics` | agents, processes | Atomic metric ids it owns (controllable) and watches (observable) |
| `composites` | optional | Composite ids it owns |
| `target` | metrics | Target value per active scenario, with how it was derived (§6) |
| `anchors` | metrics | Normalisation anchors (§4) with provenance |
| `dependencies` | agents | Other nodes it depends on or affects, with direction (L4 edges) |
| `hard_constraints` | agents | Conditions that may never be broken (cash floor, no spend on out-of-stock) |
| `decision_space` | agents | Allowed actions and their limits |
| `authority` | agents | propose-only · act-with-approval · autonomous (none are autonomous today) |
| `escalation` | agents | When it must hand off to a person or a parent agent |
| `frequency` | metrics | hourly · daily · weekly, and the period it is read on |
| `data_source` | metrics | Catalogue metric id, or table and column, plus freshness expectation |
| `confidence` | metrics, composites | Data sufficiency and calibration quality (§5) |
| `financial_impact` | later (L6) | ₹ per unit on net sales, profit and cash; blank in phase 1 |
| `learning_history` | later | Link to scored decisions; blank in phase 1 |
| `reviewer`, `reviewed_at` | yes | Who approved the record and when |
| `version` | yes | Bumped on every reviewed change |

C-4. Records are reviewed config, not code. No metric name, threshold or weight shall be hardcoded in engine code (standing rule, `feedback-no-hardcoding-regex`).

C-5. Where the records live is open (Q-C3): next to the catalogue in Seleric_Agent_Core (`catalogue_src/`), or in Seleric_Agent `config/`. A push to Agent_Core `main` deploys, so the work goes on a branch either way.

## 4. Meters

C-6. Every metric and composite shall produce a meter with **both** the raw value and a normalised risk score:

| Score | Band | Three-band name (A06 tables) | Meaning |
|---|---|---|---|
| 0.00–0.20 | Excellent | Good | Operating as wanted |
| > 0.20–0.40 | Good | Good | Within acceptable limits |
| > 0.40–0.60 | Moderate | Bad | Watch |
| > 0.60–0.80 | Bad | Bad | Needs intervention |
| > 0.80–1.00 | Critical | Ugly | Act now |

Higher is worse. The three-band mapping (Good ≤ 0.40, Bad 0.40–0.80, Ugly > 0.80) is a proposal (Q-C4).

C-7. Normalisation is piecewise-linear between four anchors stored on the metric: the values that score 0.20, 0.40, 0.60 and 0.80. Scores are clamped to [0, 1]. The direction (higher-is-worse or lower-is-worse) is a field on the metric. The function is deterministic and monotone: the same inputs always give the same score.

C-8. Each meter shall be scored twice:
- **vs goal**: anchors derived from the active scenario's goal math (§6).
- **vs normal**: anchors from the entity's own history (p10 / p50 / p90 of comparable periods, same hour and weekday where hourly).

Reason: on brand 20 today the two disagree badly. Meta CPA is "normal" for its own history, yet on average it is above contribution per order, so the account loses money ([03](03_A06_META_ADS_METRIC_REGISTRY.md) §3). One score would hide either the alarm or the trend.

C-9. A meter with too little data shall return `score = null`, a reason (`no_spend`, `too_few_orders`, `data_stale`, `input_missing`), and the raw value if any. It never returns 0 or "healthy" for missing data. Minimum sample sizes are fields on the metric (e.g. CPA needs at least 5 orders in the window).

C-10. Every meter carries: entity (account / campaign / ad set / ad / creative), period, as-of time, data freshness, scenario id, anchors version, and whether the period is complete or partial ("today so far" is compared only with the same hours, rule B21).

## 5. Composite metrics

C-11. A composite is `score = Σ wᵢ · sᵢ`, where each `sᵢ` is an input meter's normalised score (§4) and the weights sum to 1. Inputs and weights are stored on the composite record.

C-12. A composite whose inputs are missing shall either return null or re-weight over the inputs present. The choice is a field on the composite (`on_missing: null | reweight`). A re-weighted score is flagged `partial` and lists the missing inputs.

C-13. Weights from the briefs are placeholders. A composite is `proposed` until its score has been checked against outcomes on history (L6 work), then `validated`. Agents may report proposed composites but shall not base actions on them alone.

C-14. A quantity with an exact definition (for example profit contribution = realised revenue − attributable variable costs) is an atomic metric with a formula, not a weighted composite.

## 6. Targets and calibration

C-15. Every target shall state how it was derived:
- `goal_math`: from an exact equation from the parent target. Example: break-even CPA = contribution before ads per order.
- `history`: from a percentile of the entity's own normal days, with the window and excluded days (outages, sales events).
- `owner_set`: typed by a person, with name and date.

C-16. Calibration windows shall exclude known abnormal periods. The first list is the ad outage 2026-09-14 to 09-22 and the Amazon SP zero-row ingest 2026-09-14 to 09-22. Excluded dates are a reviewed list, not code.

C-17. Goal closure (L0 ← L3) uses exact equations only. If an agent's targets, all met, do not reach its parent's target, the closure check reports the shortfall in rupees and the target that is short. Phase 1 runs closure for one chain at a time (for A06: A06 → A05 → A02/A03 → A01).

## 7. Data and correctness

C-18. A meter's raw value shall match ClickHouse (SSOT tables) for the same entity and period within 0.5 %, or be flagged. Orders and sales come from our own attribution (`ssot_*`), never platform-reported purchases.

C-19. Every computation is reproducible: inputs (query ids), anchors version and scenario are stored with the meter.

## 8. Open questions (core)

- Q-C1 Which scenario is active first: G1 (₹3 L / day in 30 days) or G2 (₹5 Cr / month)?
- Q-C2 Where do fixed costs (salaries, rent, tools) come from, so "net margin" means the same as finance's?
- Q-C3 Where do ontology records live: Agent_Core `catalogue_src/`, or Seleric_Agent `config/`?
- Q-C4 Confirm the three-band ↔ five-band mapping in C-6.
- Q-C5 Who reviews records: the owner, or each department lead for their own nodes?
