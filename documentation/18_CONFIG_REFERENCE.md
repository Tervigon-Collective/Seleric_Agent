# 19. Configuration reference

## 19.1 Settings (generated)

Generated from `config/settings.py` (class `Settings`, pydantic-settings; values come from the environment or `.env`, case-insensitive) by `documentation/gen_reference.py`. A field `foo_bar` is read from the variable `FOO_BAR` unless an alias is shown.

<!-- gen:settings -->
| Setting | Type | Default |
|---|---|---|
| `app_env` | `str` | `'local'` |
| `log_level` | `str` | `'INFO'` |
| `persistence_backend` | `Literal['memory', 'postgres', 'file']` | `'memory'` |
| `persistence_path` | `str` | `'.data/persistence'` |
| `database_url` | `str` | `''` |
| `cancellation_backend` | `Literal['memory', 'redis']` | `'memory'` |
| `event_notifier_backend` | `Literal['auto', 'memory', 'redis']` | `'auto'` |
| `redis_url` | `str` | `''` |
| `run_worker_id` | `str` | `''` |
| `run_lease_s` | `float` | `60.0` |
| `run_heartbeat_s` | `float` | `15.0` |
| `run_max_attempts` | `int` | `3` |
| `run_max_concurrency` | `int` | `4` |
| `run_retry_delay_s` | `float` | `5.0` |
| `run_retry_jitter_s` | `float` | `1.0` |
| `run_drain_timeout_s` | `float` | `480.0` |
| `shutdown_timeout_s` | `float` | `10.0` |
| `blob_backend` | `Literal['local', 'minio']` | `'local'` |
| `blob_local_path` | `str` | `'.data/attachments'` |
| `attachment_max_size_bytes` | `int` | `25 * 1024 * 1024` |
| `attachment_allowed_mime_types` | `str` | `'application/json,application/pdf,text/csv,text/plain,image/jpeg,im…` |
| `minio_endpoint` | `str` | `''` |
| `minio_access_key` | `str` | `''` |
| `minio_secret_key` | `str` | `''` |
| `minio_bucket` | `str` | `'seleric-attachments'` |
| `minio_secure` | `bool` | `True` |
| `malware_scanner_backend` | `Literal['unavailable', 'clamav']` | `'unavailable'` |
| `clamav_host` | `str` | `''` |
| `clamav_port` | `int` | `3310` |
| `clamav_timeout_s` | `float` | `5.0` |
| `readiness_timeout_s` | `float` | `2.0` |
| `llm_provider` | `Literal['fake', 'azure_openai_compatible']` | `'azure_openai_compatible'` |
| `llm_timeout_s` | `float` | `30.0` |
| `llm_temperature` | `float` | `0.0` |
| `llm_max_tokens` | `int` | `1024` |
| `llm_max_retries` | `int` | `2` |
| `llm_fallback_model` | `str \| None` | `None` |
| `llm_fallback_models` | `str` | `''` |
| `llm_models` | `str` | `''` |
| `llm_helper_models` | `str` | `''` |
| `openai_api_key` (env AliasChoices('SELERIC_OPENAI_API_KEY')) | `str` | `''` |
| `openai_base_url` | `str` | `'https://api.openai.com/v1'` |
| `azure_openai_endpoint` | `str` | `''` |
| `azure_openai_api_key` | `str` | `''` |
| `azure_openai_model` | `str` | `''` |
| `azure_openai_models` | `str` | `''` |
| `azure_openai_model1` | `str` | `''` |
| `azure_openai_model2` | `str` | `''` |
| `azure_openai_fast_model` | `str` | `''` |
| `azure_openai_planner_model` | `str` | `''` |
| `azure_openai_planner_reasoning_effort` | `str` | `''` |
| `azure_openai_planner_diagnose_reasoning_effort` | `str` | `''` |
| `azure_openai_tool_model` | `str` | `''` |
| `azure_openai_tool_temperature` | `float \| None` | `None` |
| `azure_openai_answer_model` | `str` | `''` |
| `azure_openai_answer_reasoning_effort` | `str` | `''` |
| `azure_openai_answer_diagnosis_reasoning_effort` | `str` | `''` |
| `azure_openai_helper_model` | `str` | `''` |
| `azure_openai_api_version` | `str` | `'2024-05-01-preview'` |
| `azure_auth_style` | `Literal['openai_compatible', 'azure']` | `'openai_compatible'` |
| `azure_key_vault_url` | `str \| None` | `None` |
| `langfuse_tracing` | `bool` | `True` |
| `langfuse_public_key` | `str` | `''` |
| `langfuse_secret_key` | `str` | `''` |
| `langfuse_base_url` (env AliasChoices('langfuse_base_url', 'LANGFUSE_BASE_URL', 'LANGFUSE_HOST')) | `str` | `'https://cloud.langfuse.com'` |
| `langfuse_project_id` | `str` | `''` |
| `langfuse_otel_endpoint` | `str` | `''` |
| `langfuse_otel_headers` | `str` | `''` |
| `langsmith_tracing` | `bool` | `False` |
| `langsmith_api_key` | `str` | `''` |
| `langsmith_project` | `str` | `''` |
| `langsmith_workspace_id` | `str` | `''` |
| `langsmith_org` | `str` | `''` |
| `langsmith_endpoint` | `str` | `''` |
| `otel_enabled` | `bool` | `False` |
| `otel_service_name` | `str` | `'seleric-swarm'` |
| `otel_exporter_otlp_endpoint` | `str` | `''` |
| `otel_exporter_otlp_headers` | `str` | `''` |
| `otel_trace_sample_ratio` | `float` | `1.0` |
| `search_embedding_model` | `str` | `''` |
| `mcp_config_path` | `str` | `'config/mcp_servers.yaml'` |
| `seleric_mcp_url` | `str` | `''` |
| `azure_tenant_id` | `str` | `''` |
| `azure_client_id` | `str` | `''` |
| `azure_client_secret` | `str` | `''` |
| `email_sender` | `str` | `''` |
| `hindsight_api_url` | `str` | `'https://api.hindsight.vectorize.io'` |
| `hindsight_api_key` | `str` | `''` |
| `hindsight_bank_prefix` | `str` | `'seleric'` |
| `langsearch_api_key` | `str` | `''` |
| `email_contacts_path` | `str` | `'config/email_contacts.yaml'` |
| `email_allowed_domains` | `str` | `'seleric.ai'` |
| `seleric_mcp_token` | `str` | `''` |
| `chronos_base_url` | `str` | `''` |
| `qdrant_url` (env AliasChoices('qdrant_url', 'QDRANT_URL', 'QDRANT_ENDPOINT')) | `str` | `''` |
| `qdrant_api_key` | `str` | `''` |
| `qdrant_collection` | `str` | `'seleric_catalogue'` |
| `qdrant_embedding_model` | `str` | `'text-embedding-3-small'` |
| `catalogue_in_prompt` | `bool` | `False` |
| `a2a_public_base_url` | `str` | `''` |
| `api_host` | `str` | `''` |
| `api_port` | `int` | `0` |
| `a2a_transport` | `Literal['inprocess', 'http', 'hybrid']` | `'inprocess'` |
| `a2a_timeout_s` | `float` | `30.0` |
| `mission_timeout_s` | `float` | `600.0` |
| `value_resolve_timeout_s` | `float` | `15.0` |
| `max_llm_calls` | `int` | `6` |
| `max_tool_calls` | `int` | `300` |
| `mcp_call_timeout_s` | `float` | `15.0` |
| `max_semantic_searches` | `int` | `5` |
| `max_definition_lookups` | `int` | `8` |
| `agent_retries` | `int` | `2` |
| `completion_threshold` | `float` | `0.9` |
| `v3_agent_enabled` | `bool` | `True` |
| `semantic_port_mode` (env AliasChoices('semantic_port_mode', 'SEMANTIC_PORT_MODE')) | `Literal['off', 'shadow', 'enforce']` | `'off'` |
| `default_brand_id` (env AliasChoices('default_brand_id', 'DEFAULT_BRAND_ID')) | `str` | `''` |
| `scope_dimension_ids` (env AliasChoices('scope_dimension_ids', 'SCOPE_DIMENSION_IDS')) | `str` | `''` |
| `workflow_version` | `str` | `'1.0.0'` |
| `api_key` (env AliasChoices('api_key', 'API_KEY', 'SELERIC_API_KEY')) | `str` | `''` |
| `dashboard_api_url` (env AliasChoices('dashboard_api_url', 'DASHBOARD_API_URL')) | `str` | `''` |
| `rate_limit_enabled` | `bool` | `False` |
| `rate_limit_per_minute` | `int` | `60` |
| `default_workspace_id` | `str` | `'default'` |
| `default_user_id` | `str` | `'default'` |
| `trust_x_forwarded_for` | `bool` | `False` |
| `trust_identity_headers` | `bool` | `False` |
| `voice_enabled` | `bool` | `False` |
| `livekit_url` | `str` | `''` |
| `livekit_api_key` | `str` | `''` |
| `livekit_api_secret` | `str` | `''` |
| `voice_token_ttl_s` | `int` | `900` |
| `stt_provider` | `str` | `'fake'` |
| `voice_stt_language` | `str` | `'multi'` |
| `azure_speech_key` | `str` | `''` |
| `azure_speech_region` | `str` | `''` |
| `voice_stt_languages` | `str` | `'en-IN,hi-IN'` |
| `voice_llm_provider` | `str` | `''` |
| `tts_provider` | `str` | `'fake'` |
| `voice_llm_model` | `str` | `''` |
| `voice_llm_base_url` | `str` | `''` |
| `voice_llm_api_key` | `str` | `''` |
| `voice_tts_voice` | `str` | `''` |
| `voice_narration_enabled` | `bool` | `True` |
| `voice_narration_min_gap_s` | `float` | `4.0` |
| `voice_narration_idle_hold_s` | `float` | `20.0` |
| `voice_mission_timeout_s` | `float` | `600.0` |
| `voice_recording_enabled` | `bool` | `False` |
| `voice_summary_mode` | `Literal['deterministic', 'llm']` | `'deterministic'` |
| `seleric_api_url` (env AliasChoices('seleric_api_url', 'SELERIC_API_URL', 'SELERIC_API_BASE_URL')) | `str` | `'http://localhost:8000'` |
<!-- /gen:settings -->

