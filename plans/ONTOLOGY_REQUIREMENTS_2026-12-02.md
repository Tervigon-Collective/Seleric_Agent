# Goal-driven business ontology — requirements (DRAFT, 2026-12-02, D-263)

Status: draft for owner review. Written outside-in: what the business needs, not what the code has.
Step 2 (after sign-off) maps each requirement to what already exists; step 3 is the design.
Requirement ids (R-…) are stable so the inventory and the design can point at them.

## 1. Purpose

Seleric must run Tilting Heads towards one enterprise goal by working backwards from it:
which variable must change, by how much, by when, through which agent, with what expected rupee outcome.

Enterprise goal (proposed, to be calibrated on history): ₹5 Cr monthly net sales, ₹50 L net profit
(≥10 % margin), cash never below ₹5 L. All three at once — never revenue at the cost of profit or cash.

Rule from the brief: every node has an objective, every objective a meter, every meter supports a decision,
every decision contributes to the enterprise goal.

## 2. Who uses it and for what

| User | Needs |
|---|---|
| Owner / CEO | See whether the month will hit the goal, which part of the business is the gap, and the ranked actions that close it, in plain English |
| Department leads (marketing, website, ops, finance) | Their goal, their metrics in Good/Bad/Ugly, why a metric moved, what to do, what it is worth |
| Specialised agents (A01–A40) | One shared, machine-readable model of the business to reason over: what drives their metric, who they depend on, what they may do |
| Supervisor agent | Collect findings from all agents, resolve conflicts (e.g. cash agent vetoes a spend raise), rank by money impact, present to people |
| Reviewer (owner or delegate) | Approve graph links, ranges and every action before it runs |

## 3. Scope

- **v1:** Marketing — Performance Marketing (A05) and Meta Ads (A06) — end to end, from spend to net profit.
  Built so that A07 Google, A12 Website Conversion etc. are added by configuration, not new engines.
- **Later:** remaining agents and departments, in an order the owner sets.
- **Brand:** brand 20 first; nothing brand-specific in code.

## 4. Functional requirements

### R-G Goal layer
- R-G1 Enterprise goal with targets for sales, profit and cash, and a period (month, with daily pacing).
- R-G2 Goal tree: enterprise → department → agent goals. Each child goal is derived numerically from its
  parent (e.g. sessions × CVR × AOV × realisation = net sales), not assigned independently.
- R-G3 Goal closure check: the system proves that the child targets, if all met, achieve the parent target,
  and reports the shortfall when they do not.
- R-G4 Re-planning: when one input misses (CVR 2.5 % → 2.0 %), compute alternative target sets that still close
  the goal (more traffic, higher AOV, mix) and rank them by profit and feasibility.
- R-G5 Lives in its own reviewed layer that references metrics; goals never change the cause graph. *(owner pick)*

### R-M Metric layer
- R-M1 Every metric an agent owns or watches is defined once: meaning, unit, grain (account, campaign, ad set,
  ad, creative, product, order, customer, day, hour), date basis, source, and whether it is certified.
- R-M2 Atomic metrics and composite metrics (e.g. Acquisition Efficiency = f(CPC, CPA, CTR, CVR)); composite
  formulas and weights are explicit and reviewable.
