# 8. Traceability and acceptance

## 8.1 Traceability matrix

Requirement group → where it is built → what tests it. Paths under `tests/` and `office-ui/src/__tests__/`.

| Requirements | Modules | Tests | Status |
|--------------|---------|-------|--------|
| FR-CNV-1…5 | `api/conversations.py`, `conversations/*`, `recovery.py` | `contract/test_conversation_phase0.py`, `contract/test_conversation_phase1.py`, `unit/test_transactional_persistence.py`, `unit/test_conversation_recovery.py`, `unit/test_worker_dispatch_and_drain.py`, `unit/test_worker_wake.py`, `unit/test_request_id_cancel.py`, `integration/test_durable_backends_integration.py`; UI `conversationApi`, `runEvents`, `threadFollow` | Implemented |
| FR-CNV-6…9 | `api/phase7.py`, `api/conversations.py` | `unit/test_phase7_search_observability_hitl.py`, `contract/test_message_feedback.py`, `unit/test_query_enhance.py`, `api/test_query_enhance_api.py` | Implemented |
| FR-ANS-1, 3, 4, 5, 7, 8 | `agent/loop.py`, `agent/runner.py`, `agent/mcp_toolset.py`, `agent/answer_text.py`, `business_snapshot` | `unit/agent_loop/test_loop.py`, `test_streaming.py`, `test_dataset_tool.py`, `test_date_axis.py`, `test_evidence_period.py`, `test_present.py` (labels, digit grouping), `unit/test_scratchpad.py`, `unit/test_monitoring_api.py` (snapshot) | Implemented |
| FR-ANS-2, DR-CON-1 | `services/catalogue_bootstrap.py`, `scripts/lint_semantic_literals.py` | `unit/test_semantic_literals.py`, `unit/test_catalogue_bootstrap.py`, `unit/test_catalogue_snapshot.py`, `unit/test_metric_registry_catalogue.py` | Implemented |
| FR-ANS-6, AI-1…5 | `agent/grounding.py`, `agent/loop.py` | `unit/agent_loop/test_grounding.py`, `test_audit_fixes.py`, `test_central_agent_gaps.py`, `unit/test_revision_loop_fixes.py` | Implemented |
| FR-ANS-9, AI-16, AI-17 | `toolsets/diagnosis.py`, `causal/*` | `unit/test_diagnosis_engine.py`, `test_diagnosis_tool.py`, `test_diagnosis_levers.py`, `test_diagnosis_idle_days.py`, `test_diagnosis_live_20261008.py`, `test_diagnosis_live_20261126.py`, `test_time_series_effect.py`, `test_estimate_pool.py`, `unit/causal/test_graph_chart.py` | Implemented |
| FR-ANS-10 | `toolsets/composition.py` | `unit/test_composition_leaf_fallback.py` | Implemented |
| FR-ANS-11, AI-19 | `toolsets/forecasting.py`, `forecasting/*` | `unit/forecasting/*` (11 files), `unit/toolsets/test_forecasting_tool.py`, `unit/test_forecast_plain_numbers.py` | Implemented |
| FR-ANS-12, AI-4, NFR-SEC-5 | `toolsets/sandbox.py`, `sandbox_child.py` | `unit/test_sandbox_toolset.py` | Implemented (uncommitted changes) |
| FR-ANS-13, 14, AI-12…15 | `agent/loop.py`, `agent/model.py` | `unit/agent_loop/test_deepen.py`, `unit/test_reasoning_model_names.py`, `unit/bots_tests/test_turn_policy.py` | Implemented (uncommitted) |
| FR-ANS-15 | `exploration/*` | `unit/test_exploration_engine.py`, `unit/test_exploration_tool.py` | Implemented |
| FR-ANS-16 | `toolsets/entity_audit.py` | `unit/test_entity_audit.py` | Implemented |
| FR-ANS-20, AI-10, NFR-SEC-3 | `api/access_scope.py` | `unit/test_dashboard_auth.py` | Implemented (uncommitted) |
| FR-VIS-1…4 | `agent/present.py`, `agent/auto_chart.py`, `analytics/*` | `unit/agent_loop/test_present.py`, `test_auto_chart.py`, `unit/test_visualization.py`; UI `chartRenderer`, `messageParts`, `kpiDelta` | Implemented |
| FR-RPT-1…3 | `agent/report_tools.py` | `unit/agent_loop/test_report_tools.py` | Implemented |
| FR-MEM-1…3 | `conversations/memory*`, `api/conversations.py` | `unit/test_phase6_memory_context.py` | Implemented |
| FR-MEM-4, FR-ATT-4 | `services/bots/hindsight.py`, `api/bots.py` knowledge routes | `unit/bots_tests/test_memory.py`, `test_d260_knowledge.py` | Implemented |
| FR-ATT-1, 2 | `api/conversations.py`, `conversations/blobs.py` | `unit/test_phase5_attachments_provenance.py`, `unit/test_minio_blob_store.py`, `integration/test_minio_blob_store_integration.py`, `unit/test_agent_file_attachments.py` | Implemented |
| FR-EML-1…6 | `agent/email_tools.py`, `mail/*` | `unit/test_session_email_*.py` (10 files), `unit/agent_loop/test_session_email_flow.py`; UI `emailPreviewCard` | Implemented |
| FR-VOI-1…5 | `voice/*` | `api/test_voice_token.py`, `unit/test_voice_*.py` (5 files); UI `voice`, `voiceOrb`, `wakeWord` | Implemented |
| FR-MON-1…3 | `services/domain_health/*`, `services/business_state/*` | `unit/test_domain_health*.py`, `unit/test_business_state_*.py`, `unit/test_monitoring_api.py`, `test_monitoring_config.py` | Implemented |
| FR-MON-4…6 | `services/monitoring/*` | `unit/test_monitoring_evaluate.py`, `unit/test_monitoring_runner.py` | Implemented |
| FR-MON-7…13 | `services/live_monitor/*`, `api/notifications.py`, `api/live_config.py` | `unit/live_monitor_tests/*` (7 files); UI `notifications` | Implemented |
| FR-BOT-1…6, 10, 12 | `services/bots/store.py`, `schedule.py`, `worker.py`, `api/bots.py` | `unit/bots_tests/test_bots_logic.py`, `test_settings.py`, `test_run_now_schedule.py`; UI `bots`, `botSettings`, `schedules` | Implemented |
| FR-BOT-7, 8 | `services/bots/report.py` | `unit/bots_tests/test_report.py` | Implemented |
| FR-BOT-16 | `services/bots/repeats.py` | `unit/bots_tests/test_repeats.py` | Implemented (uncommitted) |
| FR-BOT-9 | `services/bots/finding_handoff.py` | `unit/bots_tests/test_finding_handoff.py` | Implemented |
| FR-BOT-11 | `services/bots/settings_tools.py` | `unit/bots_tests/test_settings.py`, `test_d260_knowledge.py` | Implemented |
| FR-BOT-13 | `services/eda.py` | `unit/bots_tests/test_eda.py` | Implemented |
| FR-BOT-14, 15 | `services/bots/contexts.py`, `pilot_state.py` | `unit/bots_tests/test_contexts.py`, `test_campaign_pilot.py`, `test_pilot_state.py`, `integration/test_bot_scope.py`, `integration/test_bot_replay.py` | Implemented |
| FR-BOT-17 | `services/bots/worker.py` | `unit/bots_tests/test_llm_requeue.py` | Implemented |
| FR-BOT-18, 19 | `services/bots/delivery.py` | `unit/bots_tests/test_delivery.py` | Implemented |
| FR-ACT-1…3, 5…7, 9, 13 | `services/bots/proposals.py`, `api/bots.py` | `unit/bots_tests/test_proposals.py`, `unit/live_monitor_tests/test_approve.py`; UI `pendingChanges` | Implemented |
| FR-ACT-4 | `api/bots.py::_acting_approver`, `proposals.check_approver` | `test_proposals.py` covers `ADS_APPROVERS`; **no test** for the signed-in permission check | Implemented (uncommitted) |
| FR-ACT-10…12 | `services/creatives.py` | `unit/test_creatives.py` | Implemented |
| FR-DEC-1…6 | `services/bots/decisions.py` | `unit/bots_tests/test_decisions.py`, `integration/test_bot_decisions_reject.py`; UI `decisions` | Implemented |
| FR-DEC-7, 8 | `services/bots/live_state.py`, `tracking.py` | `unit/bots_tests/test_live_state.py`, `unit/test_bot_tracking.py` | Implemented |
| FR-MKT-1, 2 | `services/bots/day_forecast.py`, `plan.py`, UI `TodayView` | `unit/bots_tests/test_day_forecast.py`, `unit/test_bot_plan.py`; UI `ops` | Implemented |
| FR-MKT-3 | `services/bots/peer_meter.py` | `unit/bots_tests/test_peer_meter.py`, `integration/test_bot_meter_settings.py`; UI `meter` | Implemented |
| FR-MKT-4 | `services/bots/today_settings.py` | `unit/bots_tests/test_today_settings.py` | Implemented (uncommitted) |
| FR-MKT-5 | `services/bots/hot_*` | `unit/bots_tests/test_hot_api.py`, `test_hot_attribution.py`, `test_hot_refresher.py`, `test_hot_store.py` | Implemented |
| FR-MKT-6 | UI `AppFrame`, `routing` | UI `routing`, `shellStore` | Implemented |
| FR-PLN-1…3 | `services/planning/*` | `unit/test_planning_a06.py`, `unit/test_planning_solver.py`, `integration/test_planning_store.py`; UI `planPanel` | Implemented |
| FR-ADM-1…4, AI-33…35 | `llm/*`, `api/model_settings.py` | `unit/test_models_service.py`, `test_llm_service.py`, `test_llm_gateway.py`, `test_circuit_breaker.py`, `test_model_health.py`, `test_subscription_models.py`, `test_llm_direct_providers.py`; UI `modelSettings` | Implemented |
| FR-ADM-5…7 | `api/dashboard_auth.py`, `api/security.py` | `unit/test_dashboard_auth.py`, `unit/test_api_security_ready.py`; UI `login` | Implemented (uncommitted) |
| NFR-CAP-4, NFR-PRIV-3 | `persistence/retention.py` | `integration/test_retention_postgres.py` | Implemented (uncommitted) |
| NFR-UX-3 | office-ui | UI `phase7Accessibility` | Implemented |

