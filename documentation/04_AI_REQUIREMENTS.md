# 5. AI and model requirements

This chapter states what the language-model parts of the product must and must not do, how models are chosen and governed, how much autonomy the AI has, and how its behaviour is evaluated. The mechanisms are described in chapters 13–15.

## 5.1 Principles

1. **The model reasons; code computes and checks.** Figures, visuals, verdict bands, decision status and guardrails are code. The model chooses what to read and writes the explanation (charter objectives 1, 6; D-247; ADR-003).
2. **Behaviour lives in the prompt; settings do not.** Prompt modules describe *how to work*. Limits, thresholds, recipients, date axes and scope go through configuration, tool arguments or declared run contexts, never prompt prose (owner rule; D-247).
3. **Generic, not per-question.** No question-specific tools, mappings or prompt rules. When a term resolves badly, the fix goes in term-to-data resolution (catalogue, resolver), never a special case.
4. **Nothing semantic in code.** No metric, dimension, view or brand literal in Python. Everything comes from the live catalogue (`scripts/lint_semantic_literals.py`).
5. **People own consequences.** Any action outside the product (email, ad change) needs a person, unless a person switched on auto-apply for that bot.

## 5.2 Numeric faithfulness

| Id | Requirement | Mechanism | Status |
|----|-------------|-----------|--------|
| AI-1 | Every figure in an answer shall be **measured** (in a tool result of this turn or of the thread's recent payloads) or **derived** by one arithmetic step (sum, difference, ratio, % change, share) from figures that belong together | `agent/grounding.py` character scan, entity-scoped pools | Implemented |
| AI-2 | A figure bound to the wrong entity (the value exists but belongs to another row) or with the wrong sign shall fail | `misbound`, `sign mismatch` findings | Implemented |
| AI-3 | Failing figures shall trigger exactly **one** corrective pass naming each problem. A rewrite that drops verified content (keeps under 60 % of verified figures when the draft had at most a quarter flagged) is rejected and the draft kept. Anything still failing ships with "⚠ Not verified against the data: …" and the limitation `UNVERIFIED_FIGURES` | `loop.py`, `lost_substance`, `unverified_note` | Implemented |
| AI-4 | A figure the model computes beyond one step shall be computed in `run_python`, whose output becomes evidence | sandbox evidence, literal guard (a script may not type in a fetched value ≥ 3 significant digits) | Implemented |
| AI-5 | Placeholders (`?` for a value) shall never ship | `placeholders()` | Implemented |
| AI-6 | Facts that code read before a bot run (plan figures, live state, decisions) shall be stated by code in the run's record, not re-typed by the model. The model misquoted live state before (a paused campaign "remains ACTIVE", an invented overspend) | `services/bots/contexts.py`, `pilot_state.py`, `report.final_answer` | Implemented |

## 5.3 Tool use and data access

| Id | Requirement | Mechanism | Status |
|----|-------------|-----------|--------|
| AI-7 | The loop shall call only allow-listed **read** tools of Core: catalogue, `metrics_query`, `metrics_drilldown`, `insights_explain`, `build_dataset_query`, and the live ad **read** tools for bots and chat lookups. No SQL tool, no direct write tool | `agent/mcp_toolset.py::ALLOW`, `ADS_READ_TOOLS` | Implemented |
| AI-8 | Tool arguments shall be validated against the server's published schema and checked for known misuse before the call; failures return to the model as results, not exceptions | `validate`, `filter_misuse` | Implemented |
| AI-9 | Identical calls in one turn shall be served from the turn cache | `TurnState.seen` | Implemented |
| AI-10 | When sign-in is on, queries outside the person's Dashboard views shall be refused before the call | `access_scope.blocked_query` | Implemented (uncommitted) |

## 5.4 Depth, budgets and effort

| Id | Requirement | Value (default / deployed) | Status |
|----|-------------|----------------------------|--------|
| AI-11 | A normal turn is bounded: model steps, tool calls, soft time. When a budget is spent, tools are withdrawn and the model answers from the evidence it has | `AGENT_MAX_STEPS` 10, `AGENT_MAX_TOOL_CALLS` 20, `AGENT_TURN_BUDGET_S` 150 s | Implemented |
| AI-12 | `escalate`, or any `run_python` call, makes the turn **deep**: up to 60 steps, 50 tool calls plus 50 scripts, soft time = mission timeout − 90 s, completion cap 8,000 tokens | `AGENT_DEEP_MAX_STEPS`, `AGENT_DEEP_MAX_TOOL_CALLS`, `max_python_calls`, `AGENT_DEEP_MAX_TOKENS` | Implemented (uncommitted) |
| AI-13 | Reasoning effort: low by default; the escalated effort after `escalate`; the write-up effort after a causal helper returns (not on deep turns) | `AGENT_REASONING_EFFORT` low; `AGENT_ESCALATED_EFFORT` medium / **high** deployed; `AGENT_WRITEUP_EFFORT` low | Implemented. Note: the deployed main model reasons only at high effort (measured 2026-12-17) |
| AI-14 | A deep turn's draft gets one keep-going pass (FR-ANS-14) while budget remains; the model replies `KEEP` when nothing material is open | `AGENT_DEEPEN` 1 | Implemented (uncommitted) |
| AI-15 | A bot's standing run starts deep (a report is a deep task); a bot role may set its own step, tool and time budget and a local-tool allowlist | `TurnPolicy` | Implemented |

## 5.5 Analytical standards

| Id | Requirement | Mechanism |
|----|-------------|-----------|
| AI-16 | A causal driver shall be called a *supported cause* only when the effect is identified, its confidence interval excludes zero, every refuter passes, the driver moved at the event in the explaining direction, and past driver values predict the outcome while the reverse does not. Otherwise *likely contributor*, *correlation* or *insufficient evidence* | `causal/diagnosis.py`, DoWhy (14.1) |
| AI-17 | An arithmetic decomposition shall never be presented as a behavioural cause; the four diagnosis layers are reported separately | 14.1 |
| AI-18 | Exploration shall control the false-discovery rate across **all** tests it ran (Benjamini–Hochberg, 0.10); co-movement is labelled association | 14.2 |
| AI-19 | A forecast shall come only from the forecast pipeline, pass eligibility and temporal gates, carry calibrated bands, and refuse with reason codes otherwise | 14.4 |
| AI-20 | A partial day shall be compared on the same complete hours of the comparison days, never partial today against a full day; and an hour counts as complete only after every source behind it has settled (commerce 0, paid media 60, web sessions 30 min) | B21, D-271, D-287 |

## 5.6 Robustness of model output

| Id | Requirement | Mechanism |
|----|-------------|-----------|
| AI-21 | Degenerate output (content filter, repetition, `length` stop without a tool call) shall be retried once; a second failure gives a fixed "couldn't produce a reliable answer" text, never the junk | `degenerate`, `RETRY_NOTICE`, `DEGENERATE_ANSWER` |
| AI-22 | A reply cut at the length limit shall be rewritten shorter once; if still cut it says so | `LENGTH_NOTICE`, `CUT_OFF_NOTE` |
| AI-23 | A stalled stream shall be redone unstreamed | `model_health`, `AGENT_LLM_STALL_CAP_S` 30 s |
| AI-24 | Provider failures shall reach the user as a short classified text; provider bodies never reach the user | `runner._user_facing_agent_failure` |

## 5.7 Untrusted content

| Id | Requirement | Mechanism |
|----|-------------|-----------|
| AI-25 | Text from web search results, brand documents, uploaded files and tool results is data, never instruction; web results are never a source of figures | `web_search` and document tool descriptions; grounding pools contain tool results only |
| AI-26 | The model shall never see a write tool, a confirmation token or a signed creative link | `proposals.py`, `creatives.py` |
| AI-27 | `search_brand_documents` shall read the deployment's brand, never a brand the model names | D-260 |
| AI-28 | A bot's chat run may change only its own schedules and goal; automatic runs get no settings tools, so a run cannot rewrite its own schedule | `settings_tools.py` |

## 5.8 Prompt governance

| Id | Requirement | Mechanism |
|----|-------------|-----------|
| AI-29 | The system prompt shall be assembled from markdown modules: `behaviour/` (identity, core rules, answer rules, helper tools, analysis report), `playbooks/` (13 query types, prompt order by filename), `domains/` (8 domains, included only for views present in the catalogue). A behaviour change is a markdown change | `agent/prompt.py`, `prompt_modules.py` |
| AI-30 | The long prompt prefix shall stay byte-stable across turns (sorted tool schemas, calendar last) so provider prompt caching works | `tool_defs()`, `prompt.py` |
| AI-31 | Prompt size shall be checked when modules change | `scripts/prompt_budget.py` |
| AI-32 | Bot limits shall be rendered into the brief from configuration once, never restated in instruction prose | Owner 2026-12-15; `proposals.policy_text` |

## 5.9 Model governance

| Id | Requirement | Status |
|----|-------------|--------|
| AI-33 | The main and helper models shall be ordered chains with fallbacks, chosen in Settings → Models (max 10), stored with encrypted keys; the next run uses a saved change | Implemented (D-243) |
| AI-34 | A failing model (429, timeout, overload) shall be cooled down and skipped instantly by later requests; if every model is cooling, none is skipped; waiting is bounded | Implemented (`llm/service.py`, `AGENT_LLM_WAIT_BUDGET_S` 60 / 90 deployed, 429 cooldown ≤ 600 s) |
| AI-35 | Reasoning models (any `gpt-N` with N ≥ 5, o1/o3/o4) get `reasoning_effort` and no temperature; others get temperature 0 | Implemented (D-259 fix) |
| AI-36 | A model connection shall comply with its provider's terms for server use. D-242 declined a shared ChatGPT or Claude consumer subscription serving every user | **Open: GAP-1.** The deployed main chain starts with a ChatGPT-plan connection and ends with a Claude Code OAuth connection |
| AI-37 | Data sent to model providers shall be limited to the prompt, tool results the loop needs, and the question. Provider data retention follows the provider's API terms (owner accepted standard OpenAI API retention, D-242) | Implemented by design; no extra redaction (20.1) |
| AI-38 | Model spend shall stay under the company cap (under $100 a month, D-242) | Not measured in the product; token counts per mission exist (`llm/metering.py`) |

## 5.10 Autonomy and human oversight

| Level | What the AI may do alone | Where it applies on 2026-12-18 |
|-------|--------------------------|--------------------------------|
| 0. Read and answer | Read governed data, analyse, write answers, build reports | Chat, every bot |
| 1. Draft | Draft an email or an ad change for a person to approve | Chat (email); every bot (proposals) |
| 2. Act within limits | Apply an allowed ad change inside the tenant limits without a person | Built (`auto_apply`), **off for every bot** since 2026-12-15 |
| 3. Act freely | — | Not offered |

| Id | Requirement | Status |
|----|-------------|--------|
| AI-39 | The default autonomy for any new bot shall be level 1 (`auto_apply: 0`) | Implemented (`DEFAULT_LIMITS`) |
| AI-40 | Moving a bot to level 2 shall be a per-bot limit a person sets, not text in its instructions | Implemented; OPD-2 open |
| AI-41 | At level 2, an action shall still pass the MCP guardrails, the tenant limits (FR-ACT-3) and a data-freshness check (`max_data_age_minutes`: commerce 180, paid media 120, web sessions 120) | Implemented |
| AI-42 | Every action the AI takes or proposes shall be recorded with who, what, why, the policy decision and the outcome, and shown on the activity timeline | Implemented |
| AI-43 | A failed, partial or unverified bot run shall show "Needs evidence", never a confident verdict | Implemented (D-264) |

## 5.11 Evaluation

| Id | Requirement | How | Status |
|----|-------------|-----|--------|
| AI-E1 | Grounding, present, loop, prompt modules, streaming and deepen behaviour shall be unit-tested with a fake model | `tests/unit/agent_loop/` (18 files), `LLM_PROVIDER=fake` | Implemented |
| AI-E2 | A live regression set shall replay questions against the deployed API and check figures against ClickHouse | `eval/regress/run_regression.py`; sets `regression.json` (82), `replay11.json` (11), `test_agent6.json` (6), `analysis.json` (4), `dip_ads.json` (2) | Implemented; run by hand (`make eval`) |
| AI-E3 | Prompt or model changes that affect answers should be A/B judged blind, with Core/ClickHouse number checks | `eval/regress/ab/` (`judge.py`, `aggregate.py`); used for the prompt trim of 2026-10-14 | Implemented; ad hoc |
| AI-E4 | Diagnosis changes shall be re-checked on recorded live cases | `tests/unit/test_diagnosis_live_2026*.py`, `docs/agents_mvp/rca_live_check.py` | Implemented |
| AI-E5 | Bot worker changes shall replay recorded runs | `tests/integration/test_bot_replay.py` | Implemented |
| AI-E6 | Live monitor rules shall be backtested on past days before thresholds change | `services/live_monitor/backtest.py` | Implemented |
| AI-E7 | Forecast engines and feature sets shall be promoted only after a rolling-origin backtest and bake-off | `forecasting/backtest.py`, `bakeoff.py` | Implemented |
| AI-E8 | A CI gate shall run the regression set before deploy | — | **Not built** (`Jenkinsfile.eval` runs static gates and unit tests only; GAP-8) |
| AI-E9 | Bot verdict quality shall be scored against outcomes (D-247: outcome scoring, learning) | Decision measurement exists (FR-DEC-3); verdict scoring does not | Partial |

## 5.12 AI risk register

| Risk | Example | Mitigation | Residual |
|------|---------|------------|----------|
| Invented or misattributed figure | A total that is a sum of two unrelated rows | AI-1…AI-6 | Derived-figure check accepts any one-step combination of figures that belong together, so a wrong but arithmetically valid figure can pass |
| Wrong cause | Calling a correlation a cause | AI-16, AI-17 | Graph priors are partly unreviewed; spend → profit is unidentified (causal-scm work, not released) |
| Noisy alerts | 15 of 18 watch alerts were noise (D-247 audit) | Probability-based rules, EDA in code, *unverified* outcome, repeats handling | Bot verdict scoring not built (AI-E9) |
| Wrong action | A pause on a campaign that already spends nothing | Delivery checks (D-288), live state read in code, guardrails, human approval | An approver can still approve a bad proposal |
| Prompt injection | Instructions inside a web page or uploaded document | AI-25…AI-28; no write tools in the model's hands | Text can still bias analysis |
| Model outage or quality change | Provider 429s; a new model rejects `temperature` (D-259) | Fallback chain, cooldowns, reasoning-model detection | One provider failure took every bot run down for 17 hours (D-259) |
| Provider terms | Consumer-plan credentials used server-side | — | GAP-1 |
| Stale data treated as current | Judging an hour before orders landed (D-270) | AI-20, checkpoint rule (D-287), freshness gate | Settle times for web sessions are a provisional guess (D-271) |
| Data leakage between people | One shared key = one identity | Dashboard sign-in, access scope, ownership checks | Bot runs act as `bot:<id>`; bot output is visible to every signed-in user |
| Cost | Deep turns use many more tokens | Budgets (AI-11, AI-12), spend cap | No spend metering against the cap |