- R-M3 Rates (hook, hold, CTR, CPC, CVR, AOV…) are first-class metrics with their equation attached. *(owner pick)*
- R-M4 Numbers tie to the single source of truth (SSOT); a metric that does not tie is flagged, not used.
- R-M5 Marketing v1 metric set at minimum: spend, impressions, reach, frequency, CPM, hook rate, hold rate,
  video completion, CTR (link), CPC, landing-page views, sessions, add-to-cart, checkout, orders (our
  attribution, not Meta's), CPA/CAC, net sales, ROAS, marginal ROAS, contribution, campaign net profit,
  creative age, creative fatigue, winning-creative ratio, spend on out-of-stock items.
  Gaps in data are listed, not silently dropped.

### R-C Cause layer (what drives what)
- R-C1 Directed links between metrics, each typed: **exact** (arithmetic identity, checked on data) or
  **business mechanism** (direction known, size learned from data), with sign, expected lag and confidence.
- R-C2 Each link is reviewed by a person before agents rely on it, and re-checked on the brand's own history.
- R-C3 Same number counted twice (other date basis, other system) is never treated as a cause.
- R-C4 Path from any marketing lever to net profit is unbroken for v1 (spend → delivery → creative →
  clicks → site funnel → orders → net sales → contribution → profit).
- R-C5 Links also cross agents (stock-outs cut ad conversion; RTO cuts realised revenue), so one graph serves all agents.

### R-S Money impact (sensitivity)
- R-S1 For every metric: estimated rupee effect on net sales, profit and cash of a unit change
  (e.g. CTR +0.1 pt → ₹X/day profit), with a confidence range.
- R-S2 Deterministic where the link is exact; estimated from history (response curves) where not;
  the method is shown.
- R-S3 Used to rank unlike actions on one scale (approve a creative vs fix a PDP vs restock).

### R-D Decisions and actions
- R-D1 Good/Bad/Ugly range per metric per agent, calibrated on brand history (brief's values are placeholders).
- R-D2 Each agent has a declared decision space (actions), limits (e.g. ±20 % budget, 72 h cooldown),
  hard constraints (cash floor, stock) and escalation rules.
- R-D3 Marketing objective: campaign net profit after ads (D-247). Decisions use expected incremental
  profit, never ROAS alone, and respect stock, creative supply and cash. *(owner pick)*
- R-D4 Every action is approved by a named human before it runs (D-262 flow).

### R-R Root cause ("why did X move")
- R-R1 Given a metric and a window, walk the cause layer upstream to find which drivers actually moved,
  test each with proper statistics (seasonality, lag, confounders, refuters), and separate cause from
  correlation from data problem.
- R-R2 Localise: which campaign / ad set / ad / creative / product carried the change.
- R-R3 Output states the path, effect sizes, confidence and what was ruled out.

### R-X Explanation and visuals
- R-X1 Every finding readable in plain English by a non-analyst: what happened, why, what it is worth, what to do.
- R-X2 The cause path is drawn (graph view of the walked path, with sizes), in the bot report and the explorer.
- R-X3 The explorer shows the goal tree, metric graph and cause graph, filterable by agent.

### R-A Agents and supervisor
- R-A1 Each agent is a specification, not code: the 20-field spec from the brief (id, parent, objective
  function, controllable/observable metrics, ranges, sensitivity, dependencies, constraints, decision
  space, authority, escalation, frequency, confidence, feedback, learning).
- R-A2 Agents exchange findings in a shared structured format (plain-English text + numbers + path),
  so one agent can ask another (marketing asks inventory about stock cover).
- R-A3 Supervisor merges, de-duplicates, resolves conflicts by goal priority and money impact, and presents
  recommendations to people.

### R-L Feedback and learning
- R-L1 Every executed or rejected action is scored afterwards (1d/3d/7d, 30d for returns — D-247) against
  what was predicted.
- R-L2 Prediction error feeds back into link strengths, sensitivities and ranges, visibly and reviewably.

## 5. Non-functional requirements

- N1 **Modular:** goal layer, metric layer, cause layer, sensitivity, decision rules, agents are separate
  components with clear interfaces; adding an agent or metric = config + review, no engine change.
- N2 **No hardcoding:** metric names, thresholds, links and weights live in reviewed config, never in code.
- N3 **Correctness:** every number reproducible from the warehouse; checked against ClickHouse/SSOT before release.
- N4 **Auditable:** each finding and decision records its inputs, graph version, and method.
- N5 **Safe:** humans approve actions; no deploy to main without the owner's word.
- N6 **Timely:** marketing checks at least hourly; a "why" answer in under ~1 minute.
- N7 **Brand-agnostic:** brand and account come from the run, not the code.

## 6. v1 acceptance (Marketing)

1. Goal closure for marketing: the chosen targets for spend, CAC/CPA and contribution add up to the
   enterprise profit target (or the shortfall is reported).
2. Cause path from every Meta lever to campaign net profit is connected, reviewed, and each link checked on
   brand-20 history.
3. On known past events (2026-09-14..22 ad outage, 2026-10-04 AWARENESS-03OCT CTR drop, 2026-10-02 conversion
   halving) the agent names the right cause, the right campaign, and draws the path.
4. Every recommendation shows the rupee impact and is approved by a named person before it runs.
5. A department lead can read any finding without help.

## 7. Out of scope for v1

Other 38 agents; autonomous execution without approval; Google writes; learned (discovered) causal graphs
as a source of truth.

## 8. Open questions for the owner

- Q1 Enterprise targets: confirm ₹5 Cr / ₹50 L / ₹5 L floor, or set from history first?
- Q2 Who reviews graph links and ranges — owner only, or department leads for their area?
- Q3 Frequency/hourly vs daily for each marketing metric — is hourly needed for all, or only spend/CPA?
- Q4 Creative metrics (fatigue, winning ratio, approval backlog): is there a source for creative approvals
  and production today, or is that data to be created?
- Q5 Should the supervisor (A01) be in v1 as a thin layer over Marketing, or only once a second agent exists?