Requirements with no test of their own: FR-CNV-10 (Office missions: `api/test_office_gateway.py` covers the gateway), FR-ANS-17 (web search), FR-ANS-18/19 (document and finding tools, covered indirectly by `test_d260_knowledge.py`), FR-ACT-8 (not built), FR-MKT-7 (one basis on every page; checked by review, B29).

## 8.2 Acceptance criteria for the critical requirements

| Requirement | Given | When | Then |
|-------------|-------|------|------|
| FR-ANS-6 / AI-3 | An answer quotes a figure that is in no tool result and is not one step from them | The turn ends | One correction pass runs naming that figure; if it still fails, the answer ends with "⚠ Not verified against the data: …" and the run is `partial` with `UNVERIFIED_FIGURES` |
| AI-2 | Campaign A's spend is quoted on campaign B's line | Grounding runs | The figure is `misbound` and goes to the correction pass |
| FR-CNV-4 | A run is working | The user cancels | The run is `CANCELLED`, the placeholder reads "Run cancelled.", and no further model request is made |
| NFR-REL-2 | A worker dies mid-run | Its lease (60 s) expires | Another claim retries the attempt (up to 3 attempts); a late write from the dead worker is refused by the version check |
| FR-EML-2 | A draft v2 is shown | The user approves v1, or another user approves v2 | Both are refused; only the owner approving v2 sends, and it is handed to Graph once |
| FR-ACT-2 / 3 | A bot proposes a 25 % budget cut | It calls `propose_ad_change` | The proposal is refused with the 20 % limit in the reason; nothing reaches Meta |
| FR-ACT-7 / AI-39 | A bot with `auto_apply: 0` files an allowed change | The run ends | The change waits in Decide and in the bot inbox; nothing is applied until a person approves |
| FR-ACT-4 | Dashboard sign-in is on and a person without ads permission clicks Approve | The route runs | 403-class error "You don't have permission to approve"; no call to MCP |
| FR-ACT-6 | An approved change returns success from Meta, but the read-back shows the old budget | Approval completes | The change is not marked done |
| FR-DEC-4 | A budget cut was taken 24 h ago; orders since are clearly below the same hours over the 7 days before | The 24 h checkpoint runs | The verdict is "Not working" |
| FR-BOT-4 | A cron trigger and a signal fire while a run is queued for the same bot | The scheduler ticks | One run executes; its `merged` list names both triggers |
| FR-BOT-18 | A scheduled run fails | Delivery runs | It is not emailed; the Notification Center row says "Run failed; not emailed" |
| FR-BOT-16 | The 10:45 brief recommends the same unapplied pause as the 09:45 brief, and the campaign spends nothing | The run ends | The pause is dropped (idle campaign) or marked "still waiting since 09:45"; the outcome is not `action_needed` for it |
| AI-20 / DR-DQ-3 | It is 17:05 and paid-media data for 16:00–17:00 has not settled | The 17:00 checkpoint brief runs | It decides on the last complete hour and says the next update confirms |
| FR-MON-9 | An ad has 1 purchase on ₹300 | The CPA rule runs | The judgement uses the Gamma–Poisson probability against its ad set's rate, not the raw CPA |
| FR-ADM-6 | Sign-in is configured | A request carries only the old shared API key | 401 |
| NFR-CAP-4 | Evidence rows are 31 days old | The daily retention job runs | They are deleted; answers and findings that cite them remain |

