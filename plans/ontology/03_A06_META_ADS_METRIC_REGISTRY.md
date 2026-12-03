# 03 — A06 Meta Ads Agent: metric registry and brand-20 baseline

Status: DRAFT for owner review · 2026-12-02 · decision log D-263
Requirements: [02](02_A06_META_ADS_PHASE1_REQUIREMENTS.md). Rules: [01](01_ONTOLOGY_CORE_REQUIREMENTS.md).

This is the list of A06's atomic metrics: what each one means, where its data comes from, and what brand 20 actually did in October–November 2026.
Baseline figures were read from ClickHouse on 2026-12-02 (brand 20, `FINAL`, 2026-10-01 to 2026-11-30, 61 days).

---

## 1. Registry

C = A06 controls it (an action can move it directly) · O = A06 observes it (another agent owns it).
Freq: H = hourly (today so far, same hours), D = daily. Dir: ↑ = higher is better, ↓ = lower is better.

### Delivery and cost

| Id | Metric | Formula | Grain | Dir | C/O | Freq | Source | Catalogue |
|---|---|---|---|---|---|---|---|---|
| A06.M.spend | Ad spend | Σ spend (INR) | ad × day / hour | target band | C | H | `serve.meta_ads_daily/hourly.meta_spend` | `ad_spend`, `ssot_campaign_ad_spend` ✓ |
| A06.M.impressions | Impressions | Σ impressions | ad × day / hour | ↑ | C | H | `meta_impressions` | `impressions` ✓ |
| A06.M.reach | Reach | unique people reached in the window (not additive across days or ads) | entity × window | ↑ | C | D | Meta insights for the whole window; `meta_reach` per row is not summable | **add** |
| A06.M.frequency | Frequency | impressions ÷ reach, same entity and window | entity × window | ↓ above a level | C | D | as reach | **add** |
| A06.M.cpm | CPM | spend ÷ impressions × 1,000 | ad × day | ↓ | O (auction) | H | derived | `cpm` ✓ |

### Creative

| Id | Metric | Formula | Grain | Dir | C/O | Freq | Source | Catalogue |
|---|---|---|---|---|---|---|---|---|
| A06.M.hook_rate | Hook rate | 3-second video views ÷ impressions | ad × day | ↑ | C (via creative) | D | `meta_video_3s_views`; scored only where `creative_type` is video | `hook_rate` ✓ (approved) |
| A06.M.hold_rate | Hold rate | ThruPlays ÷ 3-second views | ad × day | ↑ | C (via creative) | D | `meta_thruplays`; scored only where `creative_type` is video | `hold_rate_15s` ✓ (approved) |
| A06.M.creative_age | Creative age | days since the creative's first day with spend | creative | ↓ above a level | O (A09) | D | first `report_date` with spend per `creative_id` | **add** |
| A06.M.fatigue | Creative fatigue risk | 0–1: last 3 days' CTR vs days 4–14, plus orders per ₹1k spend, for ads that ran most of the last 14 days (today's `bot_eda.fatigue` logic) | ad | ↓ | O (A09) | D | `meta_ads_daily` + `ssot_ad_pnl_daily` | **add** (move out of `bot_eda`) |

### Click and site

