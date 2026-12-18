# 15. Bots and campaign automation

The design brief is `plans/BOTS.md` (B1–B29); decisions D-244 onward in `ssot-docs/docs/DECISIONS.md` record the changes. Code: `services/bots/`, `api/bots.py`, `office-ui/src/components/bots/`.

## 15.1 Concept

A **bot** is a standing assistant: a name, a goal, its own instructions, a set of skills, knowledge documents, limits, and **triggers** that start runs. A **run** is an ordinary agent mission (D10): the same loop, tools, grounding and visuals as chat, with a bot brief added, some extra tools, and a typed result at the end. Bots read data and propose changes; people approve (D11). One worker runs every bot, whatever its template (D13).

Live state on 2026-12-18: one bot, **Campaign Execution** (brand 20), 276 runs in total, with two cron triggers and no signal, watch or webhook trigger. The Marketing and Campaign Pilot bots that existed earlier were deleted; their templates remain. So live-monitor findings currently get no bot diagnosis (GAP-18).

## 15.2 Templates (`config/bots/*.yaml`)

| Template | Role | Default triggers and contexts |
|----------|------|-------------------------------|
| `campaign_execution` | Daily campaign execution plan and hourly tracking, delivered as a PDF | Live: two cron triggers, `0 9 * * *` (plan) and `30 10-23 * * *` (hourly update, mode `track`), each with the `plan` context (D-276 plan figures; checkpoints 11, 14, 17, 20 h, release at 17 h) |
| `campaign_pilot` | Runs its own Meta campaigns for conversions and profit, within a scope | Needs `scope = {campaigns: {id: name}, max_daily_budget}`; bot context `pilot` (live state of its campaigns); a campaign may belong to only one enabled Pilot |
| `marketing` | Paid media watch (Meta) | Signal trigger on live-monitor findings; writes the cause and recommendation onto each finding |
| `blank` | Empty bot | none |

Skills (`config/bots/skills/*.yaml`) are reusable instruction blocks with the tools they bring: `meta_ads` (reads), `meta_ads_diagnostics`, `meta_ads_rules`, `meta_ads_actions` (brings `propose_ad_change`), `google_ads` (reads only). A bot may edit its own copy of a skill; "Update to the ready-made version" restores the library text.

## 15.3 Triggers

| Kind | Fires when | Notes |
|------|-----------|-------|
| `cron` | Its cron expression is due in its time zone (`croniter`) | Carries a task, title, its own email recipients, optional `plan` context and `quiet` flag |
| `signal` | A new open finding in `monitor.finding_events` matches its detector prefix and severities | Cursor on the event id; diagnosis notes are skipped |
| `watch` | A watched live read changes in the watched fields (`tracking.py`) | Sees changes made outside Seleric, such as in Ads Manager |
| `webhook` | `POST /hooks/bots/{trigger_id}` with header `x-bot-secret` | Any wrong secret or unknown trigger is a 404 |
| `chat` | A person writes to the bot (`POST /v1/bots/{id}/chat`) | Never emailed; may change the bot's settings through the settings tools |
| `manual` | Run now with a message | Never emailed |

Runs with no person waiting merge into the bot's queued run (the `merged` list keeps every trigger) and count toward `max_scheduled_runs_per_day`. A run-now with no message enqueues as `cron`, so it is delivered like the schedule.

## 15.4 Anatomy of a run (`worker.execute`)

1. **Claim.** `bots-cron` ticks every `BOTS_TICK_S` (15 s): schedule due triggers, check watches, claim queued runs (at most `BOTS_CONCURRENCY` (2) at once, one per bot), and run decision upkeep.
2. **Recall.** Memories and knowledge from Hindsight (the bot's bank and the brand's shared bank), the bot's documents list, and open findings.
3. **Track.** For runs after the first, a snapshot of the watched live reads compares the previous brief with now.
4. **Contexts.** Each declared context runs its `prepare` (D13): `plan` (trigger) reads the 09:00 plan figures, actuals and the day forecast (`plan.py`, `day_forecast.py`); `pilot` (bot scope) reads the live state of the Pilot's campaigns (`pilot_state.py`); `repeats` compares with the last brief's recommendations (`repeats.py`). Their facts are stated by code (D12).
5. **Mission.** `run_v3_mission` with the bot brief, a `TurnPolicy` (deep turn, turn budget `BOTS_TURN_BUDGET_S`, tool allowlist), the template's skills and tools, `propose_ad_change`, `ad_change_settings`, `read_document`, `a06_meters` and `submit_run_result`. Every run but a chat run must hand over a `RunResult` through `submit_run_result`; one that does not is asked again, then ends `unverified`.
6. **Report.** `report.build` restates figures from code: banded checks from the latest `bot_eda` (today so far against p10/p50/p90 for the same hours), movers, decisions, and the contexts' verdicts; the final answer carries code-written blocks.
7. **Record.** Finish the run; copy every tool call to `bots.activity`; open decisions (15.7); `contexts.record`; write the analysis onto the finding for signal runs (`finding_handoff.py`); retain a calm verdict or operator note in Hindsight.
8. **Deliver.** 15.9.