## 8.3 The bots first acceptance test (BOTS.md §A), status

| Step | Expected | Status 2026-12-18 |
|------|----------|-------------------|
| 1 | Monitoring disconnected → cron starts the bot; the timeline shows the schedule as trigger | Met (cron triggers, activity timeline) |
| 2 | Delayed alert → bot checks live state; if cleared, records why it skipped | Met (watch and signal runs re-read live data; `cleared` outcome) |
| 3 | Cron and alert want the same pause → one effective change; both runs traceable | Met (run merge, one proposal per campaign per day, decision ledger) |
| 4 | Budget change on another account → MCP denies before the provider; denial on the timeline | Partly met: MCP `validate_only` refuses before filing; per-bot MCP keys and fine scopes (B6, D-239) are not in production |

## 8.4 Definition of done

Updated from `docs/27_DEFINITION_OF_DONE.md` with the house rules in force since then. A change is done when:

1. Input and output schemas are versioned (contracts, migrations, typed run results).
2. The capability is a registered tool, or covered by a test.
3. Tool and data permissions are explicit (allow-lists, scopes, limits in config).
4. Unit and contract tests exist and pass (`make test`, `make office-ui-test`); lint, type check and the semantic-literal lint pass.
5. Observability fields are emitted (activity events, stats, bot activity).
6. Failure and timeout behaviour is defined (tool errors as results, requeue rules).
7. A replay or live check exists for behaviour changes (regression subset, bot replay, live-monitor backtest, diagnosis live cases).
8. Claim and evidence rules hold (grounding passes or limitations are stated).
9. A rollback exists: a `rollback-<date>-<name>` image tag and, for behaviour, a switch in config.
10. The change is committed, and the deployed image matches the commit (GAP-7).
11. The owner approved any change to autonomy, recipients, ad scope or limits.
12. This documentation is regenerated (1.5) and the affected requirement rows are updated.

