# Meta (Facebook/Instagram) Ads Delivery Mechanics and Operating Rules for an Autonomous D2C Agent

Context: India, INR, ~₹2k-5k daily budget per campaign, pet products. Current as of 2026-12-16.
Labels used below: **[OFFICIAL]** = Meta developer docs, developer blog or engineering blog. **[SECONDARY-OF-OFFICIAL]** = a third party quoting or paraphrasing Meta help text I could not fetch directly. **[HEURISTIC]** = practitioner or vendor rule of thumb, not a Meta rule.
Method note: Meta Business Help Center pages (facebook.com/business/help/...) returned only their titles to the fetcher. jonloomer.com returned HTTP 403. So all Help Center claims below come second-hand, through other sites quoting them. developers.facebook.com and engineering.fb.com fetched fine.

## 1. Learning phase: definition, exit threshold, significant edits, Learning Limited, pausing

### Takeaway
An ad set leaves learning after about 50 optimisation events in the 7 days after its last significant edit. The API exposes this per ad set as `learning_stage_info` (status LEARNING / SUCCESS / FAIL, plus `last_sig_edit_ts`). Significant edits include targeting, placement, optimisation-event, bid-strategy and creative changes (adding an ad), large budget or bid changes, and pausing for 7 days or more. Meta publishes no % threshold for budget changes. The "20%" figure is folklore. At ₹2k-5k a day, most pet-product purchase ad sets will not reach 50 purchases a week, so they will sit in Learning Limited / FAIL. The agent must expect that state and work around it.

