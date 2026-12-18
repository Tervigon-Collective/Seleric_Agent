# 2. Product overview

## 2.1 The product in one sentence

Seleric Agent is an AI business analyst for a D2C brand: ask it about the business in plain words and it answers with the brand's own governed numbers, says why they moved and what to do. It also runs standing jobs that watch the ad accounts, write the daily and hourly briefs, and propose the budget changes a person then approves.

## 2.2 The problem it solves

A brand's numbers live in many systems: Shopify orders and returns, Meta and Google Ads, web analytics, the P&L, inventory. The Seleric data platform (Mage AI, Iceberg, ClickHouse, Cube) already reconciles them into one semantic layer. The people who need the answers still face three problems:

1. **Getting a number takes an analyst.** "What was net profit by channel last week, and why is it down?" needs someone who knows which metric, which date basis (order date or event date), which filters, and how to read the result.
2. **General-purpose chat assistants make numbers up.** A language model writes fluent figures whether or not data supports them. For money decisions that is worse than no answer.
3. **Marketing moves hourly; reporting moves daily.** Spend runs all day. A campaign that stopped converting at 11:00 costs money until someone notices, decides and changes the budget in Ads Manager.

Seleric Agent answers from the governed layer only, checks every figure in code before the answer leaves, and runs the watch, decide and act loop on live ad data. A person stays in charge of every change.

## 2.3 Who uses it

| Persona | Typical need | Main surfaces |
|---------|--------------|---------------|
| **Founder / business owner** | "How's the business?", profit, what to do this week | Chat, Today, email briefs |
| **Performance marketer** (main daily user, D-275) | Which campaigns make money, what to cut or scale now, did yesterday's change work | Today, Campaigns, Bots, chat, hourly briefs |
| **E-commerce / operations lead** | Orders, returns, RTO, stock and funnel questions | Chat, Today |
| **Finance** | P&L lines, contribution, reconciliations | Chat, PDF and Excel reports, email |
| **Data team** (occasional) | Set up bots, schedules, monitoring rules, models | Bots settings, Schedules, Live data, Settings → Models, admin diagnostics |
| **Approver** (named person in `ADS_APPROVERS` or signed in) | Approve or reject a proposed ad change | Today (Decide), Bots inbox, email links |
| **Report reader** | Reads the brief without opening the app | Email with PDF |

## 2.4 Surfaces

| Surface | What it is | Where |
|---------|-----------|-------|
| **Chat** (Seleric Office conversation) | Threads with streamed answers, KPI cards, tables, charts, causal graphs, approval cards, attachments, feedback, search | Office UI `/ui`, `POST /v1/threads/{id}/messages` |
| **Today** | The team's home (D-275): on-track bar with the day forecast and pace, critical alerts, decisions waiting for approval, campaign meter summary | Office UI Marketing → Today |
| **Campaigns** | Every Meta campaign with its Bad / Average / Good meter (profit per rupee spent), latest decision, launch form | Marketing → Campaigns |
| **Bots** | Bot cards, each bot's inbox of runs (verdict, checks, movers, decisions), chat with the bot, settings (goal, skills, knowledge, schedules, limits) and an activity timeline | Marketing → Bots |
| **Schedules** | Every bot schedule in one list; trusted email contacts | Marketing → Schedules |
| **Live data** | Real-time reconciliation of Meta spend, Shopify orders and attribution per campaign | Marketing → Live data |
| **Notification center** | Live monitor status, open findings with narration, one-click actions, recent bot reports | Office UI |
| **Office** | Mission board, timeline and inspector for past runs | Office UI Office |
| **Voice** | Talk to the agent; it speaks answers and can approve a shown email draft | LiveKit room via `POST /v1/voice/token` |
| **Email and PDF** | Approved emails (minutes of meeting, ad hoc), bot briefs with the four-page PDF, Excel attachments | Microsoft Graph |
| **API** | Every capability over HTTP | Chapter 17 |

## 2.5 What it can do

