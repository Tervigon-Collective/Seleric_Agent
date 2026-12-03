# 02 — A06 Meta Ads Agent: phase 1 requirements (objective + metrics)

"Phase 1" is a build phase: objective + metrics for A06. It is not the layer L1 (business drivers) in [01 §1](01_ONTOLOGY_CORE_REQUIREMENTS.md).

Status: DRAFT for owner review · 2026-12-02 · decision log D-263
Depends on: [01 core](01_ONTOLOGY_CORE_REQUIREMENTS.md) (node schema, meters, calibration). Metric detail: [03 registry](03_A06_META_ADS_METRIC_REGISTRY.md).
Brand: 20 (Tilting Heads). Nothing brand-specific goes in code.

---

## 1. What A06 is

The Meta Ads Agent is the agent the Marketing bot (`bot_84a9aa280a13`) already acts as today. This document turns it into a defined ontology node: a numeric objective, the metrics it owns and watches, the meters that say whether it is on target, and its link up to the company goal.

| Field | A06 |
|---|---|
| `node_id` | A06 |
| `name` | Meta Ads Agent |
| `parent` | A05 Performance Marketing Agent → A02 Revenue / A03 Profitability → A01 CEO |
| `parent objective` | Generate profitable demand within the allocated acquisition budget |
| `objective` | Make Meta advertising profitable after ad spend, then grow that profit within budget, stock, creative and cash limits |
| `objective_function` | Maximise Σ campaign net profit (`ssot_campaign_net_profit`, D-247) over Meta campaigns, subject to the hard constraints in §5 |
| `owner` | Marketing bot + named human approver (D-262 list) |
| `authority` | propose-only; every change approved by a named person (D-247, D-262) |
| `frequency` | delivery and cost metrics hourly; orders, CPA and profit daily; profit re-scored at 30 days for returns |

Why profit, not ROAS: in Oct–Nov 2026 the average Meta order cost more to acquire than it contributed. CPA was ₹1,582 / ₹1,373 against contribution before ads of ₹1,051 / ₹1,286 per order, so the account lost ₹3.92 L in October and ₹0.69 L in November ([03 §3](03_A06_META_ADS_METRIC_REGISTRY.md)). Some campaigns were profitable (37 % of November Meta spend). A06's job is to find which ones and move spend towards them. A ROAS of 1.57 hid all of this.

## 2. Scope of phase 1

In scope:

1. The A06 node record and its chain to L0 (§1, §4).
2. Every A06 atomic metric defined once, bound to a data source, with data availability measured ([03](03_A06_META_ADS_METRIC_REGISTRY.md)).
3. Targets and normalisation anchors per metric, from goal math and from history ([01 §6](01_ONTOLOGY_CORE_REQUIREMENTS.md)).
4. Meters per entity (account, campaign, ad set, ad, creative) and period, scored vs goal and vs normal.
5. A06 composite meters, marked `proposed` (§6).
6. Goal closure for the Meta slice: does A06 meeting its targets deliver its share of the parent target? (§4)
7. Declared, not executed: dependencies, hard constraints, decision space, escalation (§5). Execution stays in the existing D-262 flow.
8. Delivery: meters readable by the Marketing bot (tool), the Bots report, and an API (§7).

Out of scope for phase 1 (later phases):

- Root-cause walks over the cause graph (L5 edges, DoWhy).
- Rupee response curves, marginal ROAS, and the financial-sensitivity matrix (L6).
- Choosing actions by expected profit; the supervisor; outcome scoring and learning.
- Agents other than A06. A05, A09, A11, A12, A19 and A04 appear only as dependency stubs.

## 3. Functional requirements

### 3.1 Node and metric records

- A06-R1. The A06 node record shall exist with every field required by [01 C-3](01_ONTOLOGY_CORE_REQUIREMENTS.md), reviewed and versioned.
- A06-R2. Each metric in [03](03_A06_META_ADS_METRIC_REGISTRY.md) shall have a record with its formula, grain, direction, data source, minimum sample, frequency and owner (`controllable` by A06 or `observable` only).
- A06-R3. Metrics shall reuse existing catalogue metrics where the definition matches. A new catalogue metric is added only when none matches ([03 §2](03_A06_META_ADS_METRIC_REGISTRY.md) lists the 11 to add).
- A06-R4. CTR and CPC shall have one agreed basis. The catalogue's `ctr` and `cpc` use **all clicks**; the briefs' ranges read like **link clicks**. Proposal: link clicks for A06 meters (`cost_per_link_click` already exists), all-clicks kept as observable (Q-A1).

### 3.2 Targets and anchors

- A06-R5. Each A06 metric shall have anchors vs goal and vs normal ([01 C-8](01_ONTOLOGY_CORE_REQUIREMENTS.md)), each with provenance (`goal_math`, `history` or `owner_set`).
- A06-R6. CPA anchors vs goal shall come from contribution, not from a fixed rupee figure:
  - break-even CPA = contribution before ads per Meta order (score 0.80 boundary: above it, the average order loses money);
  - target CPA = contribution per order − required profit per order for the active scenario (score 0.40 boundary).
  Both are recalculated each period because contribution per order moves (₹1,051 in October, ₹1,286 in November).
