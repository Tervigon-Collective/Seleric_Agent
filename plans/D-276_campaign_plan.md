# D-276 Campaign Execution plan on the Sunday-forecast template (2026-12-07)

Template: `reports/Tilting_Heads_Sunday_Forecast_29_Nov_2026 (1).pdf`. Its arithmetic was re-checked and holds:
- forecast: 50/25/25 blend = ₹97,056
- scenarios: 56% × net − spend
- break-even: ₹67,860
- pacing factor: 0.858
- planning case: 94 / 63 / 41

## Why
The 12:15 IST hourly brief on 2026-12-07 was wrong:
- **Sales and orders:** it said ₹67,796 and 23 orders by 11:00. It had summed sales over product-split rows, so a 3-item order counted 3 times. The truth was ₹29,509 by 11:00, and ₹44,036 / 17 orders for the whole day so far. The spend ratio was about 40%, not 21.9%. Yesterday was ₹70,827 incl. GST, not ₹1,16,104.
- **"No data" cells:**
  - The pnl and ad_pnl views have no hour grain.
  - The sandbox rejected the literals 0.4 and 0.5, which cost 3 of the run's 15 tool calls.
  - The model then never fetched the daily series.
- **Impact table twice:** the [[IMPACT]] block printed twice, because the marker was also mentioned in a sentence.

## Owner answers, verbatim, with how each was clarified
| Question | Answer | Applied as |
|---|---|---|
| Pause hourly until fixed? | "Pause now (Recommended)" | trg_3c525d1cc675 disabled 12:57 IST |
| Which email gets the template? | "Both (Recommended)" | 09:00 plan + hourly tracking |
| Sales basis | "Net sales like the PDF" | see the returns answer below |
| Spend limits | "40% of forecast and goal profit maximization" | clarified: "Cap + profit ranking (Recommended)" |
| Return spikes | first "Exclude and list them", then "return to be analysed duifferently" | clarified: "Separate, order-date rate (Recommended)" |
| Opening ceiling | "80% of the cap (Recommended)" | opening_share 0.80 |
| Plan timing | "hourly daily" | clarified: "9 a.m. daily plan + hourly"; trg_af64bf07ef68 paused until tested |
| Recipients | "Same 4 as hourly (Recommended)" | tripti, gaurav, parveen, pawan |

## Model (services/bots/plan.py; business numbers in the trigger's `plan` config)
- **Sales before returns:** S = dashboard net sales + closed returns posted. Forecast = 50% × 4 same weekdays + 25% × 8 same weekdays + 25% × 7 days. No day is dropped.
- **Return rate (r):** Shopify returns + RTO by order date, divided by sales before returns (gross − discounts − cancels), on orders 31–60 days old. Cohorts by order age: 31–60 days 8.4%, 61–90 days 6.8%, 91–120 days 9.8%, so the 31–60-day cohort looks settled.
- **Net forecast:** S × (1 − r).
- **Margin:** contribution before ads ÷ net sales over the same settled days.
- **Cap and opening ceiling:** cap = 40% × net forecast. Opening ceiling = 80% of the cap. The reserve is released from 5 p.m. only if the reforecast reaches the forecast and margin × reforecast − cap ≥ ₹5,000. Then: allowed = min(cap − spend, margin × reforecast − spend − cushion), floored at zero.
- **Pacing:** placement sales incl. GST, using the share of the day booked by each hour over the 4 same weekdays. Reforecast = placement so far ÷ share × k × (1 − r).
- **Campaign profit:** margin × the campaign's sales before returns × (1 − r) − its spend. The dashboard profit is shown beside it. Signals: Watch (new) / Fund first / Control / Reduce.

## Verified
- Unit tests: tests/unit/test_bot_plan.py.
- Live test runs with no email: run_e7a005907485 (track) and run_b0cadec3cd9b (plan). Both were dismissed.
- ClickHouse cross-checks:
  - placement sales and orders by hour
  - PMax spend and profit
  - 6 Dec ad spend of ₹36,810
  - a SKU window count