## 19.2 Variables read directly with `os.getenv` (generated)

Variables read outside `Settings`, found by scanning `src/seleric_swarm` for `os.getenv`, `os.environ.get` and `os.environ[...]`. The default is the literal in the code; a value set in `.env` or the compose file wins. The limits that shape a turn are explained in 12.6 and in chapters 5 and 6.

<!-- gen:getenv -->
| Variable | Default in code | Read in |
|---|---|---|
| `ADS_ACTIONS_ENABLED` | `"false"` | `services/live_monitor/actions.py` |
| `ADS_APPROVERS` | `""` | `services/bots/proposals.py` |
| `AGENT_DEEPEN` | `"1"` | `agent/loop.py` |
| `AGENT_DEEP_MAX_STEPS` | `"60"` | `agent/loop.py` |
| `AGENT_DEEP_MAX_TOKENS` | `"8000"` | `agent/model.py` |
| `AGENT_DEEP_MAX_TOOL_CALLS` | `"50"` | `agent/loop.py` |
| `AGENT_ESCALATED_EFFORT` | `"medium"` | `agent/model.py` |
| `AGENT_LLM_429_COOLDOWN_MAX_S` | `"600"` | `llm/service.py` |
| `AGENT_LLM_REQUEST_CAP_S` | `"300"` | `agent/model_health.py` |
| `AGENT_LLM_STALL_CAP_S` | `"30"` | `agent/model_health.py` |
| `AGENT_LLM_TIMEOUT_S` | `"45"` | `agent/model.py` |
| `AGENT_LLM_WAIT_BUDGET_S` | `"60"` | `llm/service.py` |
| `AGENT_MAX_DATASET_EVIDENCE` | `"5000"` | `agent/mcp_toolset.py` |
| `AGENT_MAX_RESULT_CHARS` | `"14000"` | `agent/mcp_toolset.py` |
| `AGENT_MAX_ROWS` | `"60"` | `agent/mcp_toolset.py` |
| `AGENT_MAX_STEPS` | `"10"` | `agent/loop.py` |
| `AGENT_MAX_TOKENS` | `"2000"` | `agent/model.py` |
| `AGENT_MAX_TOOL_CALLS` | `"20"` | `agent/loop.py` |
| `AGENT_QUERY_ROW_LIMIT` | `"100000"` | `agent/mcp_toolset.py` |
| `AGENT_REASONING_BUDGET` | `"6000"` | `agent/model.py` |
| `AGENT_REASONING_EFFORT` | `"low"` | `agent/model.py` |
| `AGENT_STREAM_ANSWER` | `"1"` | `agent/loop.py` |
| `AGENT_TOOL_TIMEOUT_S` | `"45"` | `agent/mcp_toolset.py` |
| `AGENT_TURN_BUDGET_S` | `"150"` | `agent/loop.py` |
| `AGENT_VERIFY_NUMBERS` | `"1"` | `agent/loop.py` |
| `AGENT_WRITEUP_EFFORT` | `LOOP_ESCALATED_EFFORT` | `agent/model.py` |
| `API_HOST` | — | `main.py` |
| `API_PORT` | — | `main.py` |
| `ARTIFACT_RETENTION_DAYS` | `"30"` | `persistence/retention.py` |
| `BOTS_CONCURRENCY` | `"2"` | `services/bots/worker.py` |
| `BOTS_ENABLED` | `"true"` | `services/bots/worker.py` |
| `BOTS_TICK_S` | `"15"` | `services/bots/worker.py` |
| `BOTS_TURN_BUDGET_S` | `"480"` | `services/bots/worker.py` |
| `BUSINESS_PLANNER_ENABLED` | `""` | `services/planning/run.py` |
| `BUSINESS_STATE_MIN_INTERVAL_S` | `DEFAULT_MIN_INTERVAL_S` | `api/monitoring.py`, `services/domain_health/scheduler.py` |
| `BUSINESS_STATE_REFRESH_ENABLED` | `"1"` | `main.py` |
| `BUSINESS_STATE_REFRESH_INTERVAL_S` | `"3600"` | `main.py` |
| `COMPOSE_DATABASE_URL` | — | `forecasting/__main__.py`, `forecasting/score.py` |
| `CREATIVE_LINK_SECRET` | `""` | `services/creatives.py` |
| `CREATIVE_PUBLIC_BASE_URL` | `"https://agent.seleric.com"` | `services/creatives.py` |
| `DATABASE_URL` | — | `forecasting/__main__.py`, `forecasting/score.py` |
| `DIAGNOSIS_WORKERS` | `""` | `causal/estimate_pool.py` |
| `HOME` | — | `llm/claude_code.py` |
| `HOT_CH_TIMEOUT_S` | `"8"` | `services/bots/hot_attribution.py` |
| `HOT_SHOPIFY_WEBHOOK_SECRET` | — | `api/bots.py` |
| `HOT_SQLITE_DIR` | — | `services/bots/hot_store.py` |
| `LANGCHAIN_API_KEY` | — | `observability/tracing.py` |
| `LANGCHAIN_PROJECT` | — | `observability/tracing.py` |
| `LANGCHAIN_TRACING_V2` | — | `observability/tracing.py` |
| `LANGFUSE_BASE_URL` | — | `observability/tracing.py` |
| `LANGFUSE_HOST` | — | `observability/tracing.py` |
| `LANGFUSE_PROJECT_ID` | — | `observability/tracing.py` |
| `LANGFUSE_PUBLIC_KEY` | — | `observability/tracing.py` |
| `LANGFUSE_SECRET_KEY` | — | `observability/tracing.py` |
| `LANGSMITH_API_KEY` | — | `observability/tracing.py` |
| `LANGSMITH_ENDPOINT` | — | `observability/tracing.py` |
| `LANGSMITH_PROJECT` | — | `observability/tracing.py` |
| `LANGSMITH_TRACING` | — | `observability/tracing.py` |
| `LANGSMITH_WORKSPACE_ID` | — | `observability/tracing.py` |
| `LOG_LEVEL` | `"INFO"` | `services/bots/hot_refresher.py`, `services/bots/worker.py`, `services/live_monitor/runner.py` |
| `META_PAGE_ID` | `""` | `services/bots/proposals.py` |
| `META_PIXEL_ID` | `""` | `services/bots/proposals.py` |
| `MONITORING_PUSHGATEWAY_URL` | `"http://172.17.0.1:9091"` | `services/live_monitor/runner.py`, `services/monitoring/runner.py` |
| `PLANNING_OBJECTIVES_FILE` | — | `services/planning/records.py` |
| `PLAN_INPUT_OWNERS` | `""` | `services/planning/store.py` |
| `REPORT_PDF_SAVE_DIR` | `""` | `agent/report_tools.py` |
| `SELERIC_CH_HOST` | — | `services/bots/hot_attribution.py` |
| `SELERIC_CH_PASSWORD` | — | `services/bots/hot_attribution.py` |
| `SELERIC_CH_PORT` | — | `services/bots/hot_attribution.py` |
| `SELERIC_CH_USER` | — | `services/bots/hot_attribution.py` |
| `SELERIC_CUBE_ENV` | `str(_DEFAULT_CUBE_ENV` | `services/bots/hot_attribution.py` |
| `SELERIC_DOMAIN_HEALTH_DIR` | — | `llm/models_store.py` |
| `SELERIC_MCP_TIMEOUT` | `""` | `protocols/mcp/servers/seleric_remote.py` |
| `SELERIC_MCP_TOKEN` | `""` | `services/live_monitor/mcp.py`, `services/planning/records.py` |
| `SELERIC_MCP_URL` | `""` | `services/live_monitor/mcp.py`, `services/planning/records.py` |
| `SELERIC_MODELS_FILE` | — | `llm/models_store.py` |
| `SELERIC_MODELS_KEY` | `""` | `llm/models_store.py` |
| `SELERIC_REPORTS_DIR` | `""` | `paths.py` |
| `SELERIC_SANDBOX_ENABLED` | `"1"` | `toolsets/sandbox.py` |
| `SELERIC_SANDBOX_TIMEOUT_S` | `_DEFAULT_TIMEOUT_S` | `toolsets/sandbox.py` |
<!-- /gen:getenv -->