- A06-R7. The brief's fixed ranges (CTR ≥ 2 %, CPC ≤ ₹12, CPA ≤ ₹400) shall not be used as anchors until the owner confirms them. On Oct–Nov data they would mark all 61 days Ugly for CPA, no day Good for CPC, and CTR Bad on most days ([03 §3](03_A06_META_ADS_METRIC_REGISTRY.md)). They are kept on the record as `owner_set: proposed`.
- A06-R8. History anchors use the last 56 comparable days, excluding the reviewed abnormal-date list. Hourly meters compare the same hours on the same weekday (matching `bot_eda`).

### 3.3 Meters

- A06-R9. For each entity and period the system shall return: raw value, score vs goal, score vs normal, band, data sufficiency, scenario, anchors version, and whether the period is partial ([01 C-10](01_ONTOLOGY_CORE_REQUIREMENTS.md)).
- A06-R10. Periods: today so far (hourly, same-hours compare), yesterday, last 7 days, month to date. Profit meters for the last 30 days are labelled provisional because returns are still arriving.
- A06-R11. Entities: account, campaign, ad set, ad, creative. Ad and creative meters respect minimum samples; most of the 77 ads that spent in the last week of November will be `too_few_orders` for CPA on a single day, which is a correct answer.
- A06-R12. Raw values shall tie to ClickHouse within 0.5 % ([01 C-18](01_ONTOLOGY_CORE_REQUIREMENTS.md)). The Oct–Nov figures in [03 §3](03_A06_META_ADS_METRIC_REGISTRY.md) are the first test set.

### 3.4 Goal link and closure

- A06-R13. The goal math for A06 shall be stored as exact equations:
  - `campaign_net_profit = orders × contribution_per_order − ad_spend` (exact, from SSOT lines)
  - `CPA = ad_spend ÷ orders`, hence `campaign_net_profit = orders × (contribution_per_order − CPA)`
  - `orders ≈ impressions × link_CTR × (sessions ÷ link_clicks) × session_CVR`. This is **not exact**: sessions come from our tracker and orders from SSOT attribution. The gap shall be measured and shown, not hidden.
- A06-R14. A06's share of the parent target shall be stored on the A05 → A06 edge: the Meta budget envelope and the Meta profit (or allowed loss) target. Until A05 exists it is `owner_set` (Q-A2).
- A06-R15. Closure check: given A06's targets for spend, CPA and contribution per order, compute the implied Meta profit and compare it with the A06 share from A06-R14. Report the shortfall in rupees and which target is short.

## 4. Worked goal link (scenario G1, illustrative)

The structure the closure check uses, with November 2026 actuals where they exist. The A06 share is the open part.

| Term | November 2026 actual | G1 requirement | Source |
|---|---:|---:|---|
| Company net sales / day | ₹1.04 L | ₹3.00 L | SSOT |
| Company SSOT net profit / day | ₹5.0 k | ₹30 k (before fixed costs: Q-C2) | SSOT |
| Meta spend / day (median) | ₹35.7 k | from A05 envelope (Q-A2) | `meta_ads_daily` |
| Meta orders / day (median) | 23 | A06 target | `ssot_ad_pnl_daily` |
| Meta contribution before ads / order | ₹1,286 | input (A15 / A03 own it) | SSOT |
| Meta CPA | ₹1,373 | ≤ ₹1,286 to break even; lower to profit | derived |
| Meta net profit / month | −₹0.69 L | A06 share of ₹9 L (Q-A2) | SSOT |

## 5. Declared (not executed) in phase 1

| Item | A06 declaration |
|---|---|
| Dependencies | A05 sets the budget envelope and CAC target · A09 creative supply and fatigue · A11 approval backlog · A12 site conversion (session CVR) · A19 stock of advertised products · A04 cash · A03 / A15 contribution per order (COGS, AOV) |
| Hard constraints | No spend on products with zero available stock · spend within the A05 envelope · no raise while A04 reports the cash floor at risk · no change to a campaign within 72 h of the last change (D-247) |
| Decision space | Budget ±20 % per change · pause / activate ad, ad set or campaign · shift budget between ad sets · request a creative refresh (propose-only to A09) · at most 5 open proposals (D-247) |
| Authority | Propose-only. A named approver acts through the D-262 flow. Nothing autonomous. |
| Escalate when | Campaign net profit Ugly vs goal for 3 consecutive complete days · any spend on out-of-stock products · data for an A06 meter stale beyond its freshness limit · a hard constraint would be broken by a team edit |

Phase 1 records these and shows them. Enforcing them belongs to the decision layer.

## 6. Composite meters (proposed)

