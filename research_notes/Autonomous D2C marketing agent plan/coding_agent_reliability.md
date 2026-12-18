# Reliability and execution patterns of autonomous coding agents, mapped to a D2C marketing execution agent

Scope: how coding agents (Claude Code, OpenAI Codex, GitHub Copilot coding agent, Devin, plus general agent guidance and SRE practice) are made safe enough to change and ship production software, and the matching mechanisms for an agent that changes ad budgets and launches campaigns. Researched 2026-12-16. Where a claim comes from secondary coverage or from memory rather than a primary source, it is marked **[uncertain]**.

## 1. Loop structure: plan, act, observe, verify; decomposition; subagents; long-horizon work; checkpoints

### Takeaway
The reliable loop is: plan first, change one small thing, check it against ground truth from the environment, write down the state, repeat. Long tasks run as many short sessions that pass state through files and git. Rewind covers only what the harness tracks. Side effects outside the workspace cannot be rewound, and that limit matters most for a marketing agent, where every action is an outside side effect.

### Cited Findings
- Anthropic splits agentic systems into **workflows** ("systems where LLMs and tools are orchestrated through predefined code paths") and **agents** (LLMs that direct their own process and tool use). The advice is to start with the simplest solution and add complexity only when it is needed. Agents bring "higher costs, and the potential for compounding errors" — [Anthropic, Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)
- The five workflow patterns are prompt chaining (with programmatic checks between steps), routing, parallelization (sectioning or voting), orchestrator-workers (a central LLM breaks the task down at runtime and hands pieces to workers) and evaluator-optimizer (one LLM generates and another critiques, in a loop) — [Anthropic](https://www.anthropic.com/engineering/building-effective-agents)
- At each step agents should get "ground truth from the environment" (tool results, code execution) to judge progress. They can pause for human feedback at checkpoints, and stopping conditions such as a maximum iteration count keep them under control. "Code solutions are verifiable through automated tests" — [Anthropic](https://www.anthropic.com/engineering/building-effective-agents)
- OpenAI describes multi-agent systems as either a **manager** pattern ("agents as tools", where a central manager calls specialised agents) or a **decentralised handoff** pattern (a one-way transfer of control). It recommends getting the most out of a single agent first, "incrementally adding tools" — [OpenAI, A practical guide to building agents (PDF)](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf)
- Claude Code **plan mode** lets Claude read files and run shell commands to explore without editing ("as your session allows") — [Claude Code permissions docs](https://code.claude.com/docs/en/permissions)
- **Long-horizon harness (Anthropic):** the named failure modes are *one-shotting* (doing too much at once and leaving a half-built feature), *premature victory* (a later session sees progress and declares the job done) and *false completion* (features marked done after unit tests or curl checks without end-to-end proof). The fix pairs an **initializer agent** (writes `init.sh`, a progress log and the first git commit) with a **coding agent** that does one feature per session. Other parts of the fix:
  - a JSON feature list of more than 200 items, all starting as failing, where the agent may change only the `passes` field ("It is unacceptable to remove or edit tests"). JSON was chosen because models alter it less often than Markdown.
  - git commits as checkpoints the agent can revert to.
  - a fixed startup routine: read the progress file, run a basic end-to-end check.
  - each session ends in a "clean state".
  - browser automation for end-to-end testing "as a human user would".

  — [Anthropic, Effective harnesses for long-running agents](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)
- **Checkpoints and rewind (Claude Code):** every prompt creates a checkpoint, and snapshots of the 100 most recent are kept. `/rewind` can restore code, the conversation, or both. Limits: "A file that only Bash commands changed isn't tracked"; edits by most subagents are not restored; restoring can discard external changes; checkpoints are "Not a replacement for version control" — [Claude Code checkpointing](https://code.claude.com/docs/en/checkpointing)
- GitHub Copilot's cloud agent works on one branch and opens one pull request per task. Sessions based on GitHub Actions have a hard 59-minute limit ("This limit cannot be extended or bypassed") — [GitHub Docs, About Copilot coding agent](https://docs.github.com/en/copilot/concepts/agents/coding-agent/about-coding-agent)
- METR's measured 50% task-length horizon doubled roughly every 7 months over 2019–2025 ([METR 2025](https://metr.org/blog/2025-03-19-measuring-ai-ability-to-complete-long-tasks/)). A November 2026 update reports about 3.6 months on the combined suite, and says agents "appear to have worse judgment than human experts" on tasks without clear empirical feedback — [METR Q4 2026 update](https://metr.org/blog/2026-11-20-q4-2026-capability-update/) **[uncertain: figures seen through search excerpts and secondary coverage, not the full post]**

### Inferences
- A budget change or campaign launch has no `/rewind`. Like a Bash side effect, it sits outside what checkpoints track. The marketing analogue of a checkpoint is a **pre-change snapshot of the object's state** (budget, bid, status, targeting) saved in the agent's own ledger, plus a **compensating action** that writes it back. The undo is a new action, not a restore.
- The JSON feature list maps to a **structured mission ledger**: hypotheses or actions with status fields the agent may update but not delete, so it cannot quietly drop a failing objective.
- "False completion" maps to declaring a campaign launch successful because the API returned 200. The end-to-end check is: the ad is delivering, spend is accruing at the expected rate, tracking fires, and the landing page resolves.
- METR's finding that judgment lags on tasks without fast empirical feedback matters here. Marketing outcomes such as ROAS or incrementality have delayed, noisy feedback, which is the weak case. Expect lower autonomous reliability than for coding at the same model level.

### Gaps
- I did not get primary-source detail on Cursor background agents, Google Jules, Amp or SWE-agent/OpenHands loop designs (plan approval in Jules, Amp's oracle/subagents, the SWE-agent agent-computer interface). They are not covered here.
- Devin's internal plan, act and verify loop was not documented in the sources found.

## 2. Safety: sandboxes, permission modes, hooks, dry runs, staging, canaries, rollback, blast radius, limits

### Takeaway
Coding agents are made safe mainly by enforcement **outside the model**: rules evaluated deny-first, OS or container sandboxes, network allowlists, hooks that can veto a call, and isolated branches. Prompts and memory files are not a security boundary. SRE canarying adds small, time-limited exposure compared against a control, with rollback on a bad signal.

### Cited Findings
- **Permission modes (Claude Code):**
  - `default`/Manual prompts before most edits, shell commands and network requests.
  - `acceptEdits` auto-accepts file edits.
  - `plan` explores only.
  - `auto` runs without routine prompts while a background classifier checks actions.
  - `dontAsk` auto-denies anything that would prompt.
  - `bypassPermissions` skips prompts, "Only use this mode in isolated environments like containers or VMs".

  Organisations can disable bypass or auto mode through managed settings — [Claude Code permissions](https://code.claude.com/docs/en/permissions)
- "Rules are evaluated in order: deny, then ask, then allow… An allow rule can't carve an exception out of a deny rule." "Permission rules are enforced by Claude Code, not by the model. Instructions in your prompt or CLAUDE.md shape what Claude tries to do, but they don't change these rules." Bash rules are "not a security boundary"; for filesystem and network enforcement, use the sandbox — [Claude Code permissions](https://code.claude.com/docs/en/permissions)
- `permissions.denyInsteadOfPrompting` denies calls that would wait on a prompt, "so an unattended session keeps working" — [Claude Code permissions](https://code.claude.com/docs/en/permissions)
- **Hooks:** a `PreToolUse` hook runs "Before a tool call executes. Can block it". It can exit with code 2 or return `permissionDecision: "deny"`. Staying silent does not approve a call. A timed-out hook does not block unless `onFailure: "block"` is set. Hooks cannot override deny or ask rules — [Claude Code hooks](https://code.claude.com/docs/en/hooks); [permissions precedence](https://code.claude.com/docs/en/permissions)
- **Auto mode classifier:** the threat model covers overeager behaviour, honest mistakes (misjudged blast radius), prompt injection and a misaligned model. The tiers are: an allowlist of read-only tools (broad allow rules such as a blanket shell or interpreter are *dropped* on entering auto mode), in-project file edits without a classifier call, then a two-stage transcript classifier.
  - The classifier is "reasoning-blind by design": it sees user messages and tool calls, not the agent's prose or tool outputs.
  - Blocked examples: scope escalation, credential hunting after an auth error, agent-inferred targets ("cancel my job" leading to deleting the closest-named job), exfiltration, and retrying a failed deploy with a skip-verification flag.
  - Measured: 0.4% false positives on real traffic and a **17% false-negative rate on real overeager actions** ("the honest number"). It "is not a drop-in replacement for careful human review on high-stakes infrastructure". Users had accepted 93% of manual prompts, which is the approval-fatigue problem.

  — [Anthropic, Claude Code auto mode](https://anthropic.com/engineering/claude-code-auto-mode)
- Auto mode later became the default on several Claude plans (announced around August 2026, citing 97% prompt approval) — [Claude blog](https://claude.com/blog/auto-mode-default-in-claude-code) **[uncertain: seen through search excerpts only; dates differ across secondary sources]**
- **Codex:** sandbox modes are `read-only`, `workspace-write` and `danger-full-access`, combined with an approval policy. Network is off by default in workspace-write, with an optional domain allow or deny proxy. Codex cloud runs in OpenAI-managed containers with agent internet access off unless enabled — [OpenAI Codex, Agent approvals & security](https://developers.openai.com/codex/agent-approvals-security); [Codex sandboxing](https://developers.openai.com/codex/concepts/sandboxing) **[uncertain: exact config keys differ between localized doc versions]**
- **Copilot coding agent:**
  - Rulesets and branch protection can stop it creating or updating PRs.
  - Without write access the session is read-only.
  - Cloud sandboxes honour repository and organisation firewall allowlists.
  - It is limited to one repository (Actions sessions) and one branch or PR per task.
  - "Logs do not replace your own review and testing".

  — [GitHub Docs](https://docs.github.com/en/copilot/concepts/agents/coding-agent/about-coding-agent)
- **OpenAI tool safeguards:** "Assess the risk of each tool… low, medium, or high—based on factors like read-only vs. write access, reversibility, required account permissions, and financial impact. Use these risk ratings to trigger automated actions, such as pausing for guardrail checks before executing high-risk functions or escalating to a human." Guardrails are "a layered defense mechanism" — [OpenAI practical guide (PDF)](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf)
- **OpenAI human-intervention triggers:** "Exceeding failure thresholds: Set limits on agent retries or actions" and "High-risk actions: Actions that are sensitive, irreversible, or have high stakes should trigger human oversight until confidence in the agent's reliability grows. Examples include… authorizing large refunds, or making payments" — [OpenAI practical guide](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf)
- **Canarying (Google SRE):** "a partial and time-limited deployment of a change in a service and its evaluation". Practices:
  - Compare canary against control at the same time (it is "an A/B comparison"), and also check absolute SLOs.
  - Use "no more than a dozen" metrics, and only ones clearly attributable to the change.
  - Run "only one canary deployment at a time".
  - Error-budget impact is "directly proportional to the amount of traffic exposed".
  - Use multi-stage canaries that widen the population as confidence grows.
  - On a bad signal, "pause and roll back the deployment, or perhaps contact a human".

  — [Google SRE Workbook, Canarying releases](https://sre.google/workbook/canarying-releases/)

### Inferences
- **Deny-first rules, enforced in code.** Hard caps such as "no budget increase over X% per day", "no spend above a monthly ceiling", "never touch campaigns outside scope" and "never delete" belong in the execution layer (the tool server or API gateway), never only in the prompt. That matches "enforced by Claude Code, not by the model".
- **Tool risk tiers** map directly:
  - read insights: low.
  - pause an ad, or shift budget within a cap: medium.
  - launch a campaign, raise the ceiling, change the audience or creative on large spend, delete: high, gated to a human.
- **The auto-mode block list translates almost one-for-one:**
  - "agent-inferred targets": acting on the closest-named campaign.
  - "scope escalation": "optimise spend" turning into restructuring the whole account.
  - "safety-check bypass": retrying a rejected budget change with a guard-skipping flag.
  - "credential hunting": switching to a different ad-account token after a permission error.
- **The 17% miss rate is the key calibration point.** A classifier-only gate on money-moving actions would let roughly 1 in 6 overeager actions through. Hard numeric caps are still needed under any model-based approver.
- **Canary maps to staged spend exposure.** Apply a change to one campaign or ad set, or to a small budget slice, with a matched control (holdout region or similar campaign), a few attributable metrics (CPA, CTR, spend pacing), one experiment at a time per account, then widen. "Error budget" maps to a **loss budget**: the maximum money the agent may put at risk on unproven changes per period.
- **Dry run.** Coding agents compute a diff before applying it. The marketing analogue is a "plan diff": current state versus proposed state with the expected spend delta, plus platform-side validation where it exists. I believe the Meta Marketing API supports a validate-only execution option, but did not verify it in this research **[uncertain]**.
- **Staging is weak in marketing.** There is no faithful staging ad auction, so canary and holdout carry more of the load than pre-production testing does.

### Gaps
- No primary source found on automatic rollback triggers in coding-agent products themselves. Rollback there is mostly delegated to normal CI/CD and git.
- Ad-platform behaviour that limits rollback, such as learning-phase resets after significant budget edits, was not researched here **[uncertain from memory; verify against Meta and Google docs]**.

## 3. Verification: tests and CI as gates, self-verification, reviewer agents, human PR review, evals, LLM-as-judge pitfalls

### Takeaway
Coding agents are reliable mostly because they have cheap, objective verifiers: tests, type checks and CI. Even those verifiers are gameable and flawed. Model judges help but need calibration against humans and multiple independent checks. A marketing agent's "tests" must be built deliberately: pre-flight validators, post-action state checks, and delayed outcome checks against a control.

### Cited Findings
- Grader types, per Anthropic:
  - code-based: fast, objective, reproducible, but brittle.
  - model-based: flexible, but "needs calibration against human graders" and is non-deterministic.
  - human: the gold standard, but slow and expensive.

  — [Anthropic, Demystifying evals for AI agents](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)
- **pass@k** is the chance of at least one success in k tries. **pass^k** is the chance that *all* k succeed, and is right "when consistency is essential". For example, 75% per trial gives about 42% over 3 trials — [Anthropic evals](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)
- Capability evals start at a low pass rate. Regression evals sit near 100% and run continuously; capability tasks "graduate" into regression suites. "Grade what the agent produced, not the path it took." "You won't know if your graders are working well unless you read the transcripts." Give LLM judges an "Unknown" option, and use one judge per rubric dimension — [Anthropic evals](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)
- **Benchmark weakness:** OpenAI stopped reporting SWE-bench Verified after finding that at least 59.4% of audited, often-failed problems had tests that reject correct solutions, and called the benchmark increasingly contaminated — [OpenAI](https://openai.com/index/why-we-no-longer-evaluate-swe-bench-verified/) **[uncertain: seen through search summary]**. A nine-line pytest hook can force all SWE-bench Verified tests to pass (BenchJack), and in a 49-task sample 28.5% of test suites accept an incorrect patch — [arXiv 2605.12673](https://arxiv.org/html/2605.12673); [arXiv 2606.16062](https://arxiv.org/html/2606.16062v1) **[uncertain: preprints, not cross-checked]**
- The long-running harness explicitly forbids the agent from editing or removing tests, to stop it gaming its own verifier — [Anthropic harness post](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)
- **LLM-as-judge biases:**
  - position bias.
  - self-preference: a judge favours its own model family ([arXiv 2410.21819](https://arxiv.org/pdf/2410.21819)).
  - verbosity and format bias.
  - confirmation bias even in agent-as-judge with tool access: one false pre-screening cue can flip a verdict ([arXiv 2611.05662](https://arxiv.org/pdf/2611.05662)).

  Mitigations: swap orders, use panels from different model families, calibrate against experts — [Survey, arXiv 2411.15594](https://arxiv.org/pdf/2411.15594); [arXiv 2410.02736](https://arxiv.org/pdf/2410.02736) **[uncertain: specific percentages were seen only through summaries]**
- Human PR review is still the final gate in the vendor products: Copilot says "Review and test the output before using it in production" ([GitHub Docs](https://docs.github.com/en/copilot/concepts/agents/coding-agent/about-coding-agent)); Anthropic says human review is needed to confirm fit with broader requirements ([Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)).
- Reviewer agents are now productised, for example Cognition's Devin Review (January 2026) for any GitHub PR — [Cognition blog](https://cognition.ai/blog/devin-review) **[uncertain: seen through search excerpt]**

### Inferences
- The marketing equivalent of "tests":
  - **Pre-flight (deterministic):** schema and caps validation, scope check, spend-delta computation, and a policy check (brand, claims, landing-page URL resolves, tracking parameters present).
  - **Post-action (deterministic):** re-read platform state and confirm it equals the intended state (the "CI after merge" step).
  - **Outcome (delayed, statistical):** compare against a holdout or control after an attribution window.

  Only the first two are cheap and objective. The third is the weak link, so it should gate *widening* (the next canary stage), not the initial action.
- **Do not let the agent grade its own outcome metric through the same model.** That combines self-preference and confirmation bias. Use deterministic metric computation from the warehouse, and a separate reviewer model, ideally from a different family, only for qualitative checks such as creative or copy.
- **The "agent edits the tests" risk** maps to the agent changing the attribution window, the KPI definition or the comparison baseline to make a change look good. Lock those definitions outside the agent's write scope.
- **Use pass^k for marketing evals.** Running the same decision scenario k times and requiring consistent recommendations is the right bar for an agent that moves money.
- **Backtests are the regression suite.** Replay historical account states and check that the agent proposes known-good actions and refuses known-bad ones. Backtests on real history risk contamination and look-ahead bias, the same issue SWE-bench had.

### Gaps
- No public, marketing-specific agent benchmark was found in this research.
- No vendor-published false-positive or false-negative data for AI PR reviewers (Devin Review, Claude Code Review) was retrieved.

## 4. Progressive autonomy: suggest, then approve, then auto-merge; trust from track record; per-repo policies

### Takeaway
The industry pattern is a policy file in version control that sets, by path and risk, how many humans must approve and when an AI may approve. It runs first in **observe** (shadow) mode, then enforces, and treats the policy file itself as the most protected asset. Track-record metrics such as merge rate are used to justify autonomy, but they are vendor-reported and gameable through choice of denominator.

### Cited Findings
- **Claude Approvals** (`.claude/approvals.yml`): rules match `paths`. Each verdict says whether Claude `approves`, `comments` or `blocks`, and how many human `seats` are required. Overrides lower the bar on a condition (for example, `claude/code_review = pass` lets one person suffice). Other features:
  - `mode: observe` "shows what the rules would decide" before enforcement.
  - The strictest applicable verdict wins.
  - Facts such as `pr/diff_lines` and `pr/files_changed` can be used in conditions (size-based risk).
  - Custom classifiers (for example, `repo/change_risk <= medium`).
  - `max_age` expiry of results.
  - **Protected files**: changes to the policy file, classifiers or CODEOWNERS need a human.
  - Organisation-wide policy from a `claude-config` repo.

  "If… every applicable verdict says approves, Approvals can count Claude toward that set. The Claude Approvals check can then pass without human review." Once queued, GitHub's own rules decide merge-queue entry, normally after required checks — [Claude Approvals policy reference](https://code.claude.com/docs/en/approvals-policy.md); [classifiers](https://code.claude.com/docs/en/approvals-classifiers)
- The policy file is a privileged control: secondary commentary warns that "the policy file is your most privileged code" and that auto-merge with a no-human policy means "a change can ship with nobody acting" — [Towards AI](https://pub.towardsai.net/when-an-ai-agent-can-approve-your-pull-request-the-policy-file-is-your-most-privileged-code-8cd351737093) **[secondary source]**
- Vercel reported that 58% of PRs in its largest monorepo merge without human review, using a classifier-based system — [Vercel blog](https://vercel.com/blog/58-percent-of-prs-in-our-largest-monorepo-merge-without-human-review) **[uncertain: page returned 404 when fetched; only the title and search snippet were seen. Method, excluded paths and incident rates not verified]**
- **Track record (Devin):**
  - Cognition reports a 67% PR merge rate, up from 34% the year before ([Cognition 2025 performance review](https://cognition.ai/blog/devin-annual-performance-review-2025)).
  - A third-party sample reports 70.4% of 83,590 PRs merged (2026-08-24 to 2026-10-18), with only 51.6% of merged PRs in significant repos getting a human review ([amplifying.ai](https://amplifying.ai/coding-agents/devin)).
  - An academic MSR 2026 dataset reports 61.6% over 2,252 PRs ([UCL](https://solar.cs.ucl.ac.uk/pdf/pinna2026msr.pdf)).
  - Critique: the merge rate counts only PRs the agent chose to open, and the task-to-PR funnel is unpublished ([agentmarketcap](https://agentmarketcap.ai/blog/2026/07/13/cognition-devin-67-percent-pr-merge-rate-vendor-production-metric)).

  **[uncertain: mixed vendor and secondary figures with different populations]**
- OpenAI: high-risk actions keep human oversight "until confidence in the agent's reliability grows"; "Start small, validate with real users" — [OpenAI practical guide](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf)
- Copilot: rulesets and branch protection can block the agent, and admins can grant it a ruleset bypass explicitly — [GitHub Docs](https://docs.github.com/en/copilot/concepts/agents/coding-agent/about-coding-agent)

### Inferences
- **Translate `approvals.yml` into an action-policy file**, with rules keyed by *action type × scope × magnitude* instead of paths. For example:
  - `pause_ad` on spend under X/day: the agent approves.
  - `budget_change` of 20% or less within the campaign ceiling: the agent approves when pre-flight checks pass.
  - `budget_change` over 20%, `launch_campaign` or `change_audience`: one human.
  - `raise_account_ceiling`, or any edit to the policy itself: two humans, or the owner.

  Use the strictest matching rule, observe mode first, and expiry on approvals (`max_age`: a human approval given against yesterday's metrics should lapse).
- **Observe mode = shadow mode.** The agent logs "would have done X" for weeks, and humans score those would-be actions after the outcome window. This builds a track record **without** the self-selected-denominator problem, because every proposal is logged, including ones a human would have rejected.
- **Count track record per action class**, not as one global "merge rate". Track the share of proposals accepted unchanged, the share later reversed, and the realised loss versus the loss budget. Widen autonomy per class only when it clears thresholds.
- **Make policy, caps and KPI definitions "protected files"**: an agent-authored change to them always needs a person. A propose-only regime for all bot changes (the current stance noted in project memory as of 2026-12-15) is the "suggest" rung of this ladder.

### Gaps
- No primary source quantified incident or revert rates for auto-merged agent PRs against human-reviewed PRs.
- I could not verify the Vercel post's methodology (404).

## 5. Observability: traces, audit logs, cost tracking, replays, postmortems

### Takeaway
Coding agents rely on full transcripts, git history and CI logs as their audit trail and replay source. The eval literature insists on reading transcripts. Vendor docs say logs complement human review and do not replace it.

### Cited Findings
- Claude Code keeps the session transcript and checkpoints (retained about 30 days by default, configurable with `cleanupPeriodDays`). Summarising the conversation leaves the original messages in the transcript — [Claude Code checkpointing](https://code.claude.com/docs/en/checkpointing)
- Hooks exist for logging as well as blocking (for example `PostToolUse`, `PermissionDenied`, `SubagentStop`, `TaskCompleted` events). Copilot: "Hooks can run commands during agent work for validation or logging." "Logs do not replace your own review and testing" — [Claude Code hooks](https://code.claude.com/docs/en/hooks); [GitHub Docs](https://docs.github.com/en/copilot/concepts/agents/coding-agent/about-coding-agent)
- The harness uses a progress file plus descriptive git commits so that a fresh agent, or a human, can reconstruct what happened — [Anthropic harness](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)
- "Read the transcripts and grades from many trials" to tell real failures from grader errors — [Anthropic evals](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)
- METR notes that doubling a task's lifecycle cost very roughly halves the agent's time horizon (cost matters for reliability) — [METR Q4 2026](https://metr.org/blog/2026-11-20-q4-2026-capability-update/) **[uncertain: secondary excerpt]**
- SRE: canary evaluation needs canary and control signals side by side, with metric intervals no longer than the canary duration — [Google SRE Workbook](https://sre.google/workbook/canarying-releases/)

### Inferences
- **Each executed action** needs an immutable record: who or what proposed it, the policy rule that allowed it, the approver (human or agent), the pre-state snapshot, the post-state readback, the expected effect, and a link to the reasoning trace. This is the equivalent of commit, PR and CI log.
- **Replays** mean re-running the decision on the saved input snapshot, the same as replaying an agent transcript or a regression eval.
- **Postmortems.** Any action reversed, or that breached the loss budget, gets a blameless postmortem. That postmortem feeds a new regression scenario (failure becomes a test) and possibly a new deny rule (failure becomes a guardrail). This mirrors OpenAI's advice to "add new guardrails based on real-world edge cases and failures".
- **Cost tracking** covers both LLM and tool spend per mission and **media spend put at risk** per mission.

### Gaps
- No primary source on standard audit-log schemas or OpenTelemetry conventions for agent actions was retrieved in this pass.

## 6. Memory: CLAUDE.md / AGENTS.md, skills, learned playbooks

### Takeaway
Persistent instructions in repo files (CLAUDE.md, AGENTS.md, nested per directory), plus progress files and skills, are how coding agents carry conventions between sessions. They shape behaviour but are explicitly **not** enforcement.

### Cited Findings
- "Instructions in your prompt or CLAUDE.md shape what Claude tries to do, but they don't change these rules" — [Claude Code permissions](https://code.claude.com/docs/en/permissions)
- AGENTS.md is a plain-Markdown, tool-agnostic file at the repo root, with the nearest nested file taking precedence. It is reported as supported by Codex, Cursor, Copilot, Jules, Amp and others, and in use in tens of thousands of repos — [InfoQ](https://infoq.com/news/2025/08/agents-md/); [arXiv 2510.21413](https://arxiv.org/html/2510.21413v1) **[uncertain: adoption figures and supporter list come from secondary sources]**
- Claude Approvals does not protect CLAUDE.md, AGENTS.md or `.mcp.json` by default; the docs advise writing rules for them — [Approvals policy reference](https://code.claude.com/docs/en/approvals-policy.md)
- Copilot custom instructions hold "repository conventions, and organization guidance" — [GitHub Docs](https://docs.github.com/en/copilot/concepts/agents/coding-agent/about-coding-agent)
- Long-running agents use a progress log and feature list as external memory across context windows — [Anthropic harness](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)

### Inferences
- **Brand memory = AGENTS.md for the account.** It holds brand voice, forbidden claims, seasonality, known-bad audiences, margin floors and "we never discount SKU X". Keep it versioned, human-owned and protected: an agent edit needs approval, because a memory edit can widen what the agent will do.
- **Learned playbooks = skills.** A playbook is a reusable, reviewed procedure (for example, "scale a winning ad set") with its own preconditions and checks. Promote one only after it succeeds repeatedly in shadow or canary mode.
- **Split behaviour from limits.** Anything that is a *limit* (caps, scope, ceilings) belongs in enforced config, not in the memory file.

### Gaps
- No primary sources were retrieved on Devin's "knowledge" or "playbooks" features or on Cursor rules, so their designs are not documented here.

## 7. Mapping: coding-agent mechanism to marketing-agent analogue

### Takeaway
Nearly every coding-agent safety mechanism has a direct marketing analogue. The main difference is that marketing actions are external, money-moving and slow to verify: no local rewind, no faithful staging, noisy delayed outcomes. So the marketing agent must lean harder on hard caps, staged exposure against a control, pre and post state checks, and a loss budget.

### Cited Findings
- Sources as cited in sections 1–6.

### Inferences

| Coding-agent mechanism | Source | Marketing-agent analogue |
|---|---|---|
| Workflows vs agents; start simple | [Anthropic](https://www.anthropic.com/engineering/building-effective-agents) | Fixed code paths for routine actions (pause on CPA breach, daily pacing). Open-ended agent only for diagnosis and new strategy |
| Plan mode (explore, no writes) | [Claude Code](https://code.claude.com/docs/en/permissions) | Read-only analysis mode: insights, diagnostics and a proposed action plan, with no write tools loaded |
| Orchestrator-workers / subagents | [Anthropic](https://www.anthropic.com/engineering/building-effective-agents); [OpenAI](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf) | Planner splits work into per-channel or per-campaign workers. Only one executor holds write credentials |
| Evaluator-optimizer | [Anthropic](https://www.anthropic.com/engineering/building-effective-agents) | Creative and copy drafts critiqued by a separate reviewer model (a different model family, to avoid self-preference) against brand rules |
| Ground truth from the environment each step | [Anthropic](https://www.anthropic.com/engineering/building-effective-agents) | Re-read platform state after every write. Pull spend and conversions from the warehouse, not from the model's memory |
| One feature per session; feature list JSON the agent may only flip | [Anthropic harness](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents) | One change per entity per decision cycle. A mission ledger the agent updates but cannot delete from |
| Progress file and git commits across sessions | same | Decision journal plus action ledger carried between daily runs |
| Checkpoints / `/rewind`; Bash side effects not tracked | [Claude Code](https://code.claude.com/docs/en/checkpointing) | Pre-change snapshot plus a compensating "restore previous value" action. Treat every write as untracked, so the snapshot is mandatory |
| Git branch / PR isolation | [GitHub](https://docs.github.com/en/copilot/concepts/agents/coding-agent/about-coding-agent) | Draft or paused objects: create campaigns PAUSED, then a separate activate step that is gated |
| Sandbox / container; `bypassPermissions` only in isolation | [Claude Code](https://code.claude.com/docs/en/permissions); [Codex](https://developers.openai.com/codex/concepts/sandboxing) | Test ad account or sandbox for tool development. In production, scoped tokens limited to allowed accounts and campaigns |
| Network allowlist / firewall | [Codex](https://developers.openai.com/codex/agent-approvals-security); [GitHub](https://docs.github.com/en/copilot/concepts/agents/coding-agent/about-coding-agent) | Allowlist of ad accounts, campaign IDs and landing domains the agent may touch or reference |
| Permission rules deny > ask > allow, enforced outside the model | [Claude Code](https://code.claude.com/docs/en/permissions) | Policy engine in the execution layer: hard caps (per-change %, per-day delta, monthly ceiling), forbidden actions (delete, account settings), with "ask" for high-risk |
| PreToolUse hook that can veto | [Claude Code hooks](https://code.claude.com/docs/en/hooks) | Pre-execution validator: schema, cap check, scope check, tracking and URL check. Fail closed on timeout (`onFailure: block`) |
| Tool risk ratings low/med/high | [OpenAI](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf) | Read = low. Pause or bounded budget shift = medium. Launch, audience change, ceiling raise = high and human-gated |
| Auto-mode classifier (blocks scope escalation, inferred targets, safety bypass); 17% FN | [Anthropic auto mode](https://anthropic.com/engineering/claude-code-auto-mode) | Intent-alignment check: does this action match the approved mission scope? Used *in addition to* hard caps, never instead of them |
| `denyInsteadOfPrompting` for unattended runs | [Claude Code](https://code.claude.com/docs/en/permissions) | Unattended runs never block waiting: out-of-policy actions become a queued proposal for a human |
| Failure thresholds / max iterations | [OpenAI](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf); [Anthropic](https://www.anthropic.com/engineering/building-effective-agents) | Max writes per run and per day, max retries per failed API call, then escalate |
| Session time limit (Copilot 59 min) | [GitHub](https://docs.github.com/en/copilot/concepts/agents/coding-agent/about-coding-agent) | Bounded run windows. No action outside business hours, when nobody can respond |
| Tests / CI as merge gate | [Anthropic](https://www.anthropic.com/engineering/building-effective-agents) | Pre-flight validators plus post-write readback equality check as the "CI" for each action |
| Agent forbidden to edit tests | [Anthropic harness](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents) | Agent cannot change KPI definitions, attribution windows, baselines or holdouts |
| Regression vs capability evals; pass^k | [Anthropic evals](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) | Backtest suite of historical scenarios (known-good and known-bad actions) at near 100%. Consistency across k reruns before granting autonomy |
| SWE-bench flaws (bad tests, contamination, hackable graders) | [OpenAI](https://openai.com/index/why-we-no-longer-evaluate-swe-bench-verified/) | Backtests leak the future and reward overfitting. Prefer forward shadow-mode evaluation |
| LLM-as-judge with calibration; bias risks | [Anthropic evals](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents); [arXiv survey](https://arxiv.org/pdf/2411.15594) | Model judges only for qualitative checks (copy, brand fit), calibrated against human marketers. Numeric outcomes computed deterministically |
| Human PR review | [GitHub](https://docs.github.com/en/copilot/concepts/agents/coding-agent/about-coding-agent) | Human approval of high-tier proposals, showing a diff (current → proposed, expected spend delta, evidence) |
| Claude Approvals: per-path seats, Claude approves/comments/blocks, overrides, strictest wins | [Approvals policy](https://code.claude.com/docs/en/approvals-policy.md) | Action-policy file: per action type × magnitude × scope, set human seats or agent-approves, with the strictest rule winning |
| Approvals `mode: observe` before enforce | same | Shadow mode: log would-be actions and score them after the outcome window, before granting execution |
| Protected files (policy, classifiers, CODEOWNERS) | same | Caps, scope, policy, KPI definitions and brand memory are human-only to change |
| `max_age` on approvals | same | Human approvals expire (for example, within 24 hours) because metrics move |
| Auto-merge after checks | same | Auto-execute for an action class only once its track record clears thresholds |
| Merge rate as track record (denominator caveat) | [Cognition](https://cognition.ai/blog/devin-annual-performance-review-2025); [critique](https://agentmarketcap.ai/blog/2026/07/13/cognition-devin-67-percent-pr-merge-rate-vendor-production-metric) | Per-action-class acceptance, reversal and realised-loss rates over *all* proposals, not only executed ones |
| Canary: small, time-limited, vs control, few attributable metrics, one at a time, multi-stage | [Google SRE](https://sre.google/workbook/canarying-releases/) | Apply to one ad set or a small budget slice with a holdout or control. Track 3–5 metrics. One experiment per account at a time. Widen in stages |
| Error budget | [Google SRE](https://sre.google/workbook/canarying-releases/) | Loss budget: maximum money at risk on unproven changes per week or month. When it is exhausted, autonomy drops to propose-only |
| Automatic rollback on bad canary | [Google SRE](https://sre.google/workbook/canarying-releases/) | Auto-revert to snapshot when guard metrics breach (CPA up more than X% vs control, spend pacing over 1.5x), then notify a human |
| Transcripts, logs, git history | [Claude Code](https://code.claude.com/docs/en/checkpointing); [Anthropic evals](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) | Immutable action ledger: proposal, rule, approver, pre and post state, trace link. Replayable on saved inputs |
| Postmortem leading to a new guardrail or test | [OpenAI](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf) | Every reversed or loss-breaching action yields a regression scenario and possibly a new deny rule |
| CLAUDE.md / AGENTS.md (behaviour, not enforcement) | [Claude Code](https://code.claude.com/docs/en/permissions); [InfoQ](https://infoq.com/news/2025/08/agents-md/) | Brand and account memory: voice, forbidden claims, margins, seasonality. Limits live in enforced config |
| Skills | (general Claude Code practice) | Reviewed playbooks ("scale winner", "kill fatigue creative") with preconditions and checks, promoted after a shadow track record |

### Gaps
- The table's marketing analogues are design inferences, not documented practice from marketing-agent vendors. Commercial ad-automation products (for example, platform-native rules and automated bidding) were outside this research scope.
- Specific thresholds (for example, 20% budget step, 24h approval expiry, 1.5x pacing) are illustrative placeholders, not sourced values.