### Cited Findings
- [SECONDARY-OF-OFFICIAL] Meta's help text: ad sets exit learning "after about 50 results in the week after the ad set's last significant edit." — [ppc.land](https://ppc.land/learning-phase/); [Hightouch](https://hightouch.com/blog/the-learning-phase)
- [SECONDARY-OF-OFFICIAL] Significant edits listed: changes to targeting, placements, optimisation event or bid strategy; adding a new ad; pausing for more than 7 days; large budget or bid changes. — [ppc.land](https://ppc.land/learning-phase/)
- [SECONDARY-OF-OFFICIAL] Pausing an ad set, or the campaign it is in, for 7 days or longer is a significant edit. Learning restarts when it is turned back on. — [Smartly support](https://smartlyiosupport.zendesk.com/hc/en-us/articles/360003603833-Meta-learning-phase-and-Smartly-optimization-features); [Clicksgeek](https://clicksgeek.com/meta-learning-phase/); [Jon Loomer](https://www.jonloomer.com/facebook-ads-edits-learning-phase/)
- [HEURISTIC / unresolved] Budget-change threshold: one source says ">~20%" resets learning, another "<30%" is safe. Tinuiti says it "depends on the magnitude." One writer says there is "no exact answer… for exactly what constitutes a Significant Edit for a budget change." — [Hightouch](https://hightouch.com/blog/the-learning-phase); [Platzi course](https://platzi.com/cursos/meta-ads-2025/safe-meta-ads-changes-that-skip-relearni/); [Tinuiti](https://tinuiti.com/?p=8506); [Medium/StepOne](https://medium.com/steponegrowth/facebook-ads-what-changes-cause-ad-sets-to-reenter-the-learning-phase-9edd8ad266c4)
- [HEURISTIC] Batch the edits you must make, so learning resets only once. — [Hightouch](https://hightouch.com/blog/the-learning-phase)
- [OFFICIAL] `learning_stage_info`: "Info about whether the ranking or delivery system is still learning for this ad set." — [Marketing API ad set reference](https://developers.facebook.com/docs/marketing-api/reference/ad-campaign/)
- [OFFICIAL] Learning stage info is returned only for **active** ad sets, and **not** for Dynamic Creative ad sets. `status` is LEARNING (still learning), SUCCESS (exited) or FAIL ("isn't generating enough results to exit the learning phase", i.e. Learning Limited). `last_sig_edit_ts` is the time of the last edit that sent the ad set back into learning. The conversion count runs from the last significant edit and reads 0 once the ad set has exited successfully. — [ad-campaign-learning-stage-info reference](https://developers.facebook.com/docs/marketing-api/reference/ad-campaign-learning-stage-info) (via search summary of the page)
- [OFFICIAL] Under Advantage campaign budget, optimisation goals cannot be edited once the campaign runs ads, and all ad sets must share the campaign's bid strategy. — [Advantage Campaign Budget guide](https://developers.facebook.com/documentation/ads-commerce/marketing-api/bidding/guides/advantage-campaign-budget.md)
- [HEURISTIC / inconsistent rollout] A lower threshold, "10 optimized events in three days", was seen for some purchase and app-install campaigns from about June 2024. Loomer saw an account flip from 10 back to 50. Meta's docs still state 50 / 7 days. Another vendor claims 25 events, which conflicts with the rest. — [Jon Loomer: Is the Learning Phase 10 or 50 Events?](https://www.jonloomer.com/learning-phase/); [Jon Loomer QVT](https://www.jonloomer.com/qvt/is-the-learning-phase-changing/); [Madgicx](https://madgicx.com/blog/meta-lowers-learning-phase-requirement-for-select-campaigns); [Mobvista (25 events, conflicting)](https://xmp-stats-cn.mobvista.com/en-blog/docs/How-to-benefit-from-meta-simplifying-ad-campaigns-lower-learning-phase-requirements-ahead)
- [HEURISTIC] Loomer (Oct 2025) argues "the learning phase is just a label": delivery keeps optimising either way, so the label should not drive decisions on its own. — [Jon Loomer pubcast](https://pubcast.jonloomer.com/the-learning-phase-is-just-a-label/)

### Inferences
- Unit economics: at ₹3k/day (₹21k/week) and a ₹500-₹1,000 CPA for pet products, an ad set gets about 21-42 purchases a week. That is below 50, so purchase-optimised ad sets at these budgets often show FAIL. Options: consolidate (fewer ad sets, one campaign budget), accept Learning Limited, or optimise a higher-funnel event (Add to Cart) if purchase volume is far too low. The last option is a trade-off for a person to decide, not an agent default.
- Where edits reset learning: learning is tracked **per ad set**. Campaign-level edits reach ad sets in two ways. A campaign budget change counts as a budget change for the ad sets it funds (inferred). Pausing the campaign for 7 days or more resets learning (Smartly). Ad-level edits that add or swap creative count as significant edits for the parent ad set. Pausing a single ad among several is not listed as a significant edit (unverified).
- A short pause (under 7 days) is not a listed significant edit. Even so, the agent should read "pause then resume" as producing a delivery re-ramp and treat the first day after resume as noisy (inference, not sourced).
- Agent guardrail: read `learning_stage_info.last_sig_edit_ts` before any edit. Allow at most one batched significant edit per ad set per learning window. Treat a status of FAIL as normal at low budgets, never as a kill signal by itself.

### Gaps
- I could not fetch Meta's own Help Center text ("About the learning phase", "About significant edits"), so the exact current list and any budget wording are second-hand.
- No source gives a Meta-official % for budget or bid changes.
- I found no official statement on whether **lowering** a budget counts the same as raising it.
- I found no official statement on how ad-level **text/creative edits to an existing ad** (rather than adding an ad) are classed. These edits also send the ad back to review.

## 2. Budget scaling: official mechanics, heuristics, 2024-2026 changes

### Takeaway
Officially, a daily budget is a **weekly-averaged target**: spend can reach 175% of the daily budget on a given day, capped at 7x daily per week. Ad set budget sharing (up to 20% of an ad set's budget) and the unified Advantage+ sales campaign structure (legacy ASC API removed in v25.0, Q1 2026) are the main structural changes. The "≤20% every 48-72h" scaling rule is practitioner folklore with no Meta backing.

### Cited Findings
- [OFFICIAL] With ad set budget sharing on, "we may spend up to 75% over your daily budget." Max daily spend = (daily budget + shared daily budget) x 1.75. Max weekly spend = (daily + shared) x 7. — [Ad set budget sharing guide](https://developers.facebook.com/documentation/ads-commerce/marketing-api/bidding/guides/adset-budget-sharing)
- [SECONDARY-OF-OFFICIAL] The Help Center sets a per-day cap of 175% of daily budget and a weekly cap of 7x daily (week ending Saturday midnight). The allowance was previously 25% over. — [Jon Loomer: Updates to Meta Ads Budgeting](https://www.jonloomer.com/updates-to-meta-ads-budgeting/); [Jon Loomer pubcast](https://pubcast.jonloomer.com/videos/meta-can-spend-up-to-75-over-your-daily-budget/)
- [OFFICIAL, stale] The Marketing API budgets overview still says "up to 25% more than your daily budget may be spent." This conflicts with the 75% figure above and is probably out of date. — [Budgets overview](https://developers.facebook.com/documentation/ads-commerce/marketing-api/bidding/overview/budgets.md)
- [OFFICIAL] Bid and budget amounts are given in the account currency's minimum denomination (for INR, paise; e.g. ₹3,000 = 300000). — [Budgets overview](https://developers.facebook.com/documentation/ads-commerce/marketing-api/bidding/overview/budgets.md)
- [OFFICIAL] Ad set budget sharing shares "up to 20% of your daily budget with other ad sets" in the same campaign. Details:
  - Campaign-level field: `is_adset_budget_sharing_enabled`. From v24.0 it **must** be passed True/False whenever ad-set-level budgets are used.
  - Daily budgets only. Same bid strategy across all ad sets. Applies only to new and duplicated campaigns.
  - Cannot be turned on mid-flight (error 3858418). Can be turned off.
  — [Ad set budget sharing guide](https://developers.facebook.com/documentation/ads-commerce/marketing-api/bidding/guides/adset-budget-sharing)
- [OFFICIAL] Advantage campaign budget (CBO) "distributes your campaign budget in real time." Further rules:
  - Ad set min/max spend limits are best-effort.
  - `pacing_type` is defined at campaign level.
  - Campaigns with more than 70 ad sets cannot change bid strategy or turn CBO off.
  - Disabling CBO requires budgets for every ad set.
  — [Advantage Campaign Budget guide](https://developers.facebook.com/documentation/ads-commerce/marketing-api/bidding/guides/advantage-campaign-budget.md)
- [OFFICIAL] Advantage+ sales/app unified experience (blog dated 2025-06-03):
  - `advantage_state_info` is read-only from v23.0. Values: ADVANTAGE_PLUS_SALES / ADVANTAGE_PLUS_APP / DISABLED.
  - To be Advantage+ "ON", a campaign needs Advantage+ campaign budget, Advantage+ audience in at least one ad set, and Advantage+ placements in all ad sets.
  - The legacy ASC/AAC create/update path is blocked on v24.0 and removed on all versions in v25.0 (Q1 2026).
  — [Meta developer blog](https://developers.facebook.com/blog/post/2025/06/03/advantage-plus-campaign-experience-for-sales-and-app/)
- [OFFICIAL] Lowest-cost bidding: "Costs can rise as you exhaust least expensive opportunities or as you increase budget." This is Meta's own statement that scaling raises marginal CPA. — [Bid strategy overview](https://developers.facebook.com/documentation/ads-commerce/marketing-api/bidding/overview/bid-strategy.md)
- [OFFICIAL] API hard limit: an ad set budget may change only **4 times per hour**. A 5th change blocks budget edits on that ad set for an hour (error 613/1487632). — [Rate limiting](https://developers.facebook.com/docs/marketing-api/overview/rate-limiting)
- [HEURISTIC] "Raise the budget 10 to 20% every few days" is repeated in almost every guide, but Meta publishes no such rule. Others say 30%. Cadence advice ranges from 20-30% every 24-48h to 20% weekly. — [Superscale](https://superscale.ai/learn/how-to-scale-facebook-ads/); [Coinis](https://coinis.com/how-to/vertical-scaling-facebook-ads); [Stackmatix](https://stackmatix.com/blog/meta-ads-scaling-framework); [Madgicx](https://madgicx.com/blog/how-to-scale-facebook-ads)
- [HEURISTIC] CBO is easier to scale vertically. ABO suits horizontal scaling (duplicate winners to new ad sets or audiences), but each new ad set needs fresh ads and its own learning. — [TheOptimizer](https://theoptimizer.io/blog/vertical-vs-horizontal-scaling-on-meta-ads-when-to-use-each-and-how-to-automate-both); [Tryatria](https://www.tryatria.com/blog/how-to-scale-facebook-ads-profitably)
- [HEURISTIC] Loomer questions how much budget sharing differs from CBO with ad-set min/max limits. — [Jon Loomer QVT](https://www.jonloomer.com/qvt/ad-set-budget-sharing/)

### Inferences
- Under daily-budget flex, a single day's spend can reach ₹5,250 on a ₹3,000 budget (175%). The agent must judge pacing against the **weekly 7x cap**, not daily totals, and must not raise an alarm when one day runs 1.5x budget.
- Recommended agent policy:
  - Scale vertically in steps of 15-20% at most, no more than once per 48-72h, and only when the ad set has stable post-attribution-lag data. This is heuristic, but cheap insurance.
  - Larger jumps go through duplication (new learning), so the proven ad set is not disturbed.
  - Never exceed 4 budget writes per ad set per hour.
- New campaigns should be built in the unified Advantage+ structure, with `advantage_state_info` read back to confirm the state. The ASC create endpoints are gone.

### Gaps
- I found no dated official announcement of the 25%→75% change. Loomer covered it, probably in 2024-2025. The exact date is unverified.
- I found no official data on whether budget changes count as significant edits under CBO vs ABO.
- No 2026-specific budget changes were found beyond the above.

## 3. Launch monitoring: wait times, delivery ramp, baselines, minimum data, attribution lag

### Takeaway
No official Meta "wait N hours" rule was found. The official constraints are three:
- Learning runs until about 50 events in 7 days.
- Spend is weekly-averaged, so intraday pacing is uneven.
- Conversions arrive late: modeled conversions can take hours to days, and since 2026-01-12 the API returns only 1d_click, 7d_click, 28d_click, 1d_view and 1d_engaged-view windows.

Early reads systematically **understate** conversions and ROAS.

### Cited Findings
- [OFFICIAL] From 2026-01-12 the Ads Insights API no longer returns `7d_view` or `28d_view` in `action_attribution_windows`. 1d_click, 7d_click, 28d_click, 1d_ev (engaged view) and 1d_view remain. The same change limits history:
  - Hourly breakdowns (`hourly_stats_aggregated_by_advertiser_time_zone` / `..._by_audience_time_zone`): 13 months.
  - Unique-count breakdowns: 13 months.
  - `frequency_value` breakdown: 6 months.
  - Totals: 37 months.
  — [Meta developer blog 2025-10-16](https://developers.facebook.com/blog/post/2025/10/16/ads-insights-api-metric-availability-updates/); [OCC 2025](https://developers.facebook.com/docs/marketing-api/out-of-cycle-changes/occ-2025)
- [OFFICIAL] Insights limitations warn that delivery in learning may be unstable ("we might unstablized delivery performances" — sic). — [Ad set reference](https://developers.facebook.com/docs/marketing-api/reference/ad-campaign/)
- [HEURISTIC/vendor] Modeled conversions are released after enough aggregate signal, "often 24 to 72 hours." Conversions may appear hours or days after the ad interaction. — [Improvado](https://improvado.io/blog/facebook-ads-data-challenges); [Cuttable help](https://intercom.help/cuttable/en/articles/13417118-meta-ad-metrics-and-cuttable); [Aimerce (72h)](https://www.aimerce.ai/blogs/why-are-my-meta-ad-results-delayed-by-72-hours)
- [HEURISTIC] "Creative limited" can show on new ads still ramping. Wait about 48 hours before acting. — [Tryatria](https://tryatria.com/blog/meta-creative-fatigue-diagnose-and-fix-2026)
- [HEURISTIC] Advertisers kill campaigns too early during learning. — [Pixis](https://pixis.ai/blog/ai-learning-phases-why-advertisers-kill-campaigns-too-early/)
- [OFFICIAL] Daily budgets are paced across the day, and lifetime budgets across the ad set's lifetime. Spend varies by day with opportunity. — [Budgets overview](https://developers.facebook.com/documentation/ads-commerce/marketing-api/bidding/overview/budgets.md)

### Inferences
- **Launch-hour bias.** An ad set launched at 15:00 IST has only a partial first day, and pacing is opportunity-driven. Compare day-1 cumulative spend and results against the **same hours** of a reference ad set, using the hourly breakdown in advertiser time zone. Never compare against a full-day baseline. Judge day 1 on delivery health only: spending at all, CPM sane, CTR sane, no disapprovals.
- **Minimum data before a performance verdict.** No official number exists. A defensible rule, combining the heuristics with statistics:
  - At least 72h since launch or last significant edit.
  - Spend of at least 1-2x target CPA. For a CPA of about ₹600, that is ₹600-1,200 per ad.
  - At least ~1,000-2,000 impressions per ad before judging CTR.
  - Purchase or ROAS verdicts only on data at least 72h old, because of attribution and modeling lag. Re-pull the trailing 7 days daily: past days' conversions change.
- **Attribution-window bias.** The 7d_click count for yesterday is incomplete until 7 days later. Early "ROAS dropped" signals are often lag. Compare like-for-like: same age of data, or 1d_click only, for early reads.

### Gaps
- No official Meta statement on how long conversions take to post to Insights.
- No official intraday delivery-ramp pattern by hour for India.
- No official minimum-impression guidance.
- I did not verify Meta's statement on ad-review timing. Commonly cited as "most ads reviewed within 24 hours", but unverified.

## 4. Creative fatigue, lifespan, Andromeda, Advantage+ creative

### Takeaway
Meta officially exposes fatigue as a per-ad level (LOW/MEDIUM/HIGH) through a **creative fatigue webhook**. Meta describes fatigue as falling CTR and rising cost per action from repeated exposure. Ads Manager statuses ("Creative limited" / "Creative fatigue") are cost-per-result-based, not frequency-based. Andromeda (Dec 2024) is a retrieval-stage model built to handle exploding creative volume. Practitioners read it as "creative diversity is the new targeting". That reading is heuristic.

### Cited Findings
- [OFFICIAL] The creative fatigue webhook "notifies you when an ad's creative fatigue level changes." Details:
  - Fatigue "rises as an audience sees the same creative repeatedly," usually "a falling click-through rate and a rising cost per action."
  - Payload: `ad_account_id`, `adgroup_id`, `creative_fatigue_level` (LOW/MEDIUM/HIGH), `creative_fatigue_message`.
  - Suggested checks: daily frequency and CTR, plus `cost_per_action_type`.
  - Suggested remedies: new ad with different images or videos, broader audience, Advantage+ creative.
  — [Creative fatigue webhook](https://developers.facebook.com/documentation/ads-commerce/marketing-api/ads-webhooks/creative-fatigue)
- [SECONDARY-OF-OFFICIAL] Ads Manager "Creative limited" = cost per result above your past ads but under 2x. "Creative fatigue" = 2x or more. No frequency threshold is published. Exposure is counted across campaigns from the same Page. — [Madgicx glossary](https://madgicx.com/glossary/ad-fatigue); [Jon Loomer](https://www.jonloomer.com/creative-fatigue-meta-ads/)
- [HEURISTIC] Typical decay order: frequency rises → CTR falls → cost per result rises. If CPR jumps **without** a CTR fall, suspect the landing page, offer or tracking, not fatigue. — [Relevant Audience](https://www.relevantaudience.com/meta/ad-fatigue/)
- [HEURISTIC] Frequency triggers of 2.5-3.0 for prospecting, or 3-4. Refresh cadence 2-4 weeks. Derive your own threshold by plotting frequency against CTR and CPR. — [Tryatria](https://tryatria.com/blog/meta-creative-fatigue-diagnose-and-fix-2026); [Relevant Audience](https://www.relevantaudience.com/meta/ad-fatigue/); [imagine.art](https://www.imagine.art/blogs/hook-rate-vs-hold-rate)
- [HEURISTIC] Hook (thumbstop) rate = 3-second video views / impressions. 20-40% is "generally solid" per Motion. Below 20% is a warning. Hold rate target 25% or more, depending on video length. Fatigue often shows first as a falling hook rate while hold stays steady; the fix is a new hook. — [Motion glossary](https://motionapp.com/library/glossary/thumbstop-rate); [Launchcodex](https://launchcodex.com/blog/creative-brand-strategy/how-to-measure-creative-performance-beyond-ctr/); [imagine.art](https://www.imagine.art/blogs/hook-rate-vs-hold-rate)
- [OFFICIAL] Andromeda (engineering blog, 2024-12-02):
  - It is the **retrieval** stage, narrowing "tens of millions of ad candidates" to "a few thousand" for ranking.
  - Reported gains: +6% recall, +8% ads quality on selected segments, 10,000x model capacity.
  - Its hierarchical index is built to scale to GenAI creative volume ("more than a million advertisers… more than 15 million ads in a month").
  - Advertisers new to Advantage+ creative saw +22% ROAS.
  - A planned move should yield "a more diverse set of ad candidates."
  — [Meta Engineering: Andromeda](https://engineering.fb.com/2024/12/02/production-engineering/meta-andromeda-advantage-automation-next-gen-personalized-ads-retrieval-engine/)
- [HEURISTIC] Practitioner reading of Andromeda: near-duplicate ads add little. Supply genuinely different concepts, angles and formats so the system can match variants to people. — [Jon Loomer: Meta Andromeda](https://www.jonloomer.com/meta-andromeda/); [The Drum](https://www.thedrum.com/profile/golley-slater-group/article/creative-is-the-new-targeting-what-meta-s-andromeda-means-for-marketers); [Dentsu](https://www.dentsu.com/ae/en/our-latest-thinking/meta-andromeda-strategy)
- [UNVERIFIED] Claims of a "Creative Similarity Score >60% triggers retrieval suppression" and "20-30 creatives" per campaign come from a Medium post. No Meta source supports them, so do not encode them. — [Medium](https://medium.com/@tentenco/meta-ads-strategy-2026-why-andromeda-gem-and-ios-26-broke-the-old-playbook-78cba1ad4820)

### Inferences
- Agent signals, in priority order:
  1. Subscribe to the creative-fatigue webhook (official, free signal).
  2. Daily per-ad trend of frequency, link CTR, hook rate, CPM and CPR against that ad's own first-7-day baseline.
  3. Declare fatigue when CTR or hook rate falls about 20-30% from baseline while frequency rises (heuristic threshold, tune per account).
- Pet D2C with small budgets reaches modest audiences, so frequency builds slowly in broad prospecting but fast in retargeting. Use separate thresholds.
- Refreshes should be new concepts (different hook or angle), not recolours, to fit the Andromeda reading. Adding an ad is a significant edit, so batch refreshes.

### Gaps
- No official numeric thresholds behind the LOW/MEDIUM/HIGH webhook levels.
- No credible, dated, D2C-specific creative-lifespan study found. Motion, Foxwell and CTC primary data were not fetched.
- No official Meta statement on how many creatives per ad set is optimal post-Andromeda.

## 5. Decline detection before losses: leading vs lagging indicators, stop-loss

### Takeaway
No official Meta stop-loss guidance was found. Meta's own framing gives the order of signals: rising frequency, then falling CTR, then rising cost per action. Its rules on Learning Limited and lowest-cost bidding say costs rise as cheap inventory is used up. The workable stop-loss combines leading engagement metrics (fast, high-volume) with a lagging CPA/ROAS check gated on data age.

### Cited Findings
- [OFFICIAL] Fatigue = falling CTR and rising cost per action. Check frequency and CTR day by day, and `cost_per_action_type`. — [Creative fatigue webhook](https://developers.facebook.com/documentation/ads-commerce/marketing-api/ads-webhooks/creative-fatigue)
- [OFFICIAL] Costs rise as least-expensive opportunities are used up or budget increases. — [Bid strategy overview](https://developers.facebook.com/documentation/ads-commerce/marketing-api/bidding/overview/bid-strategy.md)
- [HEURISTIC] CPR rising with flat CTR points downstream (landing page, offer, tracking), not creative. — [Relevant Audience](https://www.relevantaudience.com/meta/ad-fatigue/)
- [HEURISTIC] Diagnose on a 14-day, daily-broken-down view with Frequency, link CTR, CPM and CPR columns. — [Madgicx glossary](https://madgicx.com/glossary/ad-fatigue)
- [HEURISTIC] Conversions can lag 24-72h, so CPA/ROAS for recent days is understated. — [Improvado](https://improvado.io/blog/facebook-ads-data-challenges)

### Inferences
- Leading indicators (hours to a day, high counts):
  - CPM. Rising means auction or competition pressure; seasonal around Diwali / sale events in India.
  - Link CTR and hook rate. Falling means creative wear.
  - CPC, which combines the two above.
  - Landing-page-view rate and add-to-cart rate. Falling means site or offer problems.
- Lagging indicators: purchase CVR, CPA, ROAS. Use them only on data at least 72h old, or 1d_click for quick reads.
- Stop-loss pattern (heuristic, needs approval per the project's meta-changes rule):
  - Per ad: pause if spend ≥ 2-3x target CPA with 0 purchases **and** ATC rate is below baseline.
  - Per ad set: reduce, don't pause, if trailing-3-day (lag-adjusted) CPA is 1.5x target or worse. Pausing for 7 days or more resets learning, and short pauses still re-ramp.
  - Always cross-check tracking health (pixel/CAPI event counts against store orders) before blaming the ads.

### Gaps
- No official or credible quantitative stop-loss thresholds were found. All numbers above are inference and need back-testing on the brand's own data.

## 6. Dayparting and bid strategies

### Takeaway
The API supports ad scheduling through `pacing_type: ["day_parting"]` (campaign level under CBO) plus `adset_schedule`. Practitioners and the Help Center widely say scheduling needs a **lifetime budget**, but the fetched API docs do not say so explicitly. There are four bid strategies:
- Lowest cost / highest volume (default, no cost control).
- Cost cap ("cost per result goal").
- Bid cap (hard per-auction ceiling).
- Min ROAS ("ROAS goal").

The capped strategies can under-spend.

### Cited Findings
- [OFFICIAL] `adset_schedule` holds `start_minute`/`end_minute` (0-based minute of day), `days` (0-6, 0 = Sunday) and `timezone_type` (USER default, or ADVERTISER). `pacing_type` is "standard by default or using ad scheduling." — [Ad set reference](https://developers.facebook.com/docs/marketing-api/reference/ad-campaign/)
- [OFFICIAL] `day_parting` is a `pacing_type` value. Under Advantage campaign budget, "Define the `pacing_type` in the campaign level." The page does not state a lifetime-budget requirement. — [Advantage Campaign Budget guide](https://developers.facebook.com/documentation/ads-commerce/marketing-api/bidding/guides/advantage-campaign-budget.md)
- [OFFICIAL] `daily_budget` is allowed only for ad sets lasting more than 24h. `lifetime_budget` requires `end_time`. — [Ad set reference](https://developers.facebook.com/docs/marketing-api/reference/ad-campaign/)
- [OFFICIAL] `LOWEST_COST_WITHOUT_CAP`: automatic bidding, shown as "Highest Value" for value optimisation, no cost control. — [Bid strategy overview](https://developers.facebook.com/documentation/ads-commerce/marketing-api/bidding/overview/bid-strategy.md)
- [OFFICIAL] `COST_CAP`:
  - "Adherence to cost cap limits is not guaranteed." It "May not spend full budget."
  - Requires `bid_amount`, `billing_event=IMPRESSIONS` and standard pacing (so it is **not** combinable with day_parting per this doc).
  — [Bid strategy overview](https://developers.facebook.com/documentation/ads-commerce/marketing-api/bidding/overview/bid-strategy.md)
- [OFFICIAL] `LOWEST_COST_WITH_BID_CAP`: never exceeds `bid_amount`. "Bid is not the cost you'll see in reporting." May under-spend, and needs more management. — [Bid strategy overview](https://developers.facebook.com/documentation/ads-commerce/marketing-api/bidding/overview/bid-strategy.md)
- [OFFICIAL] `LOWEST_COST_WITH_MIN_ROAS`:
  - Needs `optimization_goal=VALUE` and value-optimisation eligibility.
  - The floor is `bid_constraints.roas_average_floor`, scaled 10000x (15000 = 1.5x), valid range [100, 10000000].
  - "Setting the benchmark too high may lead to under-delivery."
  - Under CBO you "cannot currently switch to other bid strategies after you create your campaign." The bid-strategy page, however, shows switching back to lowest-cost by clearing `bid_constraints`. This is an internal conflict in Meta's docs.
  — [Advantage Campaign Budget guide](https://developers.facebook.com/documentation/ads-commerce/marketing-api/bidding/guides/advantage-campaign-budget.md); [Bid strategy overview](https://developers.facebook.com/documentation/ads-commerce/marketing-api/bidding/overview/bid-strategy.md)
- [HEURISTIC] Cost cap suits warmer audiences. Bid cap is used for retargeting. Min ROAS suits known margins or repeat buyers. Cost and ROAS goals are said to need 50-100+ conversions a week (a third-party summary of Meta guidance). — [Social Media Examiner](https://www.socialmediaexaminer.com/how-to-choose-the-right-facebook-ads-bidding-strategy/); [Lilach Bullock](https://www.lilachbullock.com/facebook-bid-strategy/)

### Inferences
- At ₹2k-5k/day with few purchases a week, the default should be lowest cost (highest volume, or highest value if value tracking is clean). Cost cap and min ROAS starve delivery when conversion signal is thin. Introduce caps only once an ad set reliably produces about 50 or more conversions a week.
- Dayparting is rarely worth it at these budgets: it fragments already-thin data. If used, it needs a lifetime budget (per practitioner and Help Center consensus; verify in Ads Manager) and standard-incompatible bid strategies must be avoided.

### Gaps
- I could not confirm from an official page fetched today that scheduling requires a lifetime budget.
- No official data on dayparting effectiveness.

## 7. Marketing API specifics for an agent

### Takeaway
The agent should write rarely and read cheaply. Hard limits:
- 4 budget changes per ad set per hour.
- 1 edit per object per 30s.
- 100 mutation QPS per app+account.
- Per-account hourly BUC quotas that grow with active ads (Dev tier is tiny: 300 ads_management calls/hour).
- Spend-cap changes 10 per day.

Learning state comes from `learning_stage_info`, fatigue from webhook, hourly data from the hourly breakdowns (13-month retention). Statuses: `status` vs `effective_status`.

### Cited Findings
- [OFFICIAL] BUC quotas per ad account per hour:
  - ads_management = 100000 (Full access) or 300 (Dev tier) + 40 x active ads.
  - ads_insights = 190000 or 600 + 400 x active ads − 0.001 x user errors.
  - Headers: X-Business-Use-Case(-Usage), X-FB-Ads-Insights-Throttle, X-Ad-Account-Usage.
  — [Rate limiting](https://developers.facebook.com/docs/marketing-api/overview/rate-limiting)
- [OFFICIAL] Edit and creation limits:
  - Ad set budget: 4 changes/hour, else blocked an hour (613/1487632).
  - Account spend cap: 10 changes/day.
  - Mutations: 100 QPS per app+account (613/5044001).
  - One edit per object per 30s (613/4841018); retry with backoff.
  - Ad creation capped by the account's daily spend limit (613/1487225).
  — [Rate limiting](https://developers.facebook.com/docs/marketing-api/overview/rate-limiting)
- [OFFICIAL] Error 17/2446079 is the ad-account score limit. Reads score 1 and writes 3. Dev tier max score 60 (300s block); Full access 9000 (60s block). Error 80000/80003/80004/80014 = BUC limits. Error 613 with no subcode = abuse throttling. — [Rate limiting](https://developers.facebook.com/docs/marketing-api/overview/rate-limiting)
- [OFFICIAL] `effective_status` values: ACTIVE, PAUSED, DELETED, CAMPAIGN_PAUSED, ARCHIVED, IN_PROCESS, WITH_ISSUES. It reflects the parent's status too. `issues_info` lists delivery-blocking issues. `recommendations` holds Meta's recommendations. — [Ad set reference](https://developers.facebook.com/docs/marketing-api/reference/ad-campaign/)
- [OFFICIAL] `learning_stage_info` covers active, non-DCO ad sets only: status LEARNING/SUCCESS/FAIL, `last_sig_edit_ts`, conversions since the last significant edit. — [learning stage info reference](https://developers.facebook.com/docs/marketing-api/reference/ad-campaign-learning-stage-info)
- [OFFICIAL] Insights changes from 2026-01-12 are covered in section 3: 7d_view and 28d_view gone, hourly breakdowns kept 13 months, frequency_value 6 months, `mmm` breakdown async-only. — [Meta developer blog](https://developers.facebook.com/blog/post/2025/10/16/ads-insights-api-metric-availability-updates/)
- [OFFICIAL] Creative fatigue webhook: subscribe the app per ad account. — [Creative fatigue webhook](https://developers.facebook.com/documentation/ads-commerce/marketing-api/ads-webhooks/creative-fatigue)
- [OFFICIAL] Version gates:
  - `advantage_state_info` from v23.0.
  - `is_adset_budget_sharing_enabled` mandatory for ad-set budgets from v24.0.
  - Legacy ASC/AAC endpoints removed in v25.0 (Q1 2026).
  — [Advantage+ blog](https://developers.facebook.com/blog/post/2025/06/03/advantage-plus-campaign-experience-for-sales-and-app/); [Budget sharing guide](https://developers.facebook.com/documentation/ads-commerce/marketing-api/bidding/guides/adset-budget-sharing)

### Inferences
- Throttle writes centrally:
  - At most one write per object per 30s.
  - At most 1-2 budget writes per ad set per day by policy (well under the 4/hour API limit).
  - Respect the usage headers, backing off above about 75% utilisation.
- On a Dev-tier app (300 ads_management + 40/active ad per hour), polling must be economical: account-level insights with `level=ad` and field lists, not per-object loops.
- Use the hourly breakdown in **advertiser time zone** for launch-hour-aligned baselines (section 3).
- Store budgets in paise, the minimum denomination.
- After edits that put an ad back through review, expect `effective_status` IN_PROCESS or PENDING_REVIEW-type states before delivery resumes.

### Gaps
- Ad review SLA: not verified from an official source this session.
- Insights data freshness: no official latency figure found.
- Exact `delivery_info` field semantics: not fetched.
- The ad-level (`adgroup`) reference was not fetched. Status-change semantics for ads (e.g. edits that trigger re-review) are inferred, not quoted.
