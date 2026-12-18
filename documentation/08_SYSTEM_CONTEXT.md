# 9. System context

## 9.1 Position in the platform

```mermaid
flowchart LR
  subgraph USERS[Users and clients]
    UI[Seleric Office web UI at /ui]
    VO[Voice sessions via LiveKit]
    EM[Email and PDF readers]
    API[API clients]
  end
  NG[nginx agent.seleric.com]
  subgraph AGENT[Seleric Agent: compose project seleric_agent]
    APIC[api :8000, host 8090]
    REC[recovery worker]
    BOT[bots-cron]
    LMC[live-monitor-cron]
    HOT[hot-refresher]
    BSC[business-state-cron]
    MON[monitoring-cron]
    VOC[voice worker]
    CHR[chronos :8112]
    PG[(postgres seleric_swarm)]
    RD[(redis)]
    MIO[(minio seleric-attachments)]
    CLM[clamav]
    SQL[(hot SQLite per brand)]
  end
  CORE[Seleric Agent Core MCP<br/>https://mcp.seleric.com/mcp]
  CUBE[Cube v3 to ClickHouse]
  ADS[Meta and Google Ads APIs]
  CH[ClickHouse live layer]
  LLM[Model providers: ChatGPT plan, Azure OpenAI, Anthropic, others]
  DASH[Seleric Dashboard API]
  HS[Hindsight Cloud]
  LF[Langfuse]
  GR[Microsoft Graph mail]
  LK[LiveKit server]
  SH[Shopify webhook]
  UI --> NG --> APIC
  API --> NG
  VO --> LK --> VOC --> APIC
  APIC --> PG
  APIC --> RD
  APIC --> MIO --> CLM
  APIC --> SQL
  APIC --> DASH
  REC --> CORE
  BOT --> CORE
  LMC --> CORE
  HOT --> CORE
  HOT --> CH
  HOT --> SQL
  CORE --> CUBE
  CORE --> ADS
  REC --> LLM
  BOT --> LLM
  REC --> CHR
  REC --> GR
  BOT --> GR
  BOT --> HS
  REC --> HS
  BSC --> CORE
  MON --> CORE
  SH --> APIC
  GR --> EM
  REC -.-> LF
  BOT -.-> LF
```

## 9.2 Containers (observed with `docker ps`, 2026-12-18)

| Container | Role | Command |
|-----------|------|---------|
| `seleric_agent-api-1` | FastAPI application, Office UI, migrations at start; healthy; host port 8090 | `seleric-migrate && seleric-api` |
| `seleric_agent-recovery-1` | Executes queued chat runs (the API does not); daily evidence retention | `seleric-recover --executor …build_submission_executor --interval 5` |
| `seleric_agent-bots-cron-1` | Schedules bot triggers, checks watches, executes bot runs, measures decisions | `python -m seleric_swarm.services.bots.worker` |
| `seleric_agent-live-monitor-cron-1` | Live ads monitor: discovers the Meta tree, runs due rules every 5 min, reconciles findings | `python -m seleric_swarm.services.live_monitor.runner --loop` |
| `seleric_agent-hot-refresher-1` | Pulls live attribution, Meta spend and rates into the per-brand SQLite every 60 s | `python -m seleric_swarm.services.bots.hot_refresher --loop` |
| `seleric_agent-business-state-cron-1` | Domain-health snapshots and forecast scoring | loop: `seleric-domain-health`; `forecasting.score --if-due`; sleep 60 |
| `seleric_agent-monitoring-cron-1` | Hourly target monitoring and the shadow planner for brand 20 | loop: `services.monitoring.runner --brand 20`; `services.planning.run --brand 20 --scheduled`; sleep to 5 min past the hour |
| `seleric_agent-voice-1` | LiveKit voice worker (profile `voice`, deployed running) | `seleric-voice start` |
| `seleric_agent-chronos-1` | Chronos-2 CPU forecast service; own compose file | — |
| `seleric_agent-postgres-1`, `-redis-1`, `-minio-1`, `-clamav-1` | State; cancellation and event notification; attachments; malware scanning | — |
| `seleric-mcp-mcp-1`, `seleric-mcp-cube-v3-1` | Seleric Agent Core and its Cube (separate compose project `seleric-mcp`) | — |
| `seleric-db-tunnel` | SSH tunnel to the ClickHouse and Postgres VPS (D-248) | — |

## 9.3 Dependencies

| Dependency | Used for | Failure effect |
|------------|----------|----------------|
| Seleric Agent Core (`SELERIC_MCP_URL`, `SELERIC_MCP_TOKEN`) | All business numbers, catalogue knowledge, live ad reads, guardrail checks and ad writes | Tools return errors to the model; the answer says the data could not be fetched; bot runs end `unverified`; `/readyz` reports MCP |
| Model providers (Settings → Models; `AZURE_OPENAI_*` as server default) | The loop, helper calls, voice | Fallback chain with cooldowns; if every model fails, a classified failure text; bot runs requeue |
| Postgres | Conversations, runs, artifacts, `monitor` and `bots` schemas | `/readyz` fails; no work |
| Redis | Cancellation flags and event notification | Required with the `redis` backends (deployed) |
| MinIO and ClamAV | Attachments and creatives | Uploads cannot reach `READY` |
| Chronos | Forecast engine and the day forecast | Ladder falls back to ETS, then a refusal with reason codes |
| ClickHouse (through the tunnel) | Hot-path live attribution | Today and Live data show stale data after 300 s |
| Seleric Dashboard API | Sign-in and permissions | No sign-in; the shared key does not stand in |
| Hindsight Cloud | Bot memory, knowledge, brand documents | Runs continue without recall; document search returns nothing |
| Microsoft Graph | Approved email and bot briefs | Email reported failed or not set up |
| Langfuse | Tracing | Best-effort; never fails a run |
| LiveKit | Voice | Voice only |
| LangSearch / DuckDuckGo | `web_search` | The tool returns no results |
| Qdrant | Optional catalogue embedding search | Optional |

## 9.4 What the service does not do

- It holds no business data or definitions; metrics and dimensions come from the Core catalogue at run time.
- It writes to no business system other than **ad platforms through Seleric MCP** (filed proposals that a person approves, or a bot with `auto_apply` switched on) and **email through Graph**. This replaces the earlier rule "only outbound write is approved email", which held until D-262 (2026-11-30).
- Chat answers never query ClickHouse or Cube directly. The hot-path refresher reads ClickHouse live tables for the Today and Live data pages only.
