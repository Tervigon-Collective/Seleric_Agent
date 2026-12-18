# 3. Product requirements (PRD)

## 3.1 Vision

Every person who runs the brand can ask the business a question and get an answer they can act on: right, sourced, and with the money at stake. The routine watch, decide and check loop on marketing spend runs by itself, and people approve the changes.

The project charter (`docs/00_PROJECT_CHARTER.md`) set the original mission: *decompose ambiguous business questions, acquire evidence from governed data sources, detect abnormal changes, investigate candidate causes, forecast likely outcomes, propose interventions and challenge its own conclusions before producing a response.* Its "initial operating mode: read-only intelligence" was **superseded** for ad changes by D-262 (2026-11-30): bots may *propose* ad changes, and a named person approves them. Email was approval-bound from the start.

## 3.2 Goals

| Id | Goal | Measure | Baseline (2026-12-18) | Target |
|----|------|---------|------------------------|--------|
| G-1 | Answers are numerically faithful | Share of answers that ship with an unverified note | 1 of 2,649 assistant messages in the last 30 days | Not set by the owner; keep under 1 % |
| G-2 | Answers are fast enough for conversation | Run duration, completed chat runs | p50 24 s, p90 76 s (77 runs, last 30 days) | Not set; hard cap `MISSION_TIMEOUT_S` 900 s |
| G-3 | Answers explain and prescribe, not only report | Owner review of depth (D-247, 2026-12-17 depth work) | Prompt caps removed, deep turn and keep-going pass deployed 2026-12-18 | Qualitative; regression question set (5.8) |
| G-4 | Runs are reliable | Failed chat runs / all chat runs | 3 of 1,385 in total | Not set |
| G-5 | Bot verdicts are trustworthy | Share of *action needed* that a person agrees with; same-data runs agree | D-247 audit 2026-11-26: 15 of 18 watch *action needed* were noise; same-data runs disagreed 6 of 12 | Not set; D-247 asks for outcome scoring |
| G-6 | Changes are measured | Taken decisions with a 24 h and 72 h verdict | Built (decision ledger, D-280) | Every taken decision measured |
| G-7 | No change without consent | Ad changes applied without a person while `auto_apply = 0` | 0 by design (proposals refuse to apply) | 0 |
| G-8 | Hourly decisions use settled data | Briefs that judge an hour before its sources settle | Fixed by D-271 coverage and D-287 checkpoint rule | 0 |
| G-9 | Low running cost | Model spend | Company spend cap "under $100/month" (D-242) | Same |

## 3.3 Non-goals

1. Building or owning the data platform, metric definitions or the Cube model (Mage AI platform, Agent Core).
2. Dashboards that duplicate the Seleric Dashboard. The Marketing pages show only what the loop needs (D-275).
3. Writing to systems other than ad platforms (through Seleric MCP) and email. No Shopify, inventory or website writes. The website funnel has no API-safe actuator (BOTS.md C11).
4. Bots that manage bots, or group chats of bots (B8).
5. Slack or Telegram delivery (B7).
6. A shared ChatGPT or Claude consumer subscription serving every user. Declined in D-242 on provider terms; see GAP-1 for the deployed state.
7. Multi-brand operation beyond brand 20 in V1 (B12). The data model carries `brand_id` everywhere so this can change.

## 3.4 Jobs to be done

| Persona (2.3) | When … | I want to … | So that … |
|---------------|--------|-------------|-----------|
| Founder | I open the app in the morning | see whether today is on track and what needs my decision | I spend two minutes, not an hour |
| Marketer | a campaign starts burning money | be told, see why, and approve a cut in one click | the loss stops within the hour |
| Marketer | I changed a budget yesterday | see whether it worked on real orders | I keep what works and undo what does not |
| Marketer | I upload a creative | have the launch built to our SOP and go live on approval | launches are consistent and fast |
| Any user | I ask "why did X drop?" | get the real cause with numbers, not a story | I fix the right thing |
| Finance | I need a P&L view for a period | get a reconciled breakdown and an Excel file | I can check and forward it |
| Data team | the team wants a new recurring report | tell a bot in chat "every Monday 9:00 email me this" | no deploy is needed |
| Approver | a change is proposed | see what, why, the guardrail check and the money at stake | I approve with confidence |

## 3.5 Use cases