A run whose model chain fails before any tool call is requeued rather than failed (`test_llm_requeue.py`). The mission timeout for bots is `MISSION_TIMEOUT_S` (660 s deployed in `bots-cron`).

## 15.5 Proposals and approval

The model never holds a write tool. `propose_ad_change(calls, summary, reason)` (`proposals.py`):

1. Checks the tenant limits in `live_monitor.yaml` `tenants.<brand>.actions`: budget step at most `budget_step_pct` (20 %), a raise at most `max_raise_pct` (10 %), never below `min_daily_budget_minor`, at least 3 h since the last change to the same budget, and not on a campaign another Pilot owns.
2. Sends each call to Core MCP with `validate_only`, so Core checks the brand allow-list, the write targets, its caps and the live state, and returns valid or a reason.
3. Files the proposal (expires at the end of the IST day) and opens a decision.

Approval comes from the Today page's Decide panel or the Bots inbox (`POST /v1/bots/{bot_id}/proposals/{request_id}/approve`, or `…/runs/{run_id}/proposals/{index}/approve` for a recommendation in a report). The approver is the signed-in person with admin or ads permission, or, without sign-in, a name from `ADS_APPROVERS` (13.15). Approval runs the calls in order through MCP; the confirmation token stays on the server. A change is done only when MCP reports success **and** a read-back of the live value matches. Every step is written to `bots.activity`.

## 15.6 Autonomy (`auto_apply`)

`limits.auto_apply` (0 or 1, per bot) decides whether a filed proposal is approved in the same turn. It is 0 for every bot. Even when it is 1, `ADS_ACTIONS_ENABLED`, the tenant limits and MCP's guardrails still apply. Changing a bot's autonomy, recipients, ad scope or limits needs the owner's approval (8.4).

Other limits (`DEFAULT_LIMITS`): `max_scheduled_runs_per_day` 24, `max_tool_calls` 40, `max_pending_proposals` 5.

## 15.7 Decision ledger and measurement (`decisions.py`)

Every recommendation becomes a decision row: `open` (recommended), `taken` (applied by an approval, or seen on Meta by a watch, including changes made in Ads Manager and new campaigns going live), or `dropped` (rejected, another option approved, or no longer applicable). A taken decision is measured at 3, 24 and 72 h (`CHECKPOINTS_H`): the campaign's spend and attributed orders in the hours since the change against the same hours of the seven days before, with orders judged by a Poisson test. A raise or resume works when orders rise and shows no clear change when they hold; a cut works when orders hold or rise (D-280); orders clearly lower mean Not working; pauses and launches get no verdict. No verdict is read while order data has not reached those hours. The page shows Working, Not working or No clear change at 24 h, and Kept, Not working or No clear change at 72 h. Each decision has its own thread for questions. The Decisions page and `GET /v1/bots/decisions` show them.

## 15.8 Repeats and quiet briefs

An hourly brief must not repeat a recommendation nobody acted on as if it were new (FR-BOT-16). `repeats.py` compares with the last brief: a recommendation on a campaign that is not spending is dropped; one already made reads "still waiting since hh:mm"; an unchanged brief is not `action_needed` for it. A cron trigger with `quiet: true` emails only when the run changed something on Meta or newly needs a person.

## 15.9 Delivery (`delivery.py`, rule B20)

| Run | Notification feed | Email |
|-----|-------------------|-------|
| Cron (scheduled) | Always | To the trigger's own recipients, else the bot's; PDF attached when built |
| Automatic (signal, watch, webhook) ending `action_needed` | Yes | Yes |
| Automatic ending `unverified` twice in a row | Yes | Yes |
| Chat or manual | No | No |
| Any run that `failed` | Yes | No ("Run failed; not emailed") |

The operator chose the recipients when configuring the bot; that choice is the approval for these summaries (D-257). The send goes through the mail service, so one sender wins and the status is recorded.

## 15.10 Memory and knowledge (`hindsight.py`)

Each bot has its own Hindsight Cloud bank; each brand has a shared bank. Runs recall before the mission and retain calm verdicts and operator notes after it. Documents (SOPs, playbooks) uploaded to a bot or the brand are searchable with `read_document` (bots) and `search_brand_documents` (chat). Hindsight is a cloud service; without it runs continue without recall.

## 15.11 Today, Campaigns and the hot path

The Marketing pages read the per-brand hot store (D16): Today shows the day's orders, sales, spend and ROAS against the plan and the day forecast (`day_forecast.py`, Chronos with a fallback), the Decide panel for pending proposals, live-monitor alerts and the A06 meter (`peer_meter.py`); Campaigns lists live campaigns with our attribution (D15). `hot-refresher` fills the store every 60 s and builds the Campaign Execution working pack every 300 s; the request path never calls MCP. Today's thresholds and labels are settings (`today_settings.py`, `/v1/bots/today/settings`).

## 15.12 Limits and known gaps

- Bots are visible to every signed-in person (GAP-15); approval needs ads permission.
- Bot verdicts are not yet scored against outcomes (GAP-3).
- An expired stop-rule pause is not re-filed while its finding stays open (GAP-10).
- Brand `"20"` is a default in several routes (GAP-12).
- Google Ads has read skills only; there are no Google write actions (GAP-16).
- No bot has a signal trigger, so live findings carry no cause or recommendation (GAP-18).