## 8.5 How to verify

```bash
cd /opt/seleric/Seleric_Agent
make lint typecheck test validate office-ui-test     # static gates and unit tests
SELERIC_TEST_DATABASE_URL=postgresql+psycopg://… uv run pytest tests/integration   # needs Postgres, MinIO, Redis
uv run python eval/regress/run_regression.py eval/regress/regression.json eval/regress/results/<dir> 1   # live, needs the stack
uv run python -m seleric_swarm.services.live_monitor.runner --once --dry-run       # monitor without writes
docker exec seleric_agent-recovery-1 grep -c <symbol> /app/.venv/lib/python3.12/site-packages/seleric_swarm/<file>  # code actually deployed
```

## 8.6 Open gaps

| Id | Gap | Affects | Needs |
|----|-----|---------|-------|
| GAP-1 | The deployed main model chain starts with a **ChatGPT-plan** connection (`gpt-6.2-astra`) and ends with a **Claude Code OAuth** connection (`haiku`); the helper chain starts with `gpt-6.2-sol` on the ChatGPT plan. D-242 declined serving the server from a consumer subscription because OpenAI's and Anthropic's terms forbid it | AI-36 | Owner decision (OPD-4); a provider API key ahead in the chain |
| GAP-2 | D-274 permission modes and allow/ask/deny rules were not built; the per-bot `auto_apply` limit stands in | FR-ACT-8 | Decide whether to build or retire D-274 |
| GAP-3 | Bot verdicts are not scored against outcomes; D-247 asked for outcome scoring and learning | AI-E9, G-5 | Design |
| GAP-4 | No alert covers the API, `recovery`, `bots-cron`, `live-monitor-cron` or `hot-refresher`; cron containers have no healthcheck | NFR-OBS-6, NFR-REL-10 | Prometheus rules or healthchecks |
| GAP-5 | API rate limiting is built but off | NFR-SEC-9 | Turn on with a per-person key |
| GAP-6 | Uploaded data files never reach the Python sandbox; computed results cannot be charted, tabled or exported; bot context blocks are prompt text, not evidence (`docs/audits/HARDCODED_ANALYSIS_2026-12-17.md`; workspace and call-count items of that audit are fixed) | FR-ATT-3 | Build |
| GAP-7 | Deployed code differs from git: several deploys are overlays of uncommitted work (1.3) | NFR-OPS-5 | Commit, then rebuild from a clean tree |
| GAP-8 | The regression set is not a CI gate; `Jenkinsfile.eval` runs static gates and unit tests only | AI-E8 | A stage against a staging stack |
| GAP-9 | *Closed 2026-12-18.* Creating a Campaign Pilot with a scope through the API: the live `api` container now carries `CreateBot.scope` | FR-BOT-15 | — |
| GAP-10 | A stop-rule pause that expired unapproved is not re-filed while its finding stays open (the signal fires only on `to_state='open'`) | FR-ACT-13 | Fix in the signal trigger |
| GAP-11 | `config/domain_health_profiles.yaml` carries 17 `direction_bad` overrides waiting for the Core catalogue to ship them (Core branch `catalogue-direction-bad`) | DR-CON-1 | Core deploy, then remove the overrides |
| GAP-12 | Brand `"20"` is a default in `api/bots.py` routes, `hot_config.py` and `day_forecast.DEFAULT_BRAND` | NFR-CAP-6 | Read the brand from the principal or config |
| GAP-13 | No backup job for Postgres, MinIO or the data volumes is defined in this repository | NFR-REL-11 | Ops decision |
| GAP-14 | Model spend is not metered against the company cap | AI-38, NFR-COST-1 | Sum `llm/metering.py` usage per day |
| GAP-15 | Bots, their runs and their inbox are visible to every signed-in person; there is no per-bot access | NFR-SEC-2 | Decide whether bots are team-wide by design |
| GAP-16 | Google Ads actions and E-commerce / Funnel bot actions do not exist | 3.6 | Action inventories (OPD-6) |
| GAP-17 | `docs/OPEN_ISSUES.md` is stale and no longer the issue register; this table is | — | Retire or refresh it |
| GAP-18 | No bot has a signal trigger since the Marketing bot was deleted, so live-monitor findings get no cause or recommendation | FR-BOT-9 | Owner: create a Marketing bot or add a signal trigger |