| Id | Use case | Actor | Trigger | Outcome | Requirements |
|----|----------|-------|---------|---------|--------------|
| UC-1 | Ask a descriptive question | Any user | Chat message | Answer with figures verified, a visual chosen by shape | FR-ANS-1…8, AI-1…5 |
| UC-2 | Ask why a metric moved | Any user | Chat message | Four-layer diagnosis with graded drivers | FR-ANS-9, AI-16, AI-17 |
| UC-3 | Ask for a forecast | Any user | Chat message | Forecast with bands or refusal with reasons | FR-ANS-11, AI-19 |
| UC-4 | Deep analysis | Any user | Question needing many steps | Escalated deep turn, up to 50 scripts, keep-going pass | FR-ANS-12…14, AI-12…AI-14 |
| UC-5 | Email a summary | Any user | "email this to …" | Draft, approval card, send once | FR-EML-1…5 |
| UC-6 | Build a report | Any user or bot | "make a PDF / Excel" | Report file attached to the answer or email | FR-RPT-1…3 |
| UC-7 | Morning plan and hourly brief | Campaign Execution bot | Cron 09:00 and hourly | Four-page PDF, decision list, email | FR-BOT-*, FR-DEC-* |
| UC-8 | Live alert to diagnosis | Live monitor, then bot | Rule hit on live Meta data | Finding with gates; bot writes cause and recommendation | FR-MON-7…11, FR-BOT-9 |
| UC-9 | Approve a proposed change | Approver | Today → Decide, Bots inbox | Change validated, applied, recorded, measured | FR-ACT-1…9 |
| UC-10 | Measure a change | System | 3, 24, 72 h after a taken decision | Verdict: Working, Not working, No clear change, Kept | FR-DEC-3…5 |
| UC-11 | Launch a campaign from a creative | Marketer | Upload in chat or bot chat | Launch proposal; on approval the campaign goes ACTIVE | FR-ACT-10…12 |
| UC-12 | Configure a bot from chat | Data team or marketer | Chat with the bot | Schedule, goal or format saved; the bot says what changed | FR-BOT-12 |
| UC-13 | Talk to the agent | Any user | Voice session | Spoken answers; spoken approval of a shown draft | FR-VOI-1…4 |
| UC-14 | Check business health | Any user | Today, Ops, "how's the business?" | Snapshot per domain with judged changes | FR-MON-1…3 |
| UC-15 | Choose models | Admin | Settings → Models | Main and helper chains with fallbacks; next run uses them | FR-ADM-1…3 |

## 3.6 Scope and release status

| Capability | Status 2026-12-18 | Source |
|------------|-------------------|--------|
| Single-loop chat with grounding, visuals, memory, attachments, email | Released | Charter, ADR-003, SLIM_LOOP_PLAN |
| Diagnosis, exploration, composition, forecasting, sandbox | Released | 14.x |
| Deep turn (escalate → 60 steps / 50 tool calls / 50 scripts), keep-going pass | Released 2026-12-17/18 (uncommitted) | 2026-12-17 depth work |
| Evidence retention 30 days | Released 2026-12-17 (uncommitted) | Owner 2026-12-17 |
| Dashboard sign-in and per-person access scope | Released (uncommitted) | api/dashboard_auth.py |
| Bots: templates, triggers (cron, signal, watch, webhook), chat, skills, knowledge, schedules from chat | Released | D-244, D-257, D-260 |
| Ad change proposals with named approver | Released | D-262 |
| Auto-apply per bot (`limits.auto_apply`) | Built, switched off for every bot (2026-12-15, propose only) | D-274 replaced by limit; owner 2026-12-15 |
| Claude-Code-style permission modes (`ask`, `auto_edits`, `auto_all`, `plan`) | **Not built**: no `config/bots/permissions.yaml` exists; the per-bot `auto_apply` limit is what runs | D-274 |
| Campaign Execution brief (09:00 plan, hourly update, four-page PDF) | Released | D-268, D-276, D-279, D-286 |
| Decision ledger and "Did it work" verdicts | Released | D-274, D-280 |
| Marketing pages Today / Campaigns / Bots / Schedules / Live data | Released | D-275, D-278, D-285 |
| Campaign meter (profit per rupee, break-even bands) | Released | D-281, D-283, D-284 |
| Campaign Pilot (one bot owns named campaigns) | Template released; no Pilot bot enabled on 2026-12-18 | 2026-12-11, generic 2026-12-16 |
| Creative upload → launch | Released | D-267, D-269 |
| Live ads monitor (21 rules, five-minute cadence, one-click actions) | Released | live monitor plan, B29 |
| Shadow business planner and A06 meters | Released (applies nothing) | D-264, D-265 |
| Settings → Models (any provider, fallbacks, helper) | Released | D-243 |
| Voice | Released | Voice plan |
| Causal graph / SCM what-if | **Not released**: branch `causal-scm` only, by owner instruction | Owner 2026-12-15 |
| E-commerce and Website-funnel bots with actions | Not built (no actuator) | B4, BOTS.md C11 |
| Google Ads actions | Not built (MCP grants no Google write scope in production) | BOTS.md B |

## 3.7 Assumptions, constraints, dependencies