## 19.3 YAML configuration (`config/`)

| File | Read by | Content |
|------|---------|---------|
| `mcp_servers.yaml` | `protocols/mcp/gateway.py` | MCP servers: `seleric` (streamable HTTP, `SELERIC_MCP_URL`, `SELERIC_MCP_TOKEN`) |
| `scope.yaml` | `exploration/space.py` and scope resolution | Default brand `"20"`; scope dimension ids (`brand_id`, `brand`, `brand_name`) used when the catalogue snapshot declares none |
| `monitoring.yaml` | `services/domain_health/monitor_config.py`, `main.py` | Trust-gate rules (bulk-return and spend-collapse thresholds) and pooling window |
| `domain_health_profiles.yaml` | `catalogue_bootstrap.py`, `domain_health/resolver.py` | Per domain metric selection and thresholds shipped as defaults; user overrides are stored beside the snapshots |
| `business_state_profiles.yaml` | `business_state/features.py`, `profiles.py` | Feature strategies |
| `forecast_policies.yaml`, `forecast_features.yaml` | `forecasting/policies.py`, `features.py` | Eligibility and feature bundles |
| `prediction_policies.yaml`, `skeptic_policies.yaml` | `toolsets/policy_config.py`, `forecasting/engines.py`, `models/service.py` | Forecast budgets, horizons, router fallback order; skeptic checks |
| `calendar_in.yaml`, `data_incidents.yaml` | `forecasting/calendar.py`, `quality.py` | Calendar effects; masked data incidents |
| `model_registry.yaml` (example `model_registry.example.yaml`) | `forecasting/pipeline.py`, `models/service.py`, `evaluation.py` | Approved forecast models |
| `email_contacts.yaml` | `mail/session.py`, `config/settings.py` | Trusted contact names and groups |
| `live_monitor.yaml` | `services/live_monitor/config.py`, `services/bots/proposals.py`, `store.py` | Per-tenant setup (accounts, attribution, `compliance_name_pattern`), `actions` limits (`budget_step_pct` 20, `max_raise_pct` 10, `min_daily_budget_minor` 50000, `max_daily_budget_minor` 100000, `min_hours_between_changes` 3), `max_data_age_minutes` per source, guardrails, baselines, statistics (`confidence` 0.8, `prior_events` 2, `learning_min_age_days` 3), rule overrides, custom rules, notification (quiet hours 23:00–08:00). Saved edits from the configuration page override it (versioned document on the shared volume) |
| `hot_path.yaml` | `services/bots/hot_config.py`, `today_settings.py`, `peer_meter.py` | `refresh_interval_s` 60, `stale_after_s` 300, `bar_days` 28, `retention_days` 45, `bot_pack_interval_s` 300, the bot plan, Today page and meter settings, tiles, and the brands to refresh |
| `bots/*.yaml` | `services/bots/store.py` | Bot templates: `blank`, `campaign_execution`, `campaign_pilot`, `marketing` (15.2) |
| `bots/skills/*.yaml` | `services/bots/store.py` | Skill library: `meta_ads`, `meta_ads_diagnostics`, `meta_ads_rules`, `meta_ads_actions`, `google_ads` |
| `diagnostic_policies.yaml`, `experiment_registry.yaml` | not referenced by any Python file in `src/` or `scripts/` | |
