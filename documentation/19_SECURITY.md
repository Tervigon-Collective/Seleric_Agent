# 20. Security

Controls found in the code, what they protect, and the gaps that follow from the current design.

## 20.1 Controls

| Area | Control | Enforced in |
|------|---------|-------------|
| Authentication | **Dashboard sign-in** (deployed): `POST /v1/auth/login` against the Seleric Dashboard; tokens in httpOnly cookies `sa_access`/`sa_refresh`; roles `NONE` and statuses `INVITED`, `SUSPENDED`, `DELETED` refused. When sign-in is configured the shared `API_KEY` no longer authenticates. Without sign-in: shared API key (`x-api-key` or Bearer), constant-time comparison; with neither configured, requests are treated as authenticated (development behaviour) | `api/dashboard_auth.py`, `api/security.py` |
| Public paths | `/`, `/favicon.ico`, `/health`, `/readyz`, `/ready`, `/v1/voice/dev`, `/auth/callback`, `/ui/*`, `/v1/auth/login|refresh|logout`; `/hooks/bots/*` (per-trigger `x-bot-secret`, wrong secret → 404), `/hooks/hot/*` (`x-hot-secret`), `/public/creatives/*` (signed link); `/docs`, `/openapi.json`, `/redoc` only while no sign-in is configured. Chapter 17 marks each route | `_is_exempt` |
| Identity | `Principal(workspace_id, user_id, roles, auth_method)`. Defaults `default_workspace_id` / `default_user_id` (`default`, `default`). Identity headers (`x-workspace-id`, `x-user-id`, `x-principal-id`, `x-roles` and `x-seleric-*` variants) are honoured only when the request is authenticated **and** `TRUST_IDENTITY_HEADERS` is true **and** the trusted-proxy predicate passes | `api/security.py` |
| Data permission | A signed-in person's Dashboard page permissions decide which data modules answers may use; queries outside them are refused before reaching Core and named in a scope note | `api/access_scope.py` |
| Ad changes | The model has no write tool. Proposals are checked against tenant limits and by Core MCP (`validate_only`); approval needs admin or ads permission (or an `ADS_APPROVERS` name without sign-in); the MCP confirmation token stays on the server; done only after a read-back; `ADS_ACTIONS_ENABLED` is the global switch; `auto_apply` 0 for every bot | `services/bots/proposals.py`, `api/bots.py`, `services/live_monitor/actions.py` |
| Model keys | Settings → Models keys encrypted with Fernet (`SELERIC_MODELS_KEY`), never returned by the API; subscription sign-ins stored on the shared volume | `llm/models_store.py` |
| Voice grant | A short-lived signed grant naming the person in a voice room, accepted only on the routes the voice worker needs | `voice/grant.py` |
| Ownership | Threads, runs, attachments, drafts and memories are visible only to the owning user in the workspace; foreign ids return 404 or 403; admin routes need `is_admin` | `api/conversations.py`, `api/emails.py`, `api/phase7.py` |
| Rate limiting | Optional sliding window per client key (default 60 requests per minute, 429 with `Retry-After`). Deployed: off | `SlidingWindowRateLimiter` |
| CORS | In a production surface: no cross-origin origins allowed; in a development surface: any origin or localhost. The Office router adds GET-only CORS for localhost origins | `main.py` |
| Data access | The loop may call 17 read-only Core tools plus live ad read tools; no SQL tool and no action or write tool | `agent/mcp_toolset.py::ALLOW`, `ADS_READ_TOOLS` |
| Tool inputs | Arguments validated against the server's published JSON Schema; known misuse blocked; identical calls served from the turn cache | `agent/mcp_toolset.py` |
| Numeric integrity | Deterministic figure check and a single corrective pass | `agent/grounding.py`, `agent/loop.py` |
| Sandboxed Python | Child process with empty environment, resource limits (2 GiB address space, CPU seconds, 64 MiB files, open files), restricted builtins, import allow-list, and an audit hook that refuses process creation, network, native libraries and file access outside the working directory; killed at the timeout | `toolsets/sandbox.py`, `sandbox_child.py` |
| Uploads | Allowed MIME types and size limit (25 MiB); ClamAV scan; a message can reference only `READY` and `CLEAN` attachments of its own thread | `api/conversations.py`, `conversations/blobs.py` |
| Email | Recipients from explicit addresses or a trusted contact list; free addresses limited to `EMAIL_ALLOWED_DOMAINS` (default `seleric.ai`); approval bound to the exact content hash; at most one hand-off to the transport; quoted figures come only from the verified figure pool | `mail/`, `agent/email_tools.py` |
| Failure text | User-facing failures never include provider HTTP bodies; the stored `failure_detail` keeps exception types and status codes only | `agent/runner.py` |
| Secrets | Read from environment/`.env`; not in YAML | `config/settings.py` |
| Voice | The browser receives a short-lived LiveKit JWT scoped to one room derived from a thread the caller owns; it never sees the LiveKit secret | `voice/token.py` |
| Duplicate execution | Lease-fenced attempts and a content-hashed email approval prevent double work and double sends | `recovery.py`, `mail/send.py` |

## 20.2 Network exposure (deployed, from the compose override)

| Service | Binding |
|---------|---------|
| `api` | `0.0.0.0:8090`, fronted by nginx at `agent.seleric.com` (serves the API and `/ui/`; `/v1` requires sign-in) |
| `postgres` | `127.0.0.1:5434` |
| `redis` | not published |
| `minio`, `clamav`, `chronos` | container network only |

## 20.3 Gaps

1. Rate limiting is built but off (GAP-5).
2. Bots, their runs and their inbox are visible to every signed-in person (GAP-15).
3. The default Postgres credentials in `docker-compose.yml` are `seleric`/`seleric`; the override binds Postgres to loopback to keep them off the network.
4. `Jenkinsfile.eval` runs static gates only; there is no automated deployment or secret-scanning stage.
5. The server's model chain includes consumer-subscription sign-ins (GAP-1).
6. Brand documents, bot memory and web search results come from outside and are untrusted content to the model (AI-25); Hindsight Cloud holds bot memory outside this host.
7. The voice worker module docstring is stale (describes an echo-only phase).

Closed since 2026-11-11: "one shared key means one identity" (Dashboard sign-in, each person their own principal); `/docs` and `/openapi.json` are no longer public once sign-in is configured.
