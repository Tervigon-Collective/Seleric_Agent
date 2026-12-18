"""Dashboard login: role mapping, error mapping, and the session cookie."""

from __future__ import annotations

import json

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from seleric_swarm.api.dashboard_auth import (
    ACCESS_COOKIE,
    DashboardAuthError,
    DashboardClient,
    api_root,
    router,
    session_from_data,
)
from seleric_swarm.api.security import ApiSecurityMiddleware
from seleric_swarm.conversations.contracts import PrincipalAuthMethod


def _user(**over: object) -> dict:
    base = {
        "id": 7,
        "full_name": "Ada Lovelace",
        "email": "ada@example.com",
        "platform_role": "USER",
        "platform_status": "ACTIVE",
        "platform_access_denied": False,
        "is_platform_admin": False,
    }
    base.update(over)
    return base


def _payload(**over: object) -> dict:
    data = {
        "access_token": "access-token",
        "refresh_token": "refresh-token",
        "user": _user(),
        "company": {"id": 100, "name": "Acme"},
        "company_roles": ["User"],
    }
    data.update(over)
    return {"success": True, "data": data}


def _session(**over: object):
    return session_from_data(_payload(**over)["data"])


def test_api_root_accepts_host_or_versioned_url() -> None:
    assert api_root("http://dash.test/") == "http://dash.test/api/v1"
    assert api_root("http://dash.test/api/v1") == "http://dash.test/api/v1"


def test_principal_mapping_for_user_owner_and_admins() -> None:
    user = _session()
    assert user.principal.user_id == "7"
    assert user.principal.workspace_id == "100"
    assert user.principal.auth_method is PrincipalAuthMethod.DASHBOARD
    assert user.principal.roles == set()
    assert user.principal.is_admin is False
    assert user.profile["email"] == "ada@example.com"
    assert user.profile["company_name"] == "Acme"
    assert user.profile["is_admin"] is False

    owner = _session(company_roles=["Owner"])
    assert owner.principal.is_admin is False
    assert owner.principal.scopes == set()

    reports = _session(user=_user(platform_access={"permissions": {"analytics.reports": {"view": True}, "application.pnl": {"view": False}}}))
    assert reports.principal.is_admin is False
    assert reports.principal.scopes == {"commerce"}
    assert reports.profile["modules"] == ["commerce"]

    ads = _session(user=_user(platform_access={"permissions": {"attribution.meta": {"view": True, "export": True}}}))
    assert ads.principal.scopes == {"attribution", "paidmedia"}
    assert ads.principal.is_admin is False

    manager = _session(user=_user(platform_access={"permissions": {"application.user-management": {"view": True, "edit": True}}}))
    assert manager.principal.is_admin is True

    platform_admin = _session(user=_user(platform_role="ADMIN"))
    assert platform_admin.principal.is_admin is False
    assert platform_admin.principal.is_internal is False

    super_admin = _session(user=_user(platform_role="SUPER_ADMIN", is_platform_admin=True))
    assert super_admin.principal.is_admin is True
    assert super_admin.principal.is_internal is True
    assert "finance" in super_admin.principal.scopes
    assert "paidmedia" in super_admin.principal.scopes

    flagged = _session(user=_user(is_platform_admin=True))
    assert flagged.principal.is_internal is True


@pytest.mark.parametrize(
    "user",
    [
        _user(platform_role="NONE"),
        _user(platform_status="SUSPENDED"),
        _user(platform_status="INVITED"),
        _user(platform_status="DELETED"),
        _user(platform_access_denied=True),
    ],
)
def test_blocked_dashboard_users_have_no_session(user: dict) -> None:
    with pytest.raises(DashboardAuthError) as caught:
        session_from_data(_payload(user=user)["data"])
    assert caught.value.status_code == 403


