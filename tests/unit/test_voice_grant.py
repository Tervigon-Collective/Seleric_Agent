"""A voice room grant acts as the person who joined, and only on that thread."""

from __future__ import annotations

import time

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from seleric_swarm.api.security import ApiSecurityMiddleware
from seleric_swarm.voice.grant import mint_voice_grant, principal_from_grant

SECRET = "voice-grant-secret"
THREAD = "thr_1"


def _grant(*, ttl_s: int = 60, thread_id: str = THREAD) -> str:
    return mint_voice_grant(
        secret=SECRET, workspace_id="ws_1", user_id="user_1", thread_id=thread_id, ttl_s=ttl_s
    )


def test_grant_is_that_user_on_their_thread_and_nowhere_else() -> None:
    token = _grant()
    allowed = principal_from_grant(
        token, secret=SECRET, path=f"/v1/threads/{THREAD}/messages", method="POST"
    )
    assert allowed is not None
    assert allowed.user_id == "user_1"
    assert allowed.workspace_id == "ws_1"
    assert allowed.is_admin is False

    assert principal_from_grant(
        token, secret=SECRET, path="/v1/threads/other/messages", method="POST"
    ) is None
    assert principal_from_grant(token, secret=SECRET, path="/v1/bots", method="POST") is None
    assert principal_from_grant(token, secret=SECRET, path="/v1/model-settings", method="GET") is None
    assert principal_from_grant(token, secret="other", path=f"/v1/threads/{THREAD}/messages", method="POST") is None

    fresh = _grant(ttl_s=60)
    assert principal_from_grant(
        fresh, secret=SECRET, path=f"/v1/threads/{THREAD}/messages", method="POST", now=time.time() + 120
    ) is None


def test_middleware_accepts_a_grant_and_still_refuses_the_shared_key(monkeypatch) -> None:
    monkeypatch.setattr("seleric_swarm.voice.grant.grant_secret", lambda: SECRET)
    app = FastAPI()

    @app.post("/v1/threads/thr_1/messages")
    def post_message(request: Request) -> dict[str, str]:
        return {"user_id": request.state.principal.user_id}

    @app.get("/v1/model-settings")
    def models(request: Request) -> dict[str, bool]:
        return {"admin": request.state.principal.is_admin}

    async def nobody(_request: Request):
        return None

    app.add_middleware(
        ApiSecurityMiddleware, api_key="secret", rate_limit_enabled=False, authenticator=nobody
    )
    http = TestClient(app)
    token = _grant()

    assert http.post("/v1/threads/thr_1/messages", headers={"X-API-Key": "secret"}).status_code == 401
    posted = http.post("/v1/threads/thr_1/messages", headers={"Authorization": f"Bearer {token}"})
    assert posted.status_code == 200
    assert posted.json()["user_id"] == "user_1"
    assert http.get("/v1/model-settings", headers={"Authorization": f"Bearer {token}"}).status_code == 401
