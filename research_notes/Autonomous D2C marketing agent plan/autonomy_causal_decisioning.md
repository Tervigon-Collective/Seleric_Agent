# Autonomy, guardrails & causal decisioning for an autonomous D2C marketing agent

Scope: reliability engineering for an agent that makes marketing budget and creative decisions under uncertainty, for a small D2C brand with about 200 days of daily data and hourly ad data. Current as of 2026-12-16.

Source note: two sources were read in full: Feng et al. ("Levels of Autonomy") and Orduz & De Rosa ("Earning and Learning in MMM"). Every other finding comes from search-result snippets of the cited page. Those are paraphrased, not quoted verbatim. Several 2026 arXiv items were checked only against their abstracts and are marked "per abstract".

## 1. Autonomy levels and how to graduate an agent from recommend to auto-act

### Takeaway
The most usable framework is Feng, McDonald & Zhang's five levels, which are defined by the user's role: operator, collaborator, consultant, approver, observer. It treats autonomy as a design choice that is separate from capability, and adds "autonomy certificates" that must be renewed whenever tools, model or environment change. No source gives a formal promotion procedure. Graduation has to be built from this framework's assisted evaluation plus per-action risk tiers.

### Cited Findings
- Feng, McDonald & Zhang (University of Washington; Knight First Amendment Institute, 28 Jul 2025) define autonomy as "the extent to which it is designed to act without user involvement". They treat agency and autonomy as separate levers. — [arXiv 2506.12469](https://arxiv.org/abs/2506.12469); [Knight Institute](https://knightcolumbia.org/content/levels-of-autonomy-for-ai-agents-1)
- The five levels, from the full text:
  - **L1, operator.** The user drives; the agent helps on demand and does not act without approval.
  - **L2, collaborator.** Both parties can plan, delegate and execute, and the user can take control at any point.
  - **L3, consultant.** The agent takes initiative in planning and execution over extended horizons. The user gives feedback but cannot directly take over.
  - **L4, approver.** The user is involved only when the agent hits a blocker it cannot resolve, and can set the conditions under which approval is required.
  - **L5, observer.** No means for user involvement beyond monitoring logs and an emergency off-switch.

  — [arXiv 2506.12469v2 (html)](https://arxiv.org/html/2506.12469v2)
- The authors say autonomy "does not need to be tightly coupled with agent capability". A capable agent can be set to consult often, and a weaker one can act autonomously on simple, well-scoped tasks. — [arXiv 2506.12469v2](https://arxiv.org/html/2506.12469v2)
- **Autonomy certificates.** These are third-party documents that prescribe the maximum autonomy level at which an agent may operate. Issuing one requires a deployed test agent and an "autonomy case", by analogy with a safety case. A certificate must be renewed when the agent's tools, model or environment change. — [arXiv 2506.12469v2](https://arxiv.org/html/2506.12469v2)
- **Assisted evaluation.** Run the agent with no user help. If it meets the success threshold on all main tasks, it is L5. If not, add involvement step by step (L4-style approvals, then L3-style consultation) until the threshold is met, and classify the level from the logs. The paper does not define a formal process for promoting an agent between levels. — [arXiv 2506.12469v2](https://arxiv.org/html/2506.12469v2)
- **MIT Media Lab scale.** A separate five-level scale (A1–A5) ties higher autonomy to less real-time human supervision. Its top level covers agents that negotiate with and coordinate other agents without operational supervision. — [MIT Media Lab](https://www.media.mit.edu/articles/from-autonomous-cars-to-autonomous-agents-the-five-levels-of-ai-agent-autonomy/)
- **Anthropic.** Agents plan and operate independently but may return to the human for information or judgement. Anthropic recommends simple, composable patterns. — [Anthropic, Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)
- **OpenAI.** OpenAI's guide says agents need guardrails, meaning clear boundaries that ensure safe use and human oversight. Secondary summaries say it recommends planning human escalation when failure thresholds are exceeded or when an action is high-risk or irreversible. That detail is unverified against the PDF. — [OpenAI, A practical guide to building agents (PDF)](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf)
- **NIST AI 600-1** (Generative AI Profile, July 2024) is voluntary. Its "Human-AI Configuration" risk covers over-reliance and automation bias, and one action asks organisations to record who provides human oversight for each system. It is not agent-specific. Sources disagree on whether it names 12 or 13 risks. — [NIST AI 600-1 PDF](https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.600-1.pdf); [NIST publication page](https://www.nist.gov/publications/artificial-intelligence-risk-management-framework-generative-artificial-intelligence)
- **CSA agentic profile.** A non-NIST Cloud Security Alliance draft (March 2026) proposes an "Agentic Profile" for the AI RMF. It explicitly leaves open the question of the autonomy level at which human-in-the-loop oversight should become mandatory. — [CSA Agentic NIST AI RMF profile draft](https://labs.cloudsecurityalliance.org/agentic/agentic-nist-ai-rmf-profile-v1/)

### Inferences
- **Mapping to the product.** "Recommend" corresponds to Feng's L3 (consultant) and "auto-act with approval gates" to L4 (approver). L5 is inappropriate for money-moving actions, because Feng's L5 by definition has no user involvement beyond a kill switch.
- **Level per action class, not per agent.** Because autonomy is decoupled from capability, set a level for each action class:
  - Pausing a clearly broken ad is low risk and reversible, so it can be L4 early.
  - Raising a budget is reversible, but spend already made cannot be recovered, so it is L3 with a spend cap.
  - Launching a new campaign or creative is brand-visible and effectively irreversible once seen, so it stays L3 for longer.
- **Graduation gate built from Feng's ideas.** Promote an action class one level only after the agent has a logged track record at the current level, meaning it hit the success threshold with the lower involvement. Demote automatically, as the certificate-renewal logic implies, when the model, tools, account structure or data feed change.
- **Risk-tier dimensions.** Each tier should be defined by reversibility, blast radius (what share of daily spend it touches) and an absolute currency cap. None of the cited sources gives numeric thresholds, so the brand has to set them.

### Gaps
- No source gives a published, quantitative graduation protocol, such as "N correct shadow decisions before auto-act" or a target agreement rate.
- I could not verify the OpenAI guide's escalation and irreversible-action text in the primary PDF; it comes from secondary summaries only.
- I found no SAE J3016-style level scheme for business agents from a standards body.

## 2. Guardrails: policy-as-code, pre-action checks, simulation, circuit breakers, kill switches

### Takeaway
The most mature published pattern is a runtime rule language that sits outside the LLM and intercepts each action, of the form event → predicate → enforcement action (AgentSpec). A separate guard model can also screen actions. Ad-platform mechanics constrain the guardrails: on Meta, significant edits reset the learning phase, so rate limits on edits are a correctness guardrail as well as a safety one.

### Cited Findings
- **AgentSpec** (Wang, Poskitt & Sun; ICSE 2026) is a domain-specific language for runtime enforcement on LLM agents. Each rule has a triggering event, predicate conditions and an enforcement action. It prevented unsafe executions in over 90% of code-agent cases (per abstract). — [arXiv 2503.18666](https://arxiv.org/abs/2503.18666)
- **PCAS** compiles an agent implementation plus a policy specification into an instrumented system that blocks violations before execution (per abstract). — [arXiv 2602.16708](https://arxiv.org/abs/2602.16708)
- **"Policies on Paths"** argues that the execution path, not the single action, is the right object for runtime governance (per abstract). — [arXiv 2603.16586](https://arxiv.org/abs/2603.16586)
- **Pro2Guard** is a follow-up from the AgentSpec group. It uses Markov-chain models to predict violations before they happen. It is described in a 2026 embodied-agent paper. — [arXiv 2604.07833](https://arxiv.org/abs/2604.07833)
- **Anthropic** reports that guardrails work better when one model handles the task and a separate model screens it than when one LLM call does both. — [Anthropic, Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)
- **OpenAI.** Secondary sources say the OpenAI Agents SDK runs guardrails concurrently with the primary agent ("optimistic execution"). This is unverified against primary docs. — [OpenAI guide (PDF)](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf)
- **Kill switch.** Feng et al.'s L5 keeps "an emergency off-switch" as the only control, which makes a kill switch the floor at every level. — [arXiv 2506.12469v2](https://arxiv.org/html/2506.12469v2)
- **Meta learning phase.** Commonly cited as about 50 optimisation events per ad set in 7 days. Budget or bid changes of sufficient size, optimisation-event changes, targeting edits and creative swaps can re-enter learning. With campaign budget optimisation (CBO), one campaign-level budget edit can push all its ad sets back into learning. — [Jon Loomer](https://www.jonloomer.com/learning-phase/); [WordStream](https://www.wordstream.com/blog/facebook-learning-phase)
- **Conflict on the event count.** Madgicx claims Meta cut the threshold to 10 events for Purchase and app-install campaigns. Loomer observed a 10-events-in-3-days variant as a test but says the official docs still state 50 in 7 days. I found no primary Meta page to settle it. — [Loomer](https://www.jonloomer.com/learning-phase/) vs [Madgicx](https://madgicx.com/glossary/learning-phase)
- **Budget too small for the target CPA.** A target CPA of $50 with a $20 daily budget cannot reach 50 events a week. A budget floor check before acting is therefore a real constraint. — [Jon Loomer](https://www.jonloomer.com/learning-phase/)

### Inferences
- **Deterministic code, not the prompt.** Implement guardrails as deterministic code in the tool layer, in AgentSpec style: `on update_budget: if |Δ| > X% or Δ > cap or edits_24h ≥ N or learning_phase_active → require_approval/block`. The LLM proposes; the policy engine disposes.
- **Pre-action checks for a budget change:**
  - spend cap: absolute and as a share of account daily spend;
  - edit-rate limit per ad set and campaign, to avoid learning resets;
  - budget-vs-CPA feasibility, i.e. enough budget to reach the learning threshold;
  - reversibility class;
  - "data fresh?" check, so the agent never acts on a stale feed;
  - no conflicting pending human edit.
- **What-if before acting.** Score the proposed change against the MMM or response-curve posterior (Section 4) and block it if the expected-loss interval at the lower bound exceeds a tolerance.
- **Circuit breakers.** Halt all auto-actions when:
  - the anomaly detector (Section 5) fires on account-level spend or CPA;
  - tracking breaks (conversions drop to about zero while spend continues);
  - the agent's own recent decisions show negative realised outcomes beyond a threshold.

  Re-enable only with human acknowledgement.

### Gaps
- I found no source with quantitative circuit-breaker or rate-limit settings for ad-buying agents.
- The magnitude of budget change that re-enters Meta's learning phase is not given by any source found. The often-quoted "20%" rule is folklore I could not source.
- There is no primary Meta documentation on the current learning-phase threshold.

## 3. Decision evaluation: counterfactual / off-policy evaluation, backtesting, shadow mode, decision ledgers

### Takeaway
Off-policy evaluation (OPE) is well tooled through the Open Bandit Pipeline (IPW, DR, DM and variants). It only works if logged decisions record their propensities, so the agent must log the probability of the action it took. For a small brand, the practical path is: a decision ledger, then shadow mode, then OPE or backtest on logged data, then a small live holdout. Shadow-mode and ledger practices are not well covered in the literature found.

### Cited Findings
- **Open Bandit Pipeline** (Saito, Aihara, Matsutani & Narita; NeurIPS 2021 Datasets track) standardises bandit algorithms and OPE, using a real logged dataset from ZOZO. Its core estimators are Direct Method, Inverse Probability Weighting (IPW) and Doubly Robust (DR). The library adds SNIPW, MRDR, DR with optimistic shrinkage and SG-IPW. — [arXiv 2008.07146](https://arxiv.org/abs/2008.07146); [PyPI obp](https://pypi.org/project/obp/)
- **Doubly robust OPE for large action spaces** is an active research line, relevant when there are many creative × audience combinations. — [arXiv 2308.03443](https://arxiv.org/abs/2308.03443)
- **Simulation environment from logged data.** A multichannel combinatorial-bandit paper builds a simulation environment from logged real-world campaign data to evaluate budget policies offline, which is a backtesting harness. — [arXiv 2502.02920](https://arxiv.org/abs/2502.02920)
- **Netflix sequential testing.** Netflix has published sequential testing for catching regressions during software deployments (Lindon, Sanden & Shirikian). It is the closest analogue to watching a launched change and halting early without p-hacking. — [arXiv 2205.14762](https://arxiv.org/abs/2205.14762)
- **Anytime-valid inference.** Netflix with HBS (Tingley et al.) work on anytime-valid inference. Spotify reports that mSPRT was popularised and extended by Optimizely, Uber, Netflix and Amplitude. — [HBS D^3](https://d3.harvard.edu/?p=24433); [Spotify, Choosing a sequential testing framework](https://engineering.atspotify.com/2023/3/choosing-sequential-testing-framework-comparisons-and-discussions)

### Inferences
- **Decision ledger schema (design proposal, not sourced).** Each row records:
  - decision id;
  - timestamp;
  - the agent's autonomy level at that moment;
  - the input snapshot hash;
  - the proposed action and the action actually taken, which may be none (shadow) or a human override;
  - the action's propensity or probability, if randomised;
  - the expected effect with its interval;
  - guardrail verdicts;
  - outcome reads at +3h, +24h and +72h, each against a counterfactual baseline (Section 5 forecast or a holdout).

  Without the propensity and the counterfactual-at-decision-time, OPE and honest scoring are impossible later.
- **Shadow mode** is the evidence base for the Section 1 graduation gate. Run the agent at L3, log what it would do, and compare it with what the human did and with the subsequent outcome. Score agreement and regret where the two diverged.
- **Small randomisation for identification.** Deliberately randomising a small part of the agent's actions, such as which of two near-equal ad sets gets a budget nudge, creates the propensities that IPW and DR need. It ties into the exploration argument in Section 4.
- **Short-horizon outcomes are noisy.** At 3h, mostly validate execution (spend pacing, delivery, no breakage), not performance. Performance judgement belongs at 24–72h and needs a comparator, because hour-of-day and day-of-week seasonality dominate short windows.

### Gaps
- I found no primary source on shadow-mode evaluation of autonomous agents in business ops, or on agent "decision ledgers" with fixed 3/24/72h outcome checkpoints.
- CUPED and variance reduction, and Booking.com's experimentation practice, were not retrieved.
- I found no source quantifying OPE reliability at small-brand sample sizes of hundreds of decisions.

## 4. Causal inference for marketing actions

### Takeaway
Observational spend→sales estimates are confounded: demand drives both spend and sales, which Chan & Perry call selection bias. The defensible stack for a small brand is to run a few geo or holdout lift tests, then feed them as priors or likelihood terms into a Bayesian MMM (Meridian, PyMC-Marketing or Robyn). Keep deliberate exploration in the budget loop, because a greedy MMM-driven optimiser stops learning. Use CausalImpact or interrupted time series only when the control series are truly unaffected by the action.

### Cited Findings
- **Identification and confounding.**
  - Chan & Perry (Google, 2017) group MMM challenges into data limitations, selection bias and modelling. Selection bias is any bias in the treatment-selection mechanism that is also correlated with sales. — [Google Research](https://research.google/pubs/challenges-and-opportunities-in-media-mix-modeling/); [PDF](https://research.google.com/pubs/archive/2d0395bc7d4d13ddedef54d744ba7748e8ba8dd1.pdf)
  - Google's paid-search bias paper names ad-targeting selection bias as a major obstacle. The bias arises when underlying demand drives both ad spend and sales, and it is especially acute in digital channels. — [arXiv 1807.03292](https://arxiv.org/abs/1807.03292)
- **Meridian (Google).**
  - Calibration means setting channel ROI priors from experiments. Meridian recommends ROI priors even without experiments, and its defaults are moderately informative. — [Meridian: ROI priors and calibration](https://developers.google.com/meridian/docs/advanced-modeling/roi-priors-and-calibration)
  - Flat priors for uncalibrated channels risk high-variance, overfit estimates. A lognormal is the usual ROI prior. `roi_calibration_period` restricts a prior to a time window. — [Meridian: ROI priors and calibration](https://developers.google.com/meridian/docs/advanced-modeling/roi-priors-and-calibration)
  - **Estimand mismatch.** The MMM's counterfactual is zero spend, while experiments may compare against reduced spend. Experiment timing and population may also differ from the MMM's. Translating an experiment into a prior adds uncertainty beyond the experiment's standard error. — [Meridian: set custom priors using past experiments](https://developers.google.com/meridian/docs/advanced-modeling/set-custom-priors-past-experiments)
  - Meridian computes a composite calibration score, weighting implausible ROI at 0.5 and high variance and potential bias at 0.25 each. It flags channels scoring below 67.5 as calibration candidates. — [Meridian channel recommendation](https://developers.google.com/meridian/docs/post-modeling/channel-recommendation)
  - A CalibrationBuilder translates experiments into priors and integrates with Meridian GeoX. — [Meridian ROI priors](https://developers.google.com/meridian/docs/advanced-modeling/roi-priors-and-calibration); [GeoX design methodology](https://developers.google.com/meridian/geox/design-methodology)
- **PyMC-Marketing.**
  - Lift tests (channel, x, delta_x, delta_y, sigma) are added to the likelihood with `add_lift_test_measurements`, so each channel's saturation curve is constrained to match the test. The observation distribution is Gamma. — [PyMC-Marketing lift test calibration](https://pymc-marketing.readthedocs.io/en/stable/notebooks/mmm/mmm_lift_test.html); [JOSS paper](https://joss.theoj.org/papers/10.21105/joss.10805.pdf)
  - **Independence caveat.** Do not calibrate an MMM against a lift estimate derived from the same fitted MMM, because its own assumptions come back as fake independent evidence. — [CausalPy ITS lift test](https://causalpy.readthedocs.io/en/latest/notebooks/its_lift_test.html)
- **Robyn (Meta).**
  - Multi-objective hyperparameter search over NRMSE and DECOMP.RSSD, adding MAPE.LIFT when calibrating. Calibration accepts only point estimates. — [Robyn reference manual](https://cran.ms.unimelb.edu.au/web/packages/Robyn/refman/Robyn.html); [robyn_mmm docs](https://rdrr.io/cran/Robyn/man/robyn_mmm.html)
  - DECOMP.RSSD penalises divergence between effect share and spend share. Critics call this optimising for "politics" rather than truth. — [Recast critique](https://getrecast.com/decomp-rssd/)
- **Exploration in the MMM loop: Orduz & De Rosa, "Earning and Learning in MMM"** (arXiv 2612.13736, v1 19 Aug 2026, v3 11 Dec 2026; the ID/date mismatch was noted on the abstract page).
  - The setup is a simulated six-channel market with a weekly refit Bayesian MMM and an optimiser setting budgets. A greedy optimiser stops varying spend, so saturation uncertainty stops shrinking.
  - **Stationary market.** Moving 10–25% of weekly budget about one week in ten, with directed exploration, cost 1.2% of annual revenue against 0.8% for greedy. It removed 52% of the initial uncertainty against 30% for greedy.
  - **Misspecified market.** When the model is wrong about an under-funded channel, greedy lost about 34% of achievable revenue against 4.0% for directed exploration.
  - Policies compared included random shifts, directed exploration, Thompson sampling and UCB.

  — [arXiv 2612.13736](https://arxiv.org/abs/2612.13736)
- **Bandits for budget allocation.**
  - Multi-task combinatorial bandits combine a Bayesian hierarchical model with Thompson sampling across campaigns and ad lines. — [arXiv 2409.00561](https://arxiv.org/abs/2409.00561)
  - A combinatorial bandit with a saturating mean function and change-point-triggered exploration handles non-stationary campaigns. — [arXiv 2502.02920](https://arxiv.org/abs/2502.02920)
  - A budget-constrained causal bandit reportedly beats standard and budgeted Thompson sampling on Criteo Uplift (per abstract). — [arXiv 2604.26169](https://arxiv.org/abs/2604.26169)
- **CausalImpact (BSTS).**
  - It assumes the control series were not affected by the intervention, and that the pre-period relationship between treated and control series persists. All inferences depend critically on that assumption. `dynamic.regression` relaxes stationarity. Watch `prior.level.sd`. TFP CausalImpact is the Python implementation. — [CausalImpact vignette](https://google.github.io/CausalImpact/CausalImpact.html); [README](https://raw.githubusercontent.com/google/CausalImpact/master/README.md)
  - CausalPy offers interrupted time series (ITS) for lift tests. — [CausalPy ITS lift test](https://causalpy.readthedocs.io/en/latest/notebooks/its_lift_test.html)
- **GeoLift (Meta open source).**
  - `GeoLiftMarketSelection()` runs simulation-based power analysis and reports, for each candidate test set, the minimum detectable effect (MDE), the minimum investment for a successful test, and model fit. Default simulated lifts are 0–25% in 5% steps. With stable history, `lookback_window = 1` can suffice. — [GeoLift walkthrough](https://rdrr.io/github/facebookincubator/GeoLift/f/vignettes/GeoLift_Walkthrough.md)
  - An independent replication notes that MDE estimates get noisier with fewer backtests. — [mlsynth GeoLift](https://mlsynth.readthedocs.io/en/latest/geolift.html)
- **DoWhy.**
  - Its workflow is model → identify → estimate → refute. Refuters include:
    - placebo treatment (the effect should go to about 0);
    - random common cause (the estimate should not move);
    - dummy outcome;
    - bootstrap and data-subset stability.

    — [DoWhy paper arXiv 2011.04216](https://arxiv.org/abs/2011.04216); [DoWhy refute guide v0.8](https://petergtz.github.io/dowhy/v0.8/user_guide/effect_inference/refute.html)
  - Passing refuters raises confidence but does not prove causality. — [DoWhy tutorial](https://p-shekhar.github.io/notebooks/tutorials/dowhy/08_refuters_placebos_negative_controls_sensitivity.html)

### Inferences
- **The spend effect cannot be learned from observational data.** For about 200 days of daily data with spend that follows demand, the observational spend effect is likely not identified. This matches Chan & Perry's selection-bias problem, and the project's own causal-SCM notes found the spend effect unidentified. The fix is design, not modelling: create exogenous variation.
  - A geo holdout, via GeoLift or Meridian GeoX, if the brand ships to enough regions.
  - Scheduled on/off or budget-pulse tests.
  - Small randomised budget shifts by the agent, which also produce OPE propensities (Section 3).
- **Recommended stack:**
  1. One or two lift tests on the largest channel.
  2. Calibrate a Bayesian MMM (PyMC-Marketing in Python fits the stack, with lift tests in the likelihood; Meridian if geo-level data exists).
  3. Run budget decisions as Thompson sampling or directed exploration over the posterior response curves, with exploration capped at 10–25% of budget about 1 week in 10, per Orduz & De Rosa.
  4. Batch the edits so they do not keep resetting Meta's learning phase (Section 2).
- **Creative testing is a better bandit fit than budget.** There are more arms, faster feedback and less confounding. Thompson sampling over creatives within an ad set is the cheapest win. Budget allocation across channels should move slowly and be MMM-guided.
- **Do not use the brand's own other campaigns as CausalImpact controls** when the agent shifts budget between them; that violates the unaffected-controls assumption. Prefer external series such as organic or branded search, unaffected geos, or category trends.
- **Use DoWhy refuters as an automatic sanity gate.** If a placebo refuter still shows an effect, the agent should downgrade its confidence and not act.

### Gaps
- I found no source on minimum data length or quality for Robyn or Meridian. That matters because about 200 daily points with few channels is thin for MMM, but no threshold was found.
- The mechanics of Meta Conversion Lift (eligibility, minimum spend, holdout design) were not retrieved.
- Uplift modelling (meta-learners, CausalML) was not covered by any source retrieved.
- No source covers GeoLift or synthetic control with very few geos, the likely situation for a small D2C brand. MDE could be impractically large.
- I could not see the Chan & Perry full text, so its specific remedies for targeting bias are unconfirmed.

## 5. Baselines and anomaly detection for launch monitoring

### Takeaway
Use an online detector for "is something breaking now" and an offline segmenter for "when did the regime change". Bayesian Online Changepoint Detection (BOCD) and PELT via ruptures are the standard open tools. Sequential tests (mSPRT, anytime-valid inference) are the principled way to declare a launch regression early. The sources found did not cover hour-of-day baselines, robust z-scores or prediction intervals for ad metrics.

### Cited Findings
- **BOCPD** (Adams & MacKay, 2007) does exact online inference of the most recent changepoint. It tracks the posterior over "run length", the time since the last change, with message passing. Python implementations exist, such as `bocd` on PyPI. — [arXiv 0710.3742](https://arxiv.org/abs/0710.3742); [bocd on PyPI](https://pypi.org/project/bocd/0.1.0/)
- **ruptures** is a Python library for *offline* change-point detection (PELT and others), used as `rpt.Pelt(model="rbf").fit(signal).predict(pen=10)`. — [arXiv 1801.00826](https://arxiv.org/abs/1801.00826); [GitHub deepcharles/ruptures](https://github.com/deepcharles/ruptures)
- **Change-point detection as an exploration trigger.** A combinatorial-bandit budget paper uses change-point detection to trigger re-exploration on non-stationary campaigns, linking monitoring to allocation. — [arXiv 2502.02920](https://arxiv.org/abs/2502.02920)
- **Sequential testing for deployment regressions** (Netflix) is the analogue of launch monitoring with valid early stopping. — [arXiv 2205.14762](https://arxiv.org/abs/2205.14762); [Spotify comparison of sequential frameworks](https://engineering.atspotify.com/2023/3/choosing-sequential-testing-framework-comparisons-and-discussions)

### Inferences
- **Launch-monitor baseline (design, not sourced).** Expected value for hour h on weekday d is the median of the same hour-of-week over the trailing N weeks, scaled by today's pacing. Flag a deviation with a robust z-score, (x − median) / (1.4826·MAD), and require persistence over 2 or more consecutive hours. With roughly 28 weeks of hourly ad data, an hour-of-week baseline has only about 28 points per cell. Pool adjacent hours, or model log-counts with Poisson or negative-binomial intervals, for low-volume metrics such as purchases.
- **Leading indicators.** For hour-level launch checks, prefer CTR, CPM, landing-page views and add-to-cart over purchases and ROAS, because they reach usable counts sooner. Purchases and ROAS are 24–72h judgements (Section 3 ledger).
- **Division of labour.** Run BOCD on daily account metrics to raise "regime changed" events that pause auto-actions (Section 2 circuit breaker). Use ruptures offline when building backtests, to segment history before fitting baselines.

### Gaps
- No source retrieved covers:
  - hour-of-day or hour-of-week seasonal baselines for ad metrics;
  - robust z-score/MAD practice in ad monitoring;
  - conformal or prediction-interval methods for launch monitoring;
  - empirical validation of leading indicators in paid social.
- The formulas above are standard statistics, but they are unsourced in these notes.

## 6. Memory and playbooks: accumulating learned rules without drift

### Takeaway
Published agent-memory designs fall into three kinds:
- textual rules and insights edited by voting (ExpeL);
- reusable workflows induced from successful trajectories (Agent Workflow Memory);
- executable skills admitted only after self-verification (Voyager).

Recent work warns that reflective memories can be confidently wrong ("memory confabulation"). Playbook entries need an outcome-based verification gate and expiry, not just LLM self-assessment.

### Cited Findings
- **Agent Workflow Memory** (Wang, Mao, Fried & Neubig; CMU/MIT, Sep 2024) induces reusable workflows from agent trajectories, each a textual description plus steps, and injects them into memory. Gains grow as the train–test gap widens. — [arXiv 2409.07429](https://arxiv.org/abs/2409.07429)
- **Voyager** keeps a skill library of executable code indexed by natural-language descriptions and retrieved by embedding similarity. Skills are refined with execution feedback, and a self-verification step admits only programs confirmed to achieve their goal. (Described via citing papers; the Voyager primary listing was not checked.) — [SoK: Agentic Skills, arXiv 2602.20867](https://arxiv.org/abs/2602.20867)
- **ExpeL** (Zhao et al., AAAI 2024) extracts natural-language insights from trial-and-error experience. The list is maintained with ADD, UPVOTE, DOWNVOTE and EDIT operations, weighted toward recurring failure patterns. Past successes serve as in-context examples. — [arXiv 2308.10144](https://arxiv.org/abs/2308.10144); [AAAI](https://ojs.aaai.org/index.php/AAAI/article/view/29936)
- **Reflexion** (Shinn et al., NeurIPS 2023) writes verbal self-reflections into episodic memory, without weight updates. Its evaluator's outcome check is the verification signal. — [arXiv 2303.11366](https://arxiv.org/abs/2303.11366)
- **"Honest Lying: Understanding Memory Confabulation in Reflexive Agents"** (May 2026 preprint): Reflexion-style agents can write confident but incorrect accounts, store them and reuse them across trials. It cites ExpeL-style rule libraries as related (per abstract). — [arXiv 2605.29463](https://arxiv.org/abs/2605.29463)
- **Further 2026 lines:**
  - compiling and curating skills from *verified* traces;
  - "compile, not merely retrieve" procedural memory.

  (Per abstract/title only.) — [arXiv 2611.01386](https://arxiv.org/abs/2611.01386); [arXiv 2608.08995](https://arxiv.org/abs/2608.08995); [Survey: Adaptation of Agentic AI, arXiv 2512.16301](https://arxiv.org/abs/2512.16301)

### Inferences
- **Playbook rule as a hypothesis record (design proposal).** Each rule is a testable claim, for example "for creative type X in category Y, pause if CTR < p25 of account after 1,000 impressions". It records:
  - its provenance: the decision-ledger rows that produced it (Section 3);
  - an evidence count;
  - a last-validated date;
  - a scope;
  - a status: candidate, verified or retired.

  This is ExpeL's voting with a Voyager-style verification gate, where verification means outcome data, not the LLM's self-judgement. That directly addresses the confabulation risk.
- **Promotion.** A rule moves from candidate to verified only after it beats the default on held-out ledger outcomes or on an OPE/backtest (Section 3).
- **Demotion.** Demote a rule when:
  - a BOCD regime change hits its scope;
  - its recent hit-rate decays;
  - it has not been re-validated within a time-to-live, since marketing dynamics drift with seasonality, creative fatigue and platform algorithm changes.
- **Retrieval.** Prefer AWM-style retrieval of *workflows* ("how to diagnose a CPA spike") for procedures, and keep numeric thresholds in config or policy-as-code (Section 2), not in free-text memory. That way a drifting memory cannot silently change a risk limit.

### Gaps
- No source found evaluates agent memory or playbooks in business or marketing domains.
- I did not read the mitigations proposed by "Honest Lying" or the verified-trace skill papers; abstract-level only.
- Case-based reasoning literature for marketing decisions was not retrieved.

## 7. Multi-agent orchestration for business ops

### Takeaway
The best-documented production pattern is orchestrator–worker: a lead agent plans, spawns specialised workers in parallel and synthesises their results. It costs about 15× the tokens of chat. It suits breadth-first, separable work and suits tightly coupled shared-state tasks poorly. For marketing ops, that argues for a few specialists triggered by events, with deterministic shared state, rather than many chatty agents.

### Cited Findings
- **Anthropic's research system** has a lead agent that plans, spawns parallel subagents, reviews their results and can spawn more, plus a separate citation agent. — [Anthropic, multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system)
- **Delegation.** Vague delegation caused duplicated or misread work. Each subagent needs an objective, an output format, tool and source guidance, and clear task boundaries. — [Anthropic, multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system)
- **Effort scaling.** Simple fact-finding takes about 3–10 tool calls by one agent, while complex tasks may use more than 10 subagents. An early failure mode was spawning too many subagents for simple queries. — [Anthropic, multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system)
- **Cost and fit.** Agents use about 4× the tokens of chat and multi-agent systems about 15×. Domains where all agents must share the same context, or where there are many inter-agent dependencies, fit poorly. — [Anthropic, multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system)
- **Reported gain.** An Opus 4 lead with Sonnet 4 subagents beat single-agent Opus 4 by 90.2% on Anthropic's internal research eval. — [Anthropic, multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system)
- **Simple patterns first.** Both Anthropic and OpenAI recommend starting with simple, composable patterns (workflows, routing, orchestrator–workers) before multi-agent complexity. — [Anthropic, Building effective agents](https://www.anthropic.com/engineering/building-effective-agents); [OpenAI guide (PDF)](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf)

### Inferences
- **Marketing roles (design proposal).**
  - A **monitor**: deterministic code with BOCD, hourly baselines and circuit breakers, which emits events. It should not be an LLM.
  - **Analyst workers**, invoked on events: a creative analyst and a media/budget analyst. Each returns a structured proposal with the Section 3 ledger fields.
  - An **orchestrator** that merges proposals, runs them through the policy engine (Section 2) and routes each to auto-act or human approval by risk tier (Section 1).
- **Shared state.** The decision ledger plus a versioned playbook (Section 6) serve as the blackboard. Agents read and write structured records, not each other's transcripts, which sidesteps Anthropic's "shared context" poor-fit case.
- **Event-driven triggers.** Triggers such as an anomaly, a learning phase exiting or a daily close keep token cost bounded, unlike continuous polling by LLM agents. That matters given the 15× multi-agent token cost.

### Gaps
- No primary source found on blackboard architectures or event-driven multi-agent systems specifically for marketing or business ops.
- No published evaluations of "media buyer / creative analyst / monitor" agent teams were found. Vendor claims were not retrieved or relied on.
- I saw a Dec 2026 arXiv title, "From Predicting to Deciding: A Causal Agentic Framework for Conversational Intervention Analysis in Retail" ([arXiv 2612.15411](https://arxiv.org/abs/2612.15411)), only in search results. Its content is unverified, but it may be directly relevant.