def _app(client: DashboardClient) -> TestClient:
    app = FastAPI()
    app.include_router(router)

    @app.get("/v1/threads")
    def threads(request: Request) -> dict[str, str]:
        return {"user_id": request.state.principal.user_id}

    @app.post("/v1/threads")
    def post_thread(request: Request) -> dict[str, str]:
        return {"user_id": request.state.principal.user_id}

    @app.get("/v1/bots")
    def list_bots(request: Request) -> dict[str, bool]:
        return {"admin": request.state.principal.is_admin}

    @app.post("/v1/bots")
    def create_bot() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/v1/model-settings")
    def model_settings() -> dict[str, bool]:
        return {"ok": True}

    app.add_middleware(
        ApiSecurityMiddleware,
        api_key="secret",
        rate_limit_enabled=False,
        authenticator=client.authenticate,
    )
    return TestClient(app)


def _transport(handler) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


def test_login_maps_dashboard_errors_and_withholds_cookies(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        password = body.get("password")
        if password == "bad":
            return httpx.Response(
                401,
                json={"success": False, "error": {"message": "Invalid email or password"}},
            )
        if password == "needs-2fa":
            return httpx.Response(
                401,
                json={"success": False, "error": {"message": "2FA code required"}},
            )
        if password == "suspended":
            return httpx.Response(
                403,
                json={"success": False, "error": {"message": "Account is suspended or deactivated."}},
            )
        if password == "none":
            return httpx.Response(200, json=_payload(user=_user(platform_role="NONE")))
        if password == "owner":
            return httpx.Response(200, json=_payload(user=_user(platform_access={
                "permissions": {
                    "application.user-management": {"view": True, "edit": True},
                    "analytics.reports": {"view": True},
                },
            })))
        return httpx.Response(200, json=_payload())

    client = DashboardClient("http://dashboard.test", transport=_transport(handler))
    monkeypatch.setattr(
        "seleric_swarm.api.dashboard_auth.client_from_settings",
        lambda: client,
    )
    http = _app(client)

    invalid = http.post("/v1/auth/login", json={"email": "ada@example.com", "password": "bad"})
    assert invalid.status_code == 401
    assert invalid.json()["detail"] == "Invalid email or password"
    assert ACCESS_COOKIE not in invalid.cookies

    two_factor = http.post(
        "/v1/auth/login",
        json={"email": "ada@example.com", "password": "needs-2fa"},
    )
    assert two_factor.status_code == 401
    assert two_factor.json()["detail"] == "2FA code required"
    assert ACCESS_COOKIE not in two_factor.cookies

    suspended = http.post(
        "/v1/auth/login",
        json={"email": "ada@example.com", "password": "suspended"},
    )
    assert suspended.status_code == 403
    assert ACCESS_COOKIE not in suspended.cookies

    blocked = http.post("/v1/auth/login", json={"email": "ada@example.com", "password": "none"})
    assert blocked.status_code == 403
    assert blocked.json()["detail"] == "You don't have access to the Dashboard"
    assert ACCESS_COOKIE not in blocked.cookies

    ok = http.post("/v1/auth/login", json={"email": "ada@example.com", "password": "owner"})
    assert ok.status_code == 200
    assert ok.json()["is_admin"] is True
    assert ok.json()["modules"] == ["commerce"]
    assert ok.json()["email"] == "ada@example.com"
    assert "access_token" not in ok.json()
    assert ok.cookies[ACCESS_COOKIE] == "access-token"
    assert ok.cookies["sa_refresh"] == "refresh-token"


def test_middleware_requires_a_session_and_prefers_it_over_the_api_key() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        assert request.headers["authorization"] == "Bearer access-1"
        return httpx.Response(200, json=_payload(access_token="access-1"))

    client = DashboardClient("http://dashboard.test", transport=_transport(handler))
    http = _app(client)

    missing = http.get("/v1/threads")
    assert missing.status_code == 401
    assert missing.json()["detail"] == "Authentication required"

    # The shared key is not a person. With Dashboard login on, it must not
    # open chats, even with a forged role header.
    keyed = http.get(
        "/v1/threads",
        headers={"X-API-Key": "secret", "X-Roles": "admin,internal", "X-User-Id": "1"},
    )
    assert keyed.status_code == 401

    authed = http.get("/v1/threads", cookies={ACCESS_COOKIE: "access-1"})
    assert authed.status_code == 200
    assert authed.json()["user_id"] == "7"
    assert calls == ["/api/v1/auth/me"]

    again = http.get(
        "/v1/threads",
        cookies={ACCESS_COOKIE: "access-1"},
        headers={"X-API-Key": "secret"},
    )
    assert again.status_code == 200
    assert again.json()["user_id"] == "7"
    assert calls == ["/api/v1/auth/me"]


def test_shared_key_still_works_when_dashboard_login_is_off() -> None:
    app = FastAPI()

    @app.get("/v1/threads")
    def threads(request: Request) -> dict[str, str]:
        return {"user_id": request.state.principal.user_id}

    app.add_middleware(ApiSecurityMiddleware, api_key="secret", rate_limit_enabled=False)
    http = TestClient(app)
    assert http.get("/v1/threads").status_code == 401
    assert http.get("/v1/threads", headers={"X-API-Key": "secret"}).status_code == 200


def test_rbac_follows_the_role_permissions() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        token = request.headers["authorization"].removeprefix("Bearer ")
        permissions = {
            "reports-token": {"analytics.reports": {"view": True}},
            "ads-token": {"attribution.meta": {"view": True}},
            "manager-token": {"application.user-management": {"view": True, "edit": True}},
        }.get(token, {})
        return httpx.Response(
            200,
            json=_payload(access_token=token, user=_user(platform_access={"permissions": permissions})),
        )

    http = _app(DashboardClient("http://dashboard.test", transport=_transport(handler)))
    plain = {ACCESS_COOKIE: "plain-token"}
    reports = {ACCESS_COOKIE: "reports-token"}
    ads = {ACCESS_COOKIE: "ads-token"}
    manager = {ACCESS_COOKIE: "manager-token"}

    assert http.get("/v1/threads", cookies=plain).json()["user_id"] == "7"
    assert http.post("/v1/threads", cookies=plain).status_code == 200
    assert http.get("/v1/bots", cookies=plain).status_code == 403
    assert http.post("/v1/bots", cookies=plain).status_code == 403
    assert http.get("/v1/model-settings", cookies=plain).status_code == 403

    assert http.get("/v1/bots", cookies=reports).status_code == 200
    assert http.post("/v1/bots", cookies=reports).status_code == 403
    assert http.get("/v1/model-settings", cookies=reports).status_code == 403

    assert http.get("/v1/bots", cookies=ads).status_code == 200
    assert http.post("/v1/bots", cookies=ads).status_code == 200
    assert http.get("/v1/model-settings", cookies=ads).status_code == 403

    assert http.get("/v1/model-settings", cookies=manager).status_code == 200
    assert http.post("/v1/bots", cookies=manager).status_code == 200


def test_login_attempts_are_capped_per_address() -> None:
    from seleric_swarm.api.dashboard_auth import _login_hits, login_attempt_allowed

    _login_hits.clear()
    assert all(login_attempt_allowed("ada@example.com", now=0) for _ in range(8))
    assert login_attempt_allowed("ada@example.com", now=1) is False
    assert login_attempt_allowed("other@example.com", now=1) is True
    assert login_attempt_allowed("ada@example.com", now=62) is True
    _login_hits.clear()


def test_schema_pages_require_a_session_when_dashboard_login_is_on(monkeypatch: pytest.MonkeyPatch) -> None:
    from seleric_swarm.api import security

    class _Settings:
        dashboard_api_url = "https://backend.seleric.com"

    monkeypatch.setattr("seleric_swarm.config.settings.get_settings", lambda: _Settings())
    assert security._is_exempt("/docs") is False
    assert security._is_exempt("/openapi.json") is False
    assert security._is_exempt("/health") is True

    class _Open:
        dashboard_api_url = ""

    monkeypatch.setattr("seleric_swarm.config.settings.get_settings", lambda: _Open())
    assert security._is_exempt("/docs") is True
