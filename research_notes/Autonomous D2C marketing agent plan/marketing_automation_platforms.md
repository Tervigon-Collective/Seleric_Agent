# Agentic / automated execution platforms for paid marketing and D2C growth (as of 2026-12-16)

Scope note: about 27 search and fetch calls. Primary sources were Meta's business newsroom, Google's 2026 highlights page, and the Madgicx, Bïrch/Revealbot, Klaviyo and Runneth/Motion pages. Independent evidence comes from AdExchanger's write-up of Haus's results, Search Engine Land and Digiday. Two pages returned 403 (Search Engine Land article 461181 and Triple Whale's Moby 2 blog), so those claims rest on search snippets only and are flagged. "VENDOR" marks claims from a vendor about its own product. "INDEP" marks trade press or third-party test data. Nothing here comes from my own testing.

## 1. Autonomy levels and how users configure limits

### Takeaway
By late 2026 the industry has settled on a three-tier pattern: **recommend → approve-then-execute (draft/staged) → auto-execute within user-set bounds**. The platform owners (Meta, Google, Klaviyo) gate their agents' actions behind explicit approval. Third-party rule engines (Bïrch/Revealbot, Madgicx Automations) auto-execute deterministic rules once a human enables them. Only a few vendors (Albert, Madgicx "autonomous" mode, AdStellar, Triple Whale Moby 2) market unattended LLM/ML execution. Published configurable limits are thin. The concrete ones are a max daily budget move (Madgicx's example uses 10%), a per-rule frequency cap (Revealbot), a check interval (15 min vs Meta's 30 min), and target CPA/ROAS plus a "definition of a win".

### Cited Findings
**Meta (first-party)**
- 2026-10-06, Advertising Week NY (VENDOR): the Meta AI business assistant will "soon" plan and create campaigns, generate creative images and text, update targeting and change budgets through conversation. These actions are still in testing. "Previews, approvals, and controls let you decide what to hand off and what to own." Scheduled tasks and alerts (performance monitoring, weekly summaries, budget-review reminders) are in testing. Memory of business context (seasonality, past quarters, goals) is launching. Import of strategy, voice and brand guidelines is in testing. — [Meta for Business, Advertising Week NY 2026](https://business.meta.com/news/advertising-week-new-york-2026/)
- 2026-10-06 (VENDOR): Meta's Ads MCP Server lets outside agents (named partners include Bïrch, Triple Whale, Perplexity, Snowflake, Databricks, AdManage.ai) upload creative, preview ads and track performance. Agent-staged work "lands as a draft in Ads Manager" where people and agents co-author and publish. "Every action is gated behind advertiser-set permissions and explicit approval before anything goes live." — [Meta for Business](https://business.meta.com/news/advertising-week-new-york-2026/)
- 2026-04-24: Meta opened its AI business assistant in beta to advertisers and agencies of all sizes, inside Ads Manager, Business Suite and Business Support Home. Only the headline and search snippet were seen. — [MediaPost](https://www.mediapost.com/publications/article/414547/meta-rolls-out-ai-business-assistant-to-all-advert.html?edition=142406)
- Background, 2025 (reported plan, WSJ via trade press): Meta aimed to let a business supply a URL and budget and have AI generate the creative, targeting and campaign "by end of 2026". — [Marketing Dive](https://www.marketingdive.com/news/meta-plans-to-enable-fully-ai-automated-ads-by-2026/749613/). **I found no Meta source confirming general availability of URL-to-campaign by Dec 2026.** The Oct 2026 announcement describes the agentic campaign creation as "soon"/testing.
- Opportunity Score (VENDOR plus practitioner): a 0–100 score of how closely an account follows Meta's best practices, not of performance. Each recommendation adds points when applied. Categories cover campaign type, audience, creative, data and signals, budget and bidding, and errors. — [Meta Marketing API docs](https://developers.facebook.com/documentation/ads-commerce/marketing-api/overview/performance-recommendations). "Automatic Adjustments" can be switched on from Account Overview to auto-apply recommendations. Turning off Meta's enhancements lowers the score, and the score is not used in the auction. — [Jon Loomer](https://www.jonloomer.com/opportunity-score-campaign-score/)

**Google**
- 2026 (VENDOR): **Ask Advisor** (beta, English) generates campaigns, optimizes accounts and feeds, analyzes data and troubleshoots policy issues across Ads, Analytics and Merchant Center. "Nothing goes live without your review and approval." **AI Brief** turns plain-language messaging, matching and audience guidelines into AI Max setup, with sample ad and query previews before launch. It rolls out to AI Max for Search first, then Performance Max and AI Max for Shopping. **AI Max experiments** A/B test AI Max at different budgets and ROI targets while brand and location guardrails stay on. PMax gained channel prioritization and budget allocation, first-party audience exclusions, budget forecasting with "preview how daily budget changes affect delivery", and creative A/B tests. **Promotion Mode** temporarily relaxes tROAS and optionally boosts budget, with a defined end date. — [Google Ads highlights of 2026](https://business.google.com/us/accelerate/announcements/google-ads-highlights-of-2026/)
- 2026 (INDEP): Digiday frames PMax as the fully automated cross-channel option and AI Max as "the same underlying AI" applied in more constrained environments. The April 2026 first-anniversary release extended AI Max to Shopping and travel. — [Digiday](https://digiday.com/media-buying/the-rundown-google-expands-ai-max-as-automation-shifts-upstream/)

**Third-party execution layers**
- Madgicx (VENDOR, undated 2026 pages): AI Marketer audits Meta accounts "24/7" and proposes budget shifts, relaunches of strong ads and new creative tests. Users choose "autonomous execution or a human-approved workflow." The sample configuration shows a target cost per result, a definition of a win (first order vs any purchase), a test limit for new ads, and a cap on daily budget movement ("up to 10%"). — [Madgicx AI Marketer](https://madgicx.com/products/ai-marketer). Its budget-optimizer page instead says "Recommendations wait for your approval", while enabled Automations rules act "without asking you to approve each action" (tactics: Stop Loss, Revive, Surf). Automation rules exist in the original app but are "not yet available in the newer workspace". — [Madgicx autonomous budget optimizer](https://madgicx.com/autonomous-budget-optimizer/). The two Madgicx pages conflict on whether AI Marketer ever executes without approval.
- Bïrch/Revealbot (VENDOR): rules are checked every 15 min vs 30 min for Meta native rules. Rules can read Google Analytics or third-party trackers (Hyros, Voluum, RedTrack) instead of Meta-reported ROAS. — [Bïrch $2M/month setup](https://bir.ch/blog/our-automation-setup-to-manage-a-2m-month-spend-facebook-ad-account/). Users set a max frequency cap on decrease-budget tasks so rules don't change budgets too often. — [Revealbot help: decrease-budget rules](https://help.revealbot.com/en/articles/7942848-decrease-budget-type-rules)
- Smartly.io Predictive Budget Allocation (VENDOR): reallocates budget between delivering ad sets "every midnight" to maximize conversions. Users set "custom goals and guardrails". Newer versions make "larger daily budget changes" (no % published) and can set some ad sets to minimum budget. — [Smartly PBA](https://www.smartly.io/product-features/predictive-budget-allocation); [Smartly blog](https://www.smartly.io/blog/optimizing-conversions-with-predictive-budget-allocation)
- Albert.ai (VENDOR plus competitor comparisons): positioned as autonomous. Buyers set goals and spend and channel guardrails, and Albert executes rather than recommends. It asks for input on actions outside guardrails, such as raising budgets. Critics say granular auditing and override are hard. — [Albert FAQ](https://albert.ai/faq/); [Omniconvert comparison](https://www.omniconvert.com/nexus/compare/albert-ai-vs-smartly/)
- AdStellar (VENDOR): bulk-launches every combination of creative × audience × headline (example: 4×3×3 = 36 variations) to Meta. Its agent "pauses waste, scales winners, and adjusts budgets", and it can be reached from MCP clients (Claude, Gemini, Perplexity and others). — [AdStellar features](https://www.adstellar.ai/features); [AdStellar blog](https://www.adstellar.ai/blog/ai-paid-ads-agent)
- Triple Whale (VENDOR): Moby Agents offered a library of about 70 pre-built, customizable agents delivering "step-by-step recommendations". — [Triple Whale Moby Agents](https://triplewhale.com/moby-agents). The original Agents are being sunset in favor of Moby 2 Automations. — [Triple Whale KB](https://kb.triplewhale.com/en/articles/14717594-triple-whale-agents-are-being-sunset). The Moby 2 press release (snippet only) claims "autonomously managing Meta ads, optimizing for ROAS, and adjusting bids in real time". — [Moby 2 press release via WBOC](https://www.wboc.com/online_features/press_releases/triple-whale-unveils-the-ai-operating-system-for-ecommerce-with-the-launch-of-moby-2/article_8a2add9b-c561-5bf2-87f9-4156ea7d7791.html)
- Klaviyo (VENDOR, owned channels): the K:AI Marketing Agent was announced 2025-09-25. It turns a URL into a plan of campaigns, flows and forms and proposes four new campaign ideas a week. "Simply review and approve", and the user sets the guardrails and approval process. — [Klaviyo newsroom](https://www.klaviyo.com/newsroom/marketing-agent). Composer builds campaigns from a brief, was in private beta on 2026-03-24 (snippet), and "nothing goes live without human approval". — [Klaviyo newsroom: Composer](https://www.klaviyo.com/newsroom/composer)

### Inferences
- The modal pattern for an in-house agent is **draft-then-approve for structural actions** (new campaigns, targeting, creative) and **auto-execute only for pre-declared deterministic rules** (pause, budget ±N%). Meta's MCP "draft in Ads Manager" model maps directly onto this.
- Limits worth exposing as typed config (not prompt text): target CPA/ROAS; definition of a conversion "win"; max % budget move per action and per day (Madgicx example 10%); check interval; per-rule cooldown or frequency cap; max concurrent test ads; absolute spend ceiling; end date for temporary relaxations (from Google's Promotion Mode).
- No platform publishes a complete autonomy-setting schema. The ladder is clear but the granular knobs are mostly undocumented.

### Gaps
- Meta's URL-to-full-campaign end-to-end automation: no confirmation of GA by Dec 2026 was found.
- No published numeric cap for Smartly PBA, Albert or Triple Whale Moby 2 budget moves.
- Salesforce Agentforce for Marketing and HubSpot Breeze/Agent Hub: no primary source on approval flows for paid ads was retrieved. One unverified third-party claim says HubSpot Agent Hub replaced the "Breeze Agents" grouping in public beta in July 2026. Pencil, AdCreative.ai and Pecan: nothing retrieved.
- Meta's own help-center text on "Automatic Adjustments" auto-apply scope was not retrieved.

## 2. Rule templates: stop-loss, scale, fatigue, dayparting, learning-phase protection, duplication vs budget

### Takeaway
The most concrete public rulebook is Bïrch's (ex-Revealbot) "10 rules for a $2M+/month account". It has asymmetric kill/scale rules on 3-day and 7-day ROAS windows, intraday "surfing" before 7pm, auto-restart to undo false kills caused by reporting lag, a CPM/CPC-spike circuit breaker, and ±5% cost-cap nudges. Learning-phase protection is folklore-driven: the "≤20% budget change" heuristic is widespread, but Meta publishes no percentage.

### Cited Findings
**Bïrch/Revealbot "Venture Beyond" rule set** (published 2022-12-16, updated since; VENDOR) — [Bïrch](https://bir.ch/blog/our-automation-setup-to-manage-a-2m-month-spend-facebook-ad-account/)
1. *Hard Pause (creative test, ad):* pause unprofitable new creatives, using 3-day and 7-day lookbacks. Runs daily at midnight, so very bad ads die early and slow starters get the full 7 days.
2. *Surfing (ad set):* if today's ROAS ≥ target +20%, raise daily budget by 40%. Only triggers before 7pm (rides evening traffic). Claimed to scale an ad set from $5K to $20K/day. (Another example in the article uses +30%.)
3. *Incremental Scale (ad set):* if 7-day ROAS ≥ target +10%, raise budget 30% at midnight.
4. *Pump the Brakes (ad set):* if 3-day and 7-day ROAS are both below target, cut budget 30% at midnight.
5. *Stop Loss (ad):* pause if today's ROAS is "terrible" (threshold only shown in an image).
6. *Same-Day Restart:* restart ads killed by Stop Loss that look bad only because of conversion reporting delay.
7. *Safety Net:* restart profitable ads paused in the last 7 days, because conversions can arrive from day 8.
8. *Curb CPM Spikes (campaign):* if CPM and CPC suddenly double, kill the campaign and send a Slack alert.
9. *Bid Increase:* if 7-day ROAS on GA or RedTrack is ≥ target +20%, raise the cost cap 5% the next midnight.
10. *Bid Decrease:* if 3-day and 7-day ROAS are below target, lower the cost cap 5%.
- A native-style example: pause an ad if, over the last 7 days excluding today, spend > $300 and ROAS < 1.5. — [Bïrch](https://bir.ch/blog/our-automation-setup-to-manage-a-2m-month-spend-facebook-ad-account/)
- More Bïrch templates (VENDOR): pause ads that spent > $50 and miss benchmarks (low ROAS, high cost, or a 50% CPM increase). — [Bïrch best practices](https://bir.ch/facebook-ads-course-automation/using-revealbot-strategies). If cost per purchase today is > $20 and 7-day spend is > 2× budget, cut budget 20%. Templates are filterable by Pause, Start and Budget Change, unlike Meta native rules, which are built from scratch. — [Bïrch vs Facebook rules](https://bir.ch/blog/revealbot-vs-facebook)
- Revealbot help (VENDOR): increase budget 20% once a day, before noon, if the ad set is profitable (CPA < X). — [Revealbot help](https://help.revealbot.com/en/articles/2960370-increase-budget-if-cpa-x)
- Madgicx's named tactics (VENDOR): Stop Loss (pause), Revive (restart), Surf (scale). — [Madgicx](https://madgicx.com/autonomous-budget-optimizer/)

**Learning-phase protection**
- Meta's significant-edit docs give no percentage for budget changes. The "20% rule" is called "folklore", and Meta's commonly reported exit criterion is about 50 optimization events within 7 days of the last significant edit (practitioner sources, not Meta text). — [adlibrary.com](https://adlibrary.com/posts/how-much-to-increase-facebook-ad-budget); [admakeai](https://admakeai.com/blog/facebook-ads-learning-phase-explained.md)
- Other guidance: Adobe Advertising Cloud advises keeping budget changes under 25% so optimization learns gradually. — [Adobe Experience League](https://experienceleaguecommunities.adobe.com/t5/adobe-advertising-cloud/what-will-happen-if-i-make-large-budget-changes-to-a-portfolio/m-p/271894). Some practitioners cite 30%. With Advantage+ campaign budget, one campaign-level change can push several ad sets back into learning (practitioner, unverified).

**Creative fatigue detection**
- Runneth/Motion (VENDOR, 2026 page; motionapp.com/blog now redirects to runneth.com, and the page links Motion features, so likely the same company or a rebrand — not confirmed): fatigue signals are CTR down, frequency up, CPM/CPC trend, thumbstop ratio, weakening hooks, mid-video drop-off and negative comments. A diagnostic checks whether engagement falls while frequency and targeting stay stable, and whether a creative refresh restores performance. Suggested cadence: Meta about 2–4 weeks, TikTok weekly or faster. **No numeric thresholds are published.** Product features: Leaderboard, Winning Combinations, custom tagging, Comparative Reports. — [Runneth/Motion ad fatigue](https://runneth.com/blog/ad-fatigue)
- Segwise (VENDOR): compare each creative's last 7 days to its own 30-day baseline, tracking an attention metric, CPM and frequency together. — [Segwise](https://segwise.ai/blog/how-to-measure-creative-fatigue.md). Hook rate = 3-second plays / impressions; hold rate = ThruPlays / 3-second plays. One low day is noise, and a steady 7–10 day decline is signal (practitioner checklists in the same search set).

**Dayparting / time-of-day**
- The only concrete time-gated rules found are Bïrch's: scale before 7pm, increase before noon, and big-window kills and scales evaluated at midnight. — [Bïrch](https://bir.ch/blog/our-automation-setup-to-manage-a-2m-month-spend-facebook-ad-account/); [Revealbot help](https://help.revealbot.com/en/articles/2960370-increase-budget-if-cpa-x)

### Inferences
Candidate rule templates for an in-house agent, synthesized from the above (thresholds are starting points to calibrate, not sourced constants):
- **Stop-loss:** pause an ad when spend ≥ k× target CPA (or a fixed amount such as $50 or $300) and window ROAS < floor. Use two windows (3d and 7d) so slow starters survive.
- **Lag-aware restart:** any intraday kill is re-evaluated later the same day and over a 7-day safety-net window, which counters attribution lag.
- **Scale:** +20–30% at most once per day, only when the 7d metric beats target by a margin (10–20%), with a cooldown. Intraday surfing is optional and time-gated.
- **De-scale:** symmetric −20–30% when both short and long windows miss.
- **Circuit breaker:** CPM or CPC ×2 vs baseline means pause plus alert, with a human required to resume.
- **Fatigue:** 7d vs own-30d baseline on CTR, hook rate and CPM, with frequency as a gate. Flag only after a sustained (multi-day) decline.
- **Learning protection:** keep each budget step ≤ 20–25% and wait about 7 days between significant edits on an ad set. Treat CBO/Advantage+ budget edits as affecting all child ad sets.
- **Duplication vs budget:** no primary source compared scaling by duplication with in-place budget increases (see Gaps).

### Gaps
- No primary-source documentation of a "never edit during learning" toggle in any tool, and no data comparing duplication with budget-increase scaling.
- Numeric stop-loss thresholds in the Bïrch article exist only in images.
- No vendor publishes numeric fatigue thresholds (CTR −X%, frequency > Y).

## 3. How these platforms learn from history

### Takeaway
"Learning" is mostly (a) creative-element tagging plus leaderboards to surface winning hooks, visuals and copy (Motion/Runneth, AdStellar, Meta Ads Creative Studio insights), (b) persistent business memory of goals and seasonality (Meta assistant), and (c) benchmarks and the brand's own history (Klaviyo). Few vendors describe a closed loop where outcomes update rules.

### Cited Findings
- Meta, 2026-10-06 (VENDOR): Ads Creative Studio creative insights ("what's working and why") are rolling out more widely. They are piped into the business assistant, and Meta claims adopters of its recommendations "typically see 5% more conversions at the same cost per conversion." The assistant gains memory of past quarters, seasonality and goals. — [Meta for Business](https://business.meta.com/news/advertising-week-new-york-2026/)
- Runneth/Motion (VENDOR): custom tagging of creative modules, Winning Combinations (best and declining element combinations), and Leaderboard reports to spot early fatigue by angle. — [Runneth/Motion](https://runneth.com/blog/ad-fatigue)
- AdStellar (VENDOR): leaderboards rank launches by ROAS, CPA and CTR and score hooks, visuals and copy individually to learn which component drives results. — [AdStellar features](https://www.adstellar.ai/features)
- Klaviyo Marketing Agent (VENDOR): learns brand voice and catalog from the URL, and uses industry benchmarks plus the brand's own performance data and holiday and competitor trends. — [Klaviyo newsroom](https://www.klaviyo.com/newsroom/marketing-agent)
- Andromeda era (practitioner, unverified): Meta's retrieval system rewards creative diversity over volume. A "Creative Diversity" column is reportedly visible to some advertisers. Refresh guidance ranges from weekly (large budgets) to monthly (small budgets). — [Social Media Examiner](https://www.socialmediaexaminer.com/facebook-ad-algorithm-changes-for-2026-what-marketers-need-to-know/); [Darkroom](https://www.darkroomagency.com/observatory/meta-andromeda)
- Google, 2026 (VENDOR): brand guidelines can be uploaded to ground Asset Studio generation, and creative A/B testing for PMax validates asset changes before rollout. — [Google Ads highlights 2026](https://business.google.com/us/accelerate/announcements/google-ads-highlights-of-2026/)

### Inferences
- An in-house agent should keep its own **creative attribute table** (hook type, format, angle, offer, talent, length) joined to outcome metrics. Winners should be analyzed at the element level, not the ad level, and the table should feed briefs for new creative. All three creative vendors above converge on this.
- "Memory" should hold structured business context (seasonality calendar, margin by SKU, past test results), not free text. This matches the house rule "Prompt = behaviour, not config".

### Gaps
- No vendor documents how past rule outcomes feed back into rule thresholds (closed-loop rule tuning).
- Pencil and AdCreative.ai creative scoring methods were not retrieved.

## 4. Measurement used for decisions

### Takeaway
Most execution engines act on **platform-attributed metrics** (Meta or Google ROAS/CPA). Rule engines like Bïrch can substitute GA or a third-party tracker. The measurement vendors (Northbeam, Triple Whale, Admetrics, Google Meridian) now bundle MTA plus MMM plus incrementality tests and push budget recommendations. Independent lift data shows platform attribution and automated-campaign defaults can diverge from incremental value.

### Cited Findings
- Bïrch rules can read GA or third-party trackers (Hyros, Voluum, RedTrack) instead of Meta ROAS, which is "delayed and aggregated after iOS 14". Bid rules in their setup use GA or RedTrack ROAS. — [Bïrch](https://bir.ch/blog/our-automation-setup-to-manage-a-2m-month-spend-facebook-ad-account/)
- Google, 2026 (VENDOR): Meridian MMM gains full-funnel modeling, faster scenario planning and "Agentic Skills". Meridian GeoX calibrates the MMM with geo-experiments as Bayesian priors. Qualified Future Conversions models conversions beyond the attribution window (global from 2027). Data Manager, the tag gateway and Enhanced Conversions recover first-party signal. — [Google Ads highlights 2026](https://business.google.com/us/accelerate/announcements/google-ads-highlights-of-2026/)
- Meta (practitioner): value rules let advertisers redefine "value" (for example by margin) so the algorithm prioritizes profitable outcomes. Profit data can be shared via the Conversions API. — [Yahoo Finance/Social Media Today syndication](https://finance.yahoo.com/news/meta-provides-additional-parameters-guide-132200035.html)
- Northbeam added incrementality testing ("third leg of the attribution stool"). — [AdExchanger](https://www.adexchanger.com/measurement/northbeam-adds-the-third-leg-of-the-attribution-stool-with-incrementality-testing/). Its MMM+ retrains weekly and gives near-real-time rebalancing suggestions (competitor-authored summary). — [SegmentStream](https://segmentstream.com/blog/articles/northbeam-alternatives)
- Admetrics (VENDOR, self-ranking): MMM plus attribution plus experiments, and "Ad Pilot" budget automation from $399/mo. Its comparison says Polar Analytics has no MMM and executes budget changes via a Slack operator. — [Admetrics](https://www.admetrics.io/compare/8-best-northbeam-alternatives)
- Triple Whale (VENDOR): offers MTA, MMM and incrementality, with budget automation through Moby Actions on the Automate plan and above. — [Triple Whale vs Northbeam](https://www.triplewhale.com/blog/triple-whale-vs-northbeam.md)
- INDEP-ish: Haus (a measurement vendor) said Meta's click-based attribution *under*-reports its impact by about 15% on average across its test base. — [AdExchanger, 2025-10-29](https://www.adexchanger.com/measurement/for-meta-marketers-automation-isnt-always-the-advantage-but-its-complicated/)

### Inferences
- An in-house agent's kill and scale rules should be able to read a **house metric** (first-party order data, new-customer CPA, contribution margin) rather than only platform ROAS. Large budget reallocations should be gated on incrementality or MMM evidence, while fast intraday rules use platform signal with lag-aware restarts.
- New-customer vs returning-customer split is a must-have input (see section 5).

### Gaps
- No independent accuracy evaluation of any vendor's budget recommendations was found.
- Pecan and Polar's own documentation were not retrieved.

## 5. Reported failure modes and criticisms

### Takeaway
The best-evidenced criticisms are (1) automated campaigns harvest existing demand or customers and over-report (Advantage+ lift tests, Wicked Reports, PMax brand cannibalization), (2) loss of control and visibility (removal of Meta's existing-customer cap, auto-applied recommendations rewriting structure, best-practice scores that reward handing over control), and (3) blowouts that surface only after reporting lag. Most numbers come from measurement or agency vendors with commercial incentives.

### Cited Findings
- Haus, 640 geo-lift tests over 18 months, average Meta spend about $1M/month (INDEP measurement vendor, conference remarks, 2025-10-29): Advantage+ beat manual campaigns in only 42% of tests (manual won 58%). It delivered 12% lower incremental ROAS at 18% lower daily spend and 17% less lift in the post-test window. Kory suggests the algorithm may target people "who would have purchased anyway", and the data predates the Andromeda updates. — [AdExchanger](https://www.adexchanger.com/measurement/for-meta-marketers-automation-isnt-always-the-advantage-but-its-complicated/)
- Wicked Reports (attribution vendor, 55,661 Meta campaigns): new-customer acquisition cost "skyrocketed" for Advantage+, which it says harvests existing demand. Manual campaigns acquired customers more cheaply as of May 2025. — [Wicked Reports](https://www.wickedreports.com/blog/meta-is-pushing-advantage-campaigns-relentlessly)
- Meta removed the existing-customer budget cap for new Advantage+ campaigns. Replicating it requires separate new and existing-customer ad sets. — [Meta Marketing API docs](https://developers.facebook.com/docs/marketing-api/advantage-campaigns). Critics call this a step backward for incrementality. — [DollarCommerce Substack](https://dollarcommerce.substack.com/p/why-did-facebook-remove-the-existing). Partial counter, 2026-10-06: Meta's Customer Lifecycle Strategy now recommends excluding existing customers from acquisition campaigns for all advertisers, and a single Audience Label exclusion is in testing. — [Meta for Business](https://business.meta.com/news/advertising-week-new-york-2026/)
- Legacy ASC/AAC APIs are deprecated, with Advantage+ the default for Sales, Leads and App objectives. Practitioner sources say legacy campaigns lose editability at API v26 (about May 2026). — [denote.net](https://denote.net/blog/meta-andromeda-update-2026); [Darkroom](https://www.darkroomagency.com/observatory/meta-andromeda)
- Google PMax (INDEP trade press, snippets only because the page returned 403): PMax can keep serving on brand queries even with brand exclusions, inflating results. Auto-applied recommendations can rewrite campaign structure, so audit change history. Automation can over- or underspend when markets shift, and teams notice only after reporting lag. — [Search Engine Land](https://searchengineland.com/google-ads-automation-helps-hurts-campaigns-461181). Check the brand vs non-brand split first. — [Search Engine Land PMax decision framework](https://searchengineland.com/performance-max-decision-framework-494851). A PPC lead reports automated campaigns "break 10x more often since August" (headline only). — [PPC Land](https://ppc.land/googles-automated-campaigns-break-10x-more-often-since-august-ppc-lead-says/)
- Opportunity Score measures adherence to Meta's best practices and rises when you accept Meta's automation, so it is not a performance grade (practitioner). — [Jon Loomer](https://www.jonloomer.com/opportunity-score-campaign-score/)
- Albert (comparison sites): decisions are hard to audit or override at a granular level. — [Omniconvert](https://www.omniconvert.com/nexus/compare/albert-ai-vs-smartly/)
- Rule-engine failure mode the vendor itself admits: stop-loss rules kill ads that look unprofitable because of conversion lag, which is why Same-Day Restart and Safety Net exist. — [Bïrch](https://bir.ch/blog/our-automation-setup-to-manage-a-2m-month-spend-facebook-ad-account/)

### Inferences
- Guardrails an in-house agent should copy, each answering a documented failure: (a) a new vs existing-customer split and new-customer CPA as a first-class metric (Advantage+ harvesting); (b) brand vs non-brand reporting on Google (PMax cannibalization); (c) no auto-apply of platform recommendations, logging every change with a diff (auto-applied recommendations); (d) a circuit breaker on CPM, CPC or spend anomalies plus an absolute daily spend ceiling (blowouts); (e) lag-aware kill and restart (false stop-losses); (f) periodic holdout or geo tests before trusting platform ROAS for scaling (attribution bias).
- Treat Opportunity Score and similar platform health scores as advisory only. They reward ceding control.

### Gaps
- No independent spend-blowout incident reports with figures were retrieved.
- No independent evaluation of any third-party AI agent (Madgicx, AdStellar, Moby 2, Albert) versus human buyers was found. All performance claims are vendor-sourced.
