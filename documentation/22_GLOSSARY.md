# 23. Glossary

| Term | Meaning |
|------|---------|
| A06 meter | The Marketing agent's meters: each metric against its goal and its own history, banded Excellent to Critical (14.8) |
| Artifact | A typed stored result (`v3_artifacts`, `artifacts`): evidence, forecast, causal and other payloads |
| Attempt | One lease-fenced execution try of a run (`run_attempts`) |
| auto_apply | Per-bot limit (0 or 1) deciding whether a filed proposal is approved in the same turn; 0 for every bot |
| Bot | A standing assistant with a goal, instructions, skills, knowledge, limits and triggers (15.1) |
| Bundle (context) | History, memories and summary assembled for a run (`ContextBundle`) |
| Campaign Pilot | Bot template that runs a scoped set of Meta campaigns under a budget ceiling (15.2) |
| Core | Seleric Agent Core, the MCP gateway the agent reads data through |
| Correction pass | The single re-run of the loop that lists exactly which figures failed verification |
| Decision | A recommendation tracked as open, taken or dropped, and measured at 3, 24 and 72 h (15.7) |
| Deep turn | A turn with higher step, tool and Python budgets and escalated effort, started by `escalate`, `run_python` or a bot policy (12.6) |
| Domain health | Per-domain snapshot of selected metrics with judgement of the latest value |
| Evidence | A stored tool result row set (`EvidenceArtifact`) referenced by `query_id` |
| Finding | An open issue raised by target monitoring or the live ads monitor (`monitor.findings`) |
| Grounding | The deterministic check that each figure in an answer is measured or derived from tool results |
| Hot path | The per-brand SQLite store behind the Today and Live data pages, refreshed every 60 s (11.12) |
| Keep-going pass | One extra pass on a deep turn that traces causes or adds actions before the answer is final |
| Lane / lease | A lease is the time-limited claim a worker holds on an attempt; renewed by heartbeat |
| Loop | The single PydanticAI agent run that answers one turn |
| Memory | A stored user, project, thread or episodic fact with consent state |
| Mission | One execution of the loop (legacy name); a run has one mission |
| Our attribution | Seleric's own order attribution, used for every marketing outcome in place of platform-reported conversions (D15) |
| Outbox | `submission_outbox` rows written with a submission so dispatch cannot be lost |
| Principal | The authenticated caller: workspace, user, roles, method |
| Proposal | A filed ad change, checked by tenant limits and MCP `validate_only`, waiting for approval (15.5) |
| Run | The conversation-level record of one question's execution |
| Run context | Facts code prepares before a bot run and states after it, declared by a trigger or the bot's scope (15.4) |
| RunResult | The typed result a bot run hands over through `submit_run_result` |
| Scratchpad | Per-run ledger of facts already established, rendered back into the prompt |
| Skill | A reusable instruction block for bots, with the tools it brings |
| Target (monitoring) | A floor, target and ceiling band for a metric |
| Trigger | What starts a bot run: cron, signal, watch, webhook, chat or manual (15.3) |
| Trust gate | Rules that set aside days whose data events make a metric unjudgeable |
| Unverified note | Text appended to an answer when figures still fail verification after the correction pass |