| Capability | What the user gets | Chapter |
|------------|--------------------|---------|
| Answer a business question | A short answer with the right visual, every figure traced to a tool result | 13.6–13.8 |
| Explain a change ("why did orders drop?") | Is the change real; which accounting lines moved; which segments; which upstream drivers, each labelled *supported cause*, *likely contributor*, *correlation* or *insufficient evidence* | 14.1 |
| Find what is worth knowing | Statistically tested insights (false-discovery controlled), each with a follow-up | 14.2 |
| Break down P&L | Waterfalls and bridges that reconcile on one basis | 14.3 |
| Forecast | Daily forecasts with P10–P90 bands, or a refusal with reason codes | 14.4 |
| Analyse in Python | Up to 50 sandboxed scripts per deep turn over the fetched rows, with a per-thread workspace | 13.5 |
| Report and send | PDF and Excel reports; email drafts sent only after approval | 13.12, 15.8 |
| Watch the business | Hourly domain-health snapshots, target bands, a five-minute live ads monitor with 21 rules | 14.5–14.7 |
| Run bots | Scheduled, signal, watch, webhook and chat runs with their own goal, skills, knowledge and limits | 15 |
| Propose and track ad changes | Budget, pause, resume, launch proposals validated against the MCP guardrails; a named person approves; outcome measured at 3, 24 and 72 hours | 15.5–15.7 |
| Plan | A shadow business planner that proposes but cannot apply | 14.8 |
| Remember | Consent-gated memories; bot learnings and brand documents in Hindsight | 11.6, 15.9 |

## 2.6 How it earns trust

The product's design is about not being believed blindly:

1. **Numbers come from tools, never from the model.** The loop can read only governed read tools. A figure in the answer must match a tool result, or follow from tool results by one arithmetic step. A figure the model computed itself must go through `run_python` (AI-1 … AI-4).
2. **Checked in code, then corrected once, then flagged.** The check is deterministic code, not a second model. One corrective pass names the exact failures. Whatever still fails ships with "Not verified against the data" (AI-3).
3. **Causal claims are graded.** Diagnosis reports arithmetic decomposition, localisation and drivers separately. A driver is a *supported cause* only when its effect is identified, its interval excludes zero, every refuter passes and time order fits (14.1).
4. **The visual follows the data, not the prose.** Code picks KPI cards, a table or a chart from the shape of the result (13.8).
5. **Every step is visible.** Activity events stream to the UI while a run works; bots keep a per-run activity timeline; traces go to Langfuse (6.5).
6. **People approve changes.** No ad change applies without a named person unless that bot's `auto_apply` limit is switched on. On 2026-12-18 it is off for every bot (AI-39, AI-40).

## 2.7 What it will not do

- Hold business data or definitions. Metrics, dimensions and views come from the Core catalogue at run time, and code may not name them (`scripts/lint_semantic_literals.py`).
- Query ClickHouse or Cube directly for answers. The only exceptions are the hot-path refresher and live attribution reads for the Today page (15.10), and those never feed a chat answer.
- Send email, or change an ad, without a person approving that exact content (or, for ads, a bot whose `auto_apply` limit a person switched on).
- Treat web search results or document text as a source of figures or as instructions (AI-25).
- Answer with figures outside the signed-in person's Dashboard permissions when Dashboard sign-in is on (`api/access_scope.py`).

## 2.8 State on 2026-12-18

| Item | Deployed state |
|------|----------------|
| Chat runs | 1,385 runs in total (1,372 completed, 10 cancelled, 3 failed); 2,135 threads |
| Bots | One bot live: **Campaign Execution** (daily 09:00 plan and hourly brief, email with PDF). Templates available: Blank, Marketing, Campaign Execution, Campaign Pilot. 276 bot runs in total; last 30 days: 205 completed *action needed*, 12 *no action*, 5 *unverified*, 2 completed without an outcome, 3 partial, 49 failed |
| Ad actions | `ADS_ACTIONS_ENABLED=true`. Every bot has `auto_apply: 0`, so every change waits for a person |
| Main model chain (Settings → Models) | ChatGPT plan `gpt-6.2-astra` → Azure `gpt-5-mini` (thinking medium) → Azure `gpt-4o-code` → Claude `haiku` (Claude Code OAuth connection). Helper: `gpt-6.2-sol` → Azure Llama-4-Maverick → Azure `gpt-5-mini` |
| Effort | Low by default, high after `escalate` (`AGENT_ESCALATED_EFFORT=high`, 2026-12-18) |
| Sign-in | Dashboard login (`DASHBOARD_API_URL` set); the shared API key no longer authenticates when a login is configured |
| Voice | Enabled |
| Planner | Shadow planner on (`BUSINESS_PLANNER_ENABLED=true` in `monitoring-cron`); it records plans and applies nothing |