From the briefs; inputs are A06 meters. All are `proposed` ([01 C-13](01_ONTOLOGY_CORE_REQUIREMENTS.md)).

| Id | Composite | Inputs (proposed weight) | Phase-1 availability |
|---|---|---|---|
| A06-CM1 | Acquisition Efficiency | link CPC 0.25 · CPA 0.35 · link CTR 0.20 · session CVR 0.20 | all inputs available |
| A06-CM2 / CM-005 | Creative Exhaustion Index | CTR deterioration 0.30 · CPA increase 0.25 · frequency pressure 0.15 · conversion deterioration 0.20 · replacement shortage 0.10 | replacement shortage missing (A09 / A11 data) → `reweight`, flagged partial |
| A06-CM3 | Budget Leakage | share of spend in loss-making campaigns 0.6 · spend on out-of-stock products 0.4 | out-of-stock spend needs the product ↔ stock key (Q-A4) |
| A06-CM4 | Scaling Readiness | marginal ROAS · stock cover · cash headroom · creative supply | mostly L6 or other agents → `null` in phase 1, listed so the gap is visible |
| A06-CM5 | Creative Dependency Risk | fatigue · approval backlog · replacement availability | backlog and replacements have no data source (Q-A5) → `null` |
| — | Profit Contribution | — | not a composite: it is `ssot_campaign_net_profit` (exact) |

## 7. Interfaces

- A06-R16. One read interface, e.g. `ontology_meters(agent="A06", entity_level, entity_ids?, period, scenario?)`, returns the meters in A06-R9 as rows with a query id. It serves the Marketing bot as a tool, the Bots report and an HTTP API.
- A06-R17. The Marketing bot's Meta skill shall read A06 meters first and report against them: metric, value, vs goal, vs normal and band. It still uses `bot_eda` for hour-level movers until those are folded in.
- A06-R18. The Bots report shall show an A06 meter table: one row per atomic metric for the account, then the worst three campaigns by profit vs goal.
- A06-R19. Meters are computed in code, never by the model. The model reads them and explains them in plain words.

## 8. Acceptance tests for phase 1

1. The A06 node, metric and composite records pass schema validation; every required field is present and reviewed.
2. For 2026-10 and 2026-11 at account level, raw values match the figures in [03 §3](03_A06_META_ADS_METRIC_REGISTRY.md) within 0.5 % (spend, link CTR, link CPC, CPM, CPA, orders, contribution per order, campaign net profit).
3. October CPA scores Ugly vs goal (above break-even) and inside the normal band vs history, and both are shown.
4. A day with no Meta spend returns `null` scores with reason `no_spend`, never Good.
5. An ad with fewer than the minimum orders returns `too_few_orders` for CPA, with its raw value.
6. Today-so-far meters compare only the same hours (B21).
7. Closure check for November returns the Meta shortfall in rupees against the owner-set A06 share.
8. The Marketing bot's report for a live run shows the A06 meter table, and every number matches its tool result (grounding check).
9. Completion meters (brief A §9) are reported for A06: objective, atomic metric coverage, parent linkage, dependency mapping and data availability at 100 % or listed as gaps; financial impact and decision rules marked as later phases.

## 9. Build steps (after sign-off)

1. Records: A06 node, 24 metric records, 5 composite records, scenario G1 ([01 Q-C3](01_ONTOLOGY_CORE_REQUIREMENTS.md) decides where).
2. Catalogue: add the 11 missing metrics ([03 §2](03_A06_META_ADS_METRIC_REGISTRY.md)) on an Agent_Core branch; verify each against ClickHouse.
3. Calibration job: history anchors per entity, plus goal-math anchors per period; store with provenance.
4. Meter service: computes A06-R9 rows; tests 1–7 above as unit tests on fixed fixtures plus a live check against ClickHouse.
5. Bot wiring: tool, skill text, report table (tests 8–9).
6. No deploy or main merge without the owner's word (standing rule).

## 10. Open questions (A06)

- Q-A1 CTR / CPC basis for A06 meters: link clicks (proposed) or all clicks?
- Q-A2 A06's share of the parent target: the Meta budget envelope and the Meta profit target (or allowed loss while scaling) for G1.
- Q-A3 Which ad-cost-to-sales ratio does A06 own: Meta spend ÷ company net sales (A05 owns the all-channel version), or Meta spend ÷ Meta-attributed net sales?
- Q-A4 Product ↔ stock key: `serve.campaign_products.variant_id` against `serve.inventory_stock_current.sku_variant_id`. Are these the same id space? Needed for spend on out-of-stock products.
- Q-A5 Creative approval backlog and replacement creatives: is there any source today (ad-creative tool, a sheet), or does it need building?
- Q-A6 Confirm that "phase 1" means objective + metrics as defined in §2, and that the cause walk comes next.
- Q-A7, Q-A8: CPA denominator and the profitable-spend window, see [03 §5](03_A06_META_ADS_METRIC_REGISTRY.md).