| Kind | Statement |
|------|-----------|
| Dependency | Seleric Agent Core (MCP) is the only path to governed numbers and to ad-platform reads and writes. Its guardrails (brand allow-list, write targets, raise cap +10 %, budget cap, live state) are checked with `validate_only` before any proposal is filed |
| Dependency | The Cube model served by Core is the pinned `mage-ai-v3` checkout, not `mage-ai` main (D-255) |
| Dependency | Live ad data reaches ClickHouse through the live layer (D-245); hourly sources settle at different times (D-271: commerce 0 min, paid media 60 min, web sessions 30 min) |
| Constraint | Business data lag: Shopify orders reach the semantic layer in 40–60 min, worst case about 95 min (D-270) |
| Constraint | Model provider rate limits and outages. The chain falls back per model, with cooldowns |
| Constraint | Company model spend under $100 a month (D-242) |
| Constraint | Brand 20 only (B12); IST business calendar |
| Constraint | Deploys happen on one host with several people's uncommitted work in the checkout (chapter 21) |
| Assumption | Named approvers are trusted. Before sign-in existed, an approver's name was recorded, not verified (B9); with Dashboard sign-in the signed-in account is used |

## 3.8 Decision baseline

The requirements in chapters 4–7 rest on these owner decisions (full text in `/opt/seleric/ssot-docs/docs/DECISIONS.md` and `plans/BOTS.md`).

| Decision | Date | What it requires |
|----------|------|------------------|
| ADR-003, ADR-004 | 2026-09 | Evidence-first claims; read-only first |
| D-242 | 2026-11-21 | Leave Azure for cost, 429s and quality; no shared consumer subscription serving the server |
| D-243 | 2026-11-21 | Settings → Models: any provider, API key, main and fallbacks (max 10), helper |
| D-244 / B1–B29 | 2026-11-21…23 | Bots: native engine; triggers; every ad write needs a human; Marketing first; limits; delivery; *unverified* outcome; EDA in code; our attribution everywhere |
| D-247 | 2026-11-26 | Goal-driven agents: objective, exploration, action ledger, outcome scoring; no hard-coded metrics |
| D-253 | 2026-11-27 | Bot run result as structured data; inbox layout |
| D-257, D-260 | 2026-11-28 | Bot settings page; skills library; brand documents; schedules from chat |
| D-262 | 2026-11-30 | Bots use the main agent's tools plus Meta write scopes; every change approved by a person; approve button in the UI |
| D-264, D-265 | 2026-12-03 | Shadow planner; figures without a source entered by hand with a date; "Needs evidence" for failed or unverified runs; a change is done only with platform success **and** a read-back |
| D-267, D-269 | 2026-12-04 | Upload a creative in chat → launch; launches follow the team's SOP |
| D-268, D-276, D-279, D-286 | 2026-12-04…09 | Campaign Execution brief: figures from tools in code, four-page PDF |
| D-270, D-271, D-287 | 2026-12-05…09 | An hour counts only once its sources have settled; a checkpoint at hour H needs settled (H−1)–H data |
| D-274 | 2026-12-05 | Auto-execution like Claude Code's permission model (only partly built: see 3.6) |
| D-275, D-278, D-285 | 2026-12-05…09 | Marketing flow: Today is home, Campaigns second, Bots third |
| D-277 | 2026-12-08 | Failed runs are not emailed; every Reduce signal is decided |
| D-280 | 2026-12-08 | "Did it work" = real decisions only; verdict from orders at 24 h, confirmed at 72 h; one Decide row per campaign |
| D-281, D-283 | 2026-12-08 | Campaign meter = profit per rupee; break-even bands, not thirds |
| D-282 | 2026-12-08 | Default date axis is order date |
| D-288, D-289, D-290 | 2026-12-09…10 | "Delivering" means an ad, its ad set and its campaign are all on; no brand-20 or fixed-hour special cases |
| Owner 2026-12-15 | 2026-12-15 | Propose only: no bot applies a Meta change without a person |
| Owner 2026-12-17 | 2026-12-17 | Deep python analysis (50 scripts, per-thread workspace); evidence kept 30 days; mission timeout 900 s |
| Owner 2026-12-18 | 2026-12-18 | A repeated, unchanged recommendation is not "action needed" |

## 3.9 Open product decisions

| Id | Question | Why it matters |
|----|----------|----------------|
| OPD-1 | Targets for G-1, G-2, G-4, G-5 | Without them the regression gate has no pass line |
| OPD-2 | Should an instruction text be able to grant auto-apply, or only the per-bot limit? | Recommended and current: the limit only (AI-40) |
| OPD-3 | Raise the chat mission timeout beyond 900 s for deep turns? | A deep turn gets about mission timeout − 90 s; more needs nginx and drain-time changes |
| OPD-4 | Model provider terms for the ChatGPT-plan and Claude OAuth connections in the server chain | See GAP-1 |
| OPD-5 | Release the causal SCM what-if work? | The ads-off backtest failed; spend → profit is unidentified |
| OPD-6 | E-commerce and funnel bot action inventories | No actuator exists yet |