## Open (asked or flagged)
- Campaign ranking now uses modelled profit (brand margin, not per-campaign COGS). PMax: dashboard −₹52,765, modelled +₹22,270.
- Amazon returns are not in r. Amazon event-date returns are about 17–18% of gross.
- No hourly gross ex-GST or hourly campaign sales exist in Cube. Orders arrive 40–95 min late. The 10:15 reforecast is noisy.
- Today's 09:00 run failed on LLM_RATE_LIMITED twice (environmental).

## Audit 2026-12-07 15:00–16:00 IST (owner: "list all problems and bugs, fix their root cause")

| # | Problem | Root cause | State |
|---|---|---|---|
| 1 | Two email tests failing for days | `get_mail_runtime` replaced an installed runtime's contacts with the contacts file on every call | Fixed (mail/session.py); production builds from settings, unaffected |
| 2 | Decisions carried no budgets (`current`/`proposed` null) | The plan never showed live Meta budgets | Fixed: Live budget column from the run's snapshot (+ "no active ad") |
| 3 | Tracking summary line miscounted | The model classified Status and counted it | Fixed: `tracking.decisions` / `status_of` decide in code; [[DECISIONS]] block; `Proposal.action` |
| 4 | Already-at-target budget read "Not implemented" (found on live data) | Compared only to the last snapshot | Fixed: at the proposed value = Implemented |
| 5 | 5 p.m. reserve release would slip to ~7 p.m. | Release gated on the data cut (lags ~2 h) | Fixed: gated on the run's clock hour |
| 6 | 09:00 run failed (429 x2, then timeout) | Own token volume vs per-minute limit; requeues after 5 s / 10 s fell in the same minute | Fixed: rate-limited requeue waits ≥ 60 s |
| 7 | One extraction timeout lost an hour's decisions | Single 60 s extraction call, no retry | Fixed: one retry |
| 8 | Crashes on margin ≤ 0, missing pacing ratio, odd rows/config | No guards | Fixed: clear errors / "—" |
| 9 | Hourly cut ~2 h behind the clock | Upstream: orders and paid media both complete only ~2 h late | Not code; split cuts would gain nothing (both at 12:00 at 15:05) |
| 10 | Product-split double count (₹67,796 for ₹44,036) | metrics_query lets order measures be summed over product rows | Open: data-layer fix needs owner go (Agent_Core main push deploys) |
| 11 | Sandbox rejects owner constants (0.4, 0.5) | No-hardcoding literal guard | Open: owner question; plan no longer needs run_python |
| 12 | Decision extraction failing more often (0/day to 7 of 32 on 12-07); 2 of 2 failed in a live test | Shared Maverick deployment over its per-minute token limit (429); fallback gpt-5-mini times out at 60 s | Fixed for this bot: the "Decisions this hour" list is read in code (`report.decision_list`); the AI capacity itself is open (owner/infra) |
| 13 | A failed extraction read as "0 decisions" | `decisions()`/`block()` treated a missing list as empty | Fixed: "could not be read, none tracked" |
| 14 | The AI's decisions skip Reduce campaigns (15:15 test: CRABDASH, DOG HARNESS x2 losing in both windows, not in the list) | The model hedges; the list is not derived from the signals | Open: owner question (should code propose the list from the signals?) |

Checked, not bugs: net sales subtract RTO inside `returns_closed` (no double count with r); hourly spend includes Google
(6 Dec hourly = daily, ₹21,200 + ₹15,610); placement ₹48,533 / 18 to 13:00 ties to ClickHouse once 7 exchange-replacement
orders are excluded, as Cube does.
Amazon rate restated: refunds 17.9% of Amazon gross in the settled window (refund-paid date), ~34% over May–Dec
(batch postings Jul/Aug/Nov). Blend 9.6% at the settled window's Amazon share (12.7%), 8.7% at the last 28 days' (3.4%).
