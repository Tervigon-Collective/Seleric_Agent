# Seleric goal-driven ontology — requirements set

Status: DRAFT · 2026-12-02 · decision log D-263 (`/opt/seleric/ssot-docs/docs/DECISIONS.md`)

The owner's briefs ask for a goal-to-action model of the business: every goal has a number, every agent has an objective and meters, and every decision traces back to the goal. 40 agents (A01–A40) share one model. The first agent is **A06 Meta Ads**, which the Marketing bot already is in practice.

## Documents

| # | Document | What it settles |
|---|---|---|
| 01 | [Ontology core requirements](01_ONTOLOGY_CORE_REQUIREMENTS.md) | Rules every agent follows: layers L0–L6, goal scenarios, node schema, 0–1 meters, composites, calibration, correctness |
| 02 | [A06 Meta Ads: phase 1 requirements](02_A06_META_ADS_PHASE1_REQUIREMENTS.md) | A06's objective, scope of phase 1 (objective + metrics), functional requirements, goal link, declared constraints and actions, composites, interfaces, acceptance tests |
| 03 | [A06 metric registry and baseline](03_A06_META_ADS_METRIC_REGISTRY.md) | The 24 A06 metrics, their sources and catalogue status, and brand-20 actuals for Oct–Nov 2026 |
| 04 | [Threshold workbook](Seleric_Threshold_Workbook.xlsx) | Base thresholds for all 16 departments (96 metrics): brand-20 baselines, brief proposals, owner-editable Good / Ugly edges, Goals sheet with G1 / G2 equations and the A06 budget inputs. Rebuild: [tools/](tools/README.md) |
| — | [System-wide requirements draft](../ONTOLOGY_REQUIREMENTS_2026-12-02.md) | First outside-in draft for the whole system (all layers, all agents) |
| — | [Workflow doc](https://claude.ai/artifact/J7JiakiXsuhRqagzU1jS5Y) | The 15-step run workflow, with what each step uses and its build status |

Read 02 first if you only want A06; it points into 01 and 03 where needed.

## Five facts that shaped these documents

1. Brand 20 made ₹31.3 L net sales in November 2026 (about ₹1.04 L / day). G1 (₹3 L / day) is 3× that; G2 (₹5 Cr / month) is about 16×.
2. Meta lost money overall in Oct–Nov (−₹3.92 L, −₹0.69 L): average CPA ₹1,582 / ₹1,373 against contribution before ads of ₹1,051 / ₹1,286 per order. Some campaigns were profitable (37 % of November spend).
3. The briefs' fixed ranges mark all 61 days Ugly for CPA, so A06 anchors CPA on contribution per order, and every meter is scored both vs goal and vs the brand's own history.
4. 13 of A06's 24 metrics are already in the catalogue. 11 need adding: reach, frequency, link CTR, CPA, contribution per order and others.
5. SSOT net profit excludes fixed costs, so a "10 % net margin" needs finance data that is not in the warehouse yet.

## Open questions (all documents)

Answered 2026-12-02: Q-C1 = G1 · Q-C3 = Agent_Core `catalogue_src` · Q-A6 = phase 1 as written · Q-A2 → set in the workbook's Goals sheet (rows 36–37).

Still open — Core: · Q-C2 fixed-cost source · Q-C3 where records live · Q-C4 band mapping · Q-C5 reviewers.
A06: Q-A1 link vs all clicks · Q-A2 A06 share of the parent target · Q-A3 spend-to-sales denominator · Q-A4 product ↔ stock key · Q-A5 creative backlog data · Q-A6 confirm the phase-1 scope · Q-A7 CPA denominator · Q-A8 profitable-spend window.

Nothing is built. Build steps are in 02 §9 and start after sign-off.