| Id | Metric | Formula | Grain | Dir | C/O | Freq | Source | Catalogue |
|---|---|---|---|---|---|---|---|---|
| A06.M.link_ctr | Link CTR | link clicks ÷ impressions | ad × day / hour | ↑ | C | H | `meta_link_clicks` | **add** (`ctr` uses all clicks, Q-A1) |
| A06.M.ctr_all | CTR (all clicks) | clicks ÷ impressions | ad × day | ↑ | O | H | `meta_clicks` | `ctr` ✓ |
| A06.M.link_cpc | Link CPC | spend ÷ link clicks | ad × day / hour | ↓ | C | H | derived | `cost_per_link_click` ✓ |
| A06.M.sessions | Landing sessions | our sessions attributed to Meta campaign / ad | ad × day | ↑ | O | H | `serve.session_funnel` | `landing_page_views` ✓ (our sessions, not Meta's LPV) |
| A06.M.session_per_click | Session per link click | sessions ÷ link clicks | ad × day | ↑ | O (A12 / A14) | D | derived | **add** |
| A06.M.session_cvr | Session conversion rate | purchasing sessions ÷ sessions, Meta sessions only | ad × day | ↑ | O (A12) | D | `serve.session_funnel` | `conversion_rate` ✓ (filter platform = Meta) |

### Outcome and profit (our attribution, SSOT)

| Id | Metric | Formula | Grain | Dir | C/O | Freq | Source | Catalogue |
|---|---|---|---|---|---|---|---|---|
| A06.M.orders | Meta orders | orders attributed to Meta campaigns | ad × day | ↑ | C | D | `serve.ssot_ad_pnl_daily` channel = meta | `ssot_campaign_orders` ✓ |
| A06.M.cpa | CPA | spend ÷ orders | entity × window | ↓ | C | D | derived | **add** (Q-A7 on exchange orders) |
| A06.M.net_sales | Meta net sales | net sales of Meta-attributed orders | ad × day | ↑ | O | D | SSOT | `ssot_campaign_net_sales` ✓ |
| A06.M.net_roas | Net ROAS | net sales ÷ spend | entity × window | ↑ | O | D | SSOT | `ssot_campaign_net_roas` ✓ |
| A06.M.contrib_per_order | Contribution before ads per order | contribution before ads ÷ orders (= break-even CPA) | entity × window | ↑ | O (A03 / A15) | D | `ssot_ad_pnl_daily.contribution_before_ads` | **add** at campaign grain |
| A06.M.net_profit | Campaign net profit (objective) | net sales − net COGS − ad spend (+ platform adjustments) | ad × day | ↑ | C | D, re-scored at 30 d | SSOT | `ssot_campaign_net_profit` ✓ |
| A06.M.profitable_spend_share | Profitable campaign spend share | spend in campaigns with net profit > 0 over the window ÷ all Meta spend | account × window | ↑ | C | D | derived | **add** (window rule in §3) |
| A06.M.oos_spend_share | Spend on out-of-stock products | spend on campaigns advertising a product with 0 available stock ÷ Meta spend | account × day | ↓ (target 0) | C | D | `serve.campaign_products` × `serve.inventory_stock_current` | **add** (blocked on Q-A4) |
| A06.M.spend_to_sales | Meta spend ÷ net sales | Meta spend ÷ company net sales (or Meta-attributed, Q-A3) | account × day | ↓ | O (A05) | D | `meta_ads_daily` + `ssot_pnl_daily` | **add** |

**Totals: 24 metrics: 13 in the catalogue and 11 to add.**

## 2. Catalogue gaps to close

| To add | Blocker | Note |
|---|---|---|
| reach, frequency | none | Needs window-level reach from Meta insights. Summing daily reach overstates it. |
| creative_age | none | First spend date per `creative_id` |
| fatigue | none | Lift the definition from `services/bots/eda.py::fatigue` so the bot and the meter agree |
| link_ctr | Q-A1 | Or redefine `ctr`; that would change existing consumers, so adding is safer |
| session_per_click | none | Shows click → site loss (tracking or landing page) |
| cpa | Q-A7 | Denominator: all `ssot_campaign_orders` or sale orders without exchange replacements |
| contrib_per_order | none | Column exists in `ssot_ad_pnl_daily`; needs a ratio metric at campaign grain |
| profitable_spend_share | none | Needs the window rule (§3) |
| oos_spend_share | Q-A4 | Product ↔ stock key unverified |
| spend_to_sales | Q-A3 | Which denominator |

The dependency graph and explorer (:8780) were last generated 2026-11-02. They do not yet show the `ssot_campaign_*` metrics now in the catalogue, so they need regenerating after these additions.

## 3. Brand-20 baseline, 2026-10-01 to 2026-11-30

### Account level, by month (SSOT, channel = meta)

| Month | Orders | Net sales / order | Contribution / order (break-even CPA) | CPA | Net ROAS | Meta net profit |
|---|---:|---:|---:|---:|---:|---:|
| 2026-10 | 738 | ₹1,777 | ₹1,051 | ₹1,582 | 1.12 | −₹3,92,074 |
| 2026-11 | 789 | ₹2,150 | ₹1,286 | ₹1,373 | 1.57 | −₹68,548 |

Average CPA was above break-even in both months, so the account lost money overall. The average gap fell from ₹531 to ₹87 per order. This is an average: the lowest daily CPA was ₹793, and 37 % of November spend was in profitable campaigns (below). These orders count everything in `ssot_ad_pnl_daily.orders` (see Q-A7).

Two months of totals: Meta spend ₹22.51 L, Meta-attributed net sales ₹24.91 L, 1,276 orders. Meta was about 65 % of all ad spend (SSOT ad spend ₹34.5 L; Google ₹9.66 L; the remaining ₹2.3 L is other channels, not checked).

### Daily distribution (61 days; p10 / median / p90)

| Metric | p10 | Median | p90 | Brief placeholder (Good / Bad / Ugly) | Placeholder verdict on real days |
|---|---:|---:|---:|---|---|
| Meta spend / day | ₹26,075 | ₹35,724 | ₹50,614 | — | — |
| Meta orders / day | 14 | 23 | 37 | — | — |
| Link CTR | 1.42 % | 1.62 % | 1.83 % | ≥ 2 % / 1–2 % / < 1 % | Bad on most days (range 0.66–2.21 %) |
| Link CPC | ₹23.4 | ₹31.0 | ₹41.3 | ≤ ₹12 / ₹12–20 / > ₹20 | Ugly on most days, never Good (range ₹16.3–48.4) |
| CPM | ₹360 | ₹535 | ₹648 | — | — |
| CPA | ₹1,121 | ₹1,489 | ₹2,120 | ≤ ₹400 / ₹400–550 / > ₹550 | Ugly on all 61 days (lowest ₹793) |
| Meta spend ÷ company net sales | 26.3 % | 36.6 % | 52.4 % | ≤ 25 % / 25–35 % / > 35 % | Ugly on 40 of 61 days, Good on 3 (one day had negative net sales from returns) |
| Hook rate (3 s views ÷ impressions) | 11.1 % | 14.1 % | 22.1 % | — | — |
| Hold rate (ThruPlays ÷ 3 s views) | 12.6 % | 23.2 % | 27.7 % | — | — |

Hook and hold above are over all ads, so image ads (no video views) pull them down. The meters score them on video creatives only; these two baselines are re-run on that basis when the records are built.

On CPA, the placeholders cannot tell a good day from a bad one on this account: all 61 days land in Ugly. CPC and spend-to-sales are nearly as one-sided. That is why A06-R6/R7 anchor CPA on contribution per order and keep the brief's figures as `proposed`.

### Profitable campaign spend share (window matters)

| Month | Campaign-day window | Campaign-month window | Brief (Good / Bad / Ugly) |
|---|---:|---:|---|
| 2026-10 | 21.7 % | 4.9 % | ≥ 80 % / 60–80 % / < 60 % |
| 2026-11 | 35.1 % | 36.7 % | |

Daily windows reward lucky days; monthly windows hide recent change. Proposal: trailing 7 complete days per campaign, with the 30-day value shown beside it (Q-A8).

### Size of the entity set

In 2026-11-24 to 11-30, 77 ads (77 creatives) spent money. Of 1,289 Meta campaigns in history, 770 have product links in `serve.campaign_products` (6,323 rows). Data in `serve.meta_ads_daily` runs from 2024-11-02.

## 4. Data notes that affect A06 meters

- Orders, sales and profit come from SSOT attribution, never Meta's purchase actions.
- Cube lags ClickHouse by 40–60 minutes. Live hour meters read Meta through the Agent_Core `meta_*` tools.
- `serve.meta_ads_hourly` has holes from 2026-11-15 to 11-17 (daily is complete). Hourly history anchors must skip or flag those days.
- The 2026-10-24 web-funnel audit found add-to-cart double firing and about 21 % crawler sessions. Session-based meters (sessions, session per click, session CVR) carry that caveat until it is fixed.
- Returns land up to 30 days after the order, so profit for recent days is provisional ([02 A06-R10](02_A06_META_ADS_PHASE1_REQUIREMENTS.md)).
- 2026-09-14 to 09-22 is an ad outage, excluded from history anchors.

## 5. Open questions (registry)

- Q-A7 CPA denominator: all attributed orders, or sale orders without exchange replacements (as the legacy `cost_per_order` did)?
- Q-A8 Window for profitable spend share: trailing 7 complete days (proposed), or calendar month?
- Q-A1, Q-A3, Q-A4: see [02 §10](02_A06_META_ADS_PHASE1_REQUIREMENTS.md).
