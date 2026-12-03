"""API security + readiness (v1.13)."""

from __future__ import annotations

from typing import ClassVar

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.responses import PlainTextResponse

import seleric_swarm.main as main_mod
from seleric_swarm.api.ready import check_readiness
from seleric_swarm.api.security import ApiSecurityMiddleware, SlidingWindowRateLimiter
from seleric_swarm.main import app


def test_sliding_window_rate_limiter():
    lim = SlidingWindowRateLimiter(limit=3, window_s=60.0)
    assert lim.allow("a", now=1.0)[0] is True
    assert lim.allow("a", now=2.0)[0] is True
    assert lim.allow("a", now=3.0)[0] is True
    ok, remaining, retry = lim.allow("a", now=4.0)
    assert ok is False
    assert remaining == 0
    assert retry >= 1
    # other key unaffected
    assert lim.allow("b", now=4.0)[0] is True


def test_api_key_middleware_rejects_without_key():
    mini = FastAPI()

    @mini.get("/v1/secure")
    def secure():
        return {"ok": True}

    mini.add_middleware(ApiSecurityMiddleware, api_key="secret", rate_limit_enabled=False)
    client = TestClient(mini)
    assert client.get("/v1/secure").status_code == 401
    assert client.get("/v1/secure", headers={"X-API-Key": "secret"}).status_code == 200
    assert client.get("/v1/secure", headers={"Authorization": "Bearer secret"}).status_code == 200
    assert client.get("/health").status_code == 404  # not registered on mini


def test_favicon_is_exempt_from_api_key():
    from seleric_swarm.api.security import _is_exempt

    assert _is_exempt("/favicon.ico") is True
    mini = FastAPI()

    @mini.get("/favicon.ico")
    def favicon():
        return PlainTextResponse("", status_code=204)

    mini.add_middleware(ApiSecurityMiddleware, api_key="secret", rate_limit_enabled=False)
    assert TestClient(mini).get("/favicon.ico").status_code == 204


def test_rate_limit_middleware_returns_429():
    mini = FastAPI()

    @mini.post("/v1/missions")
    def create():
        return PlainTextResponse("ok")

    mini.add_middleware(
        ApiSecurityMiddleware,
        api_key="",
        rate_limit_enabled=True,
        rate_limit_per_minute=2,
    )
    client = TestClient(mini)
    assert client.post("/v1/missions").status_code == 200
    assert client.post("/v1/missions").status_code == 200
    blocked = client.post("/v1/missions")
    assert blocked.status_code == 429
    assert blocked.json()["detail"] == "Rate limit exceeded"
    assert "Retry-After" in blocked.headers


def test_readyz_and_health(runtime, monkeypatch):
    monkeypatch.setattr(main_mod, "_runtime", runtime)
    client = TestClient(app, raise_server_exceptions=True)
    assert client.get("/health").json()["status"] == "ok"
    ready = client.get("/readyz")
    assert ready.status_code == 200
    body = ready.json()
    assert body["ready"] is True
    assert "store" in body["checks"]
    assert "mcp" in body["checks"]
    alias = client.get("/ready")
    assert alias.status_code == 200
    assert alias.json()["ready"] is True


def test_cors_preflight_allows_localhost_docs_origin():
    client = TestClient(app, raise_server_exceptions=True)
    preflight = client.options(
        "/v1/missions",
        headers={
            "Origin": "http://localhost:8000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert preflight.status_code in {200, 204}
    assert preflight.headers.get("access-control-allow-origin") in {"*", "http://localhost:8000"}


def test_check_readiness_helper(runtime):
    payload = check_readiness(runtime)
    assert payload["ready"] is True
    assert payload["checks"]["mcp"]["ok"] is True


def test_mcp_probe_cleans_up_ephemeral_loop_client(runtime):
    from seleric_swarm.api.ready import _mcp_probe

    _mcp_probe(runtime)
    for server in runtime.mcp._servers.values():
        transport = getattr(server, "_transport", None)
        if transport is not None and hasattr(transport, "_loop_clients"):
            assert len(transport._loop_clients) == 0



def test_mcp_probe_uses_a_cheap_call_not_the_rate_limited_listing():
    """The docker healthcheck runs the probe every 15 s; catalogue_list_metrics has a server-side
    loop breaker shared by every MCP caller, so the probe must not spend it (2026-10-04)."""
    from types import SimpleNamespace

    from seleric_swarm.api.ready import _mcp_probe

    calls: list[str] = []

    class _Mcp:
        capabilities: ClassVar[set[str]] = {"seleric.modules_list", "seleric.catalogue_list_metrics"}

        async def call(self, *, agent_id, capability, arguments):
            calls.append(capability)
            return {}

    rt = SimpleNamespace(mcp=_Mcp(), settings=SimpleNamespace(readiness_timeout_s=2.0))
    assert _mcp_probe(rt) is True
    assert calls == ["seleric.modules_list"]
