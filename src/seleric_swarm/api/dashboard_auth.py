"""Dashboard login for the Office UI.

The browser talks only to this API. Passwords stay on the Dashboard: we call
its login, refresh, and /me endpoints and keep the tokens in httpOnly cookies.
"""

from __future__ import annotations

import hashlib
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse, Response

from seleric_swarm.config.settings import get_settings
from seleric_swarm.conversations.contracts import Principal, PrincipalAuthMethod

ACCESS_COOKIE = "sa_access"
REFRESH_COOKIE = "sa_refresh"
_SESSION_TTL_S = 15.0
_BLOCKED_ROLES = frozenset({"NONE"})
_BLOCKED_STATUSES = frozenset({"INVITED", "SUSPENDED", "DELETED"})

router = APIRouter(prefix="/v1/auth")

_LOGIN_LIMIT = 8
_LOGIN_WINDOW_S = 60.0
_login_hits: dict[str, deque[float]] = defaultdict(deque)


def login_attempt_allowed(email: str, *, now: float | None = None) -> bool:
    """Per-address cap so this proxy cannot be used to spray one Dashboard account."""
    ts = time.monotonic() if now is None else now
    bucket = _login_hits[(email or "").strip().lower()]
    while bucket and ts - bucket[0] > _LOGIN_WINDOW_S:
        bucket.popleft()
    if len(bucket) >= _LOGIN_LIMIT:
        return False
    bucket.append(ts)
    return True


class DashboardAuthError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class LoginBody(BaseModel):
    email: str = Field(min_length=1)
    password: str = Field(min_length=1)
    two_factor_code: str | None = None


@dataclass(frozen=True)
class DashboardSession:
    principal: Principal
    profile: dict[str, Any]


@dataclass
class _CacheEntry:
    expires_at: float
    session: DashboardSession


def api_root(base_url: str) -> str:
    root = base_url.strip().rstrip("/")
    if root.endswith("/api/v1"):
        return root
    return f"{root}/api/v1"


def access_allowed(user: dict[str, Any]) -> bool:
    role = str(user.get("platform_role") or "USER").upper()
    status = str(user.get("platform_status") or "ACTIVE").upper()
    if user.get("platform_access_denied"):
        return False
    return role not in _BLOCKED_ROLES and status not in _BLOCKED_STATUSES


def roles_for(user: dict[str, Any], _company_roles: list[Any]) -> set[str]:
    """Settings access follows the access profile, not the company role name."""
    from seleric_swarm.api.access_scope import manages_access

    roles: set[str] = set()
    platform = str(user.get("platform_role") or "USER").upper()
    if platform == "SUPER_ADMIN" or bool(user.get("is_platform_admin")):
        roles.update({"admin", "internal"})
    elif manages_access(user):
        roles.add("admin")
    return roles


def unwrap_data(body: Any) -> dict[str, Any]:
    if isinstance(body, dict) and isinstance(body.get("data"), dict):
        return body["data"]
    if isinstance(body, dict):
        return body
    return {}


def session_from_data(data: dict[str, Any]) -> DashboardSession:
    user = data.get("user") if isinstance(data.get("user"), dict) else {}
    company = data.get("company") if isinstance(data.get("company"), dict) else {}
    if not access_allowed(user) or user.get("id") is None or company.get("id") is None:
        raise DashboardAuthError(403, "You don't have access to the Dashboard")
    company_roles = data.get("company_roles") if isinstance(data.get("company_roles"), list) else []
    user_id = str(user["id"])
    from seleric_swarm.api.access_scope import modules_for

    scopes = modules_for(user)
    principal = Principal(
        principal_id=user_id,
        workspace_id=str(company["id"]),
        user_id=user_id,
        authenticated=True,
        auth_method=PrincipalAuthMethod.DASHBOARD,
        roles=roles_for(user, company_roles),
        scopes=scopes,
    )
    return DashboardSession(
        principal=principal,
        profile={
            "full_name": str(user.get("full_name") or ""),
            "email": str(user.get("email") or ""),
            "company_name": str(company.get("name") or ""),
            "is_admin": principal.is_admin,
            "modules": sorted(scopes),
        },
    )


def error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except Exception:
        return "Dashboard login failed"
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])
        if isinstance(err, str) and err.strip():
            return err
        if body.get("message"):
            return str(body["message"])
    return "Dashboard login failed"


def raise_for_dashboard(response: httpx.Response) -> None:
    message = error_message(response)
    if response.status_code == 401 and "2fa" in message.lower():
        raise DashboardAuthError(401, "2FA code required")
    if response.status_code in {401, 403}:
        raise DashboardAuthError(response.status_code, message)
    raise DashboardAuthError(502, "Dashboard login failed")


class DashboardClient:
    def __init__(
        self,
        base_url: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        ttl_s: float = _SESSION_TTL_S,
    ) -> None:
        self.api_root = api_root(base_url)
        self._transport = transport
        self._ttl_s = ttl_s
        self._cache: dict[str, _CacheEntry] = {}

    def _http(self) -> httpx.AsyncClient:
        kwargs: dict[str, Any] = {"base_url": self.api_root, "timeout": 10.0}
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.AsyncClient(**kwargs)

    def _cache_key(self, token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def cache_session(self, token: str, session: DashboardSession) -> None:
        if len(self._cache) > 256:
            oldest = min(self._cache, key=lambda key: self._cache[key].expires_at)
            self._cache.pop(oldest, None)
        self._cache[self._cache_key(token)] = _CacheEntry(
            expires_at=time.monotonic() + self._ttl_s,
            session=session,
        )

    def forget(self, token: str) -> None:
        if token:
            self._cache.pop(self._cache_key(token), None)

    async def login(
        self,
        *,
        email: str,
        password: str,
        two_factor_code: str | None,
    ) -> tuple[str, str, DashboardSession]:
        payload: dict[str, str] = {"email": email.strip(), "password": password}
        code = (two_factor_code or "").strip()
        if code:
            payload["two_factor_code"] = code
        try:
            async with self._http() as client:
                response = await client.post("/auth/login", json=payload)
        except httpx.HTTPError as exc:
            raise DashboardAuthError(502, "Dashboard login failed") from exc
        if response.status_code >= 400:
            raise_for_dashboard(response)
        try:
            data = unwrap_data(response.json())
        except Exception as exc:
            raise DashboardAuthError(502, "Dashboard login failed") from exc
        access = str(data.get("access_token") or "")
        refresh = str(data.get("refresh_token") or "")
        if not access or not refresh:
            raise DashboardAuthError(502, "Dashboard login failed")
        session = session_from_data(data)
        self.cache_session(access, session)
        return access, refresh, session

    async def refresh(self, refresh_token: str) -> str:
        try:
            async with self._http() as client:
                response = await client.post(
                    "/auth/refresh-token",
                    json={"refresh_token": refresh_token},
                )
        except httpx.HTTPError as exc:
            raise DashboardAuthError(502, "Dashboard login failed") from exc
        if response.status_code >= 400:
            raise_for_dashboard(response)
        try:
            access = str(unwrap_data(response.json()).get("access_token") or "")
        except Exception as exc:
            raise DashboardAuthError(502, "Dashboard login failed") from exc
        if not access:
            raise DashboardAuthError(401, "Authentication required")
        return access

    async def logout(self, access_token: str, refresh_token: str) -> None:
        self.forget(access_token)
        if not access_token and not refresh_token:
            return
        try:
            async with self._http() as client:
                headers: dict[str, str] = {}
                if access_token:
                    headers["Authorization"] = f"Bearer {access_token}"
                    await client.get("/auth/me", headers=headers)
                    csrf = client.cookies.get("csrf_token")
                    if csrf:
                        headers["X-CSRF-Token"] = csrf
                await client.post(
                    "/auth/logout",
                    headers=headers,
                    json={"refresh_token": refresh_token} if refresh_token else {},
                )
        except Exception:
            return

    async def session_for_access_token(self, token: str) -> DashboardSession | None:
        key = self._cache_key(token)
        now = time.monotonic()
        cached = self._cache.get(key)
        if cached is not None and cached.expires_at > now:
            return cached.session
        self._cache.pop(key, None)
        try:
            async with self._http() as client:
                response = await client.get(
                    "/auth/me",
                    headers={"Authorization": f"Bearer {token}"},
                )
        except httpx.HTTPError:
            return None
        if response.status_code != 200:
            return None
        try:
            session = session_from_data(unwrap_data(response.json()))
        except Exception:
            return None
        self.cache_session(token, session)
        return session

    async def authenticate(self, request: Request) -> Principal | None:
        token = (request.cookies.get(ACCESS_COOKIE) or "").strip()
        if not token:
            return None
        session = await self.session_for_access_token(token)
        if session is None:
            return None
        request.state.dashboard_profile = session.profile
        return session.principal


_clients: dict[str, DashboardClient] = {}


def client_from_settings() -> DashboardClient | None:
    url = get_settings().dashboard_api_url.strip()
    if not url:
        return None
    client = _clients.get(url)
    if client is None:
        client = DashboardClient(url)
        _clients[url] = client
    return client


async def authenticate_request(request: Request) -> Principal | None:
    client = client_from_settings()
    if client is None:
        return None
    return await client.authenticate(request)


def _secure_cookie() -> bool:
    return not get_settings().is_dev_surface()


def apply_auth_cookies(
    response: Response,
    access: str,
    refresh: str | None,
    *,
    secure: bool,
) -> None:
    response.set_cookie(
        ACCESS_COOKIE,
        access,
        httponly=True,
        secure=secure,
        samesite="strict",
        max_age=15 * 60,
        path="/",
    )
    if refresh is not None:
        response.set_cookie(
            REFRESH_COOKIE,
            refresh,
            httponly=True,
            secure=secure,
            samesite="strict",
            max_age=30 * 24 * 60 * 60,
            path="/",
        )


def clear_auth_cookies(response: Response, *, secure: bool) -> None:
    response.delete_cookie(ACCESS_COOKIE, path="/", secure=secure, httponly=True, samesite="strict")
    response.delete_cookie(REFRESH_COOKIE, path="/", secure=secure, httponly=True, samesite="strict")


def _client_or_503() -> DashboardClient:
    client = client_from_settings()
    if client is None:
        raise HTTPException(status_code=503, detail="Dashboard login is not configured")
    return client


@router.post("/login")
async def login(body: LoginBody, response: Response) -> dict[str, Any]:
    if not login_attempt_allowed(body.email):
        raise HTTPException(status_code=429, detail="Too many sign-in attempts. Wait a minute.")
    client = _client_or_503()
    try:
        access, refresh, session = await client.login(
            email=body.email,
            password=body.password,
            two_factor_code=body.two_factor_code,
        )
    except DashboardAuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    apply_auth_cookies(response, access, refresh, secure=_secure_cookie())
    return session.profile


@router.post("/refresh")
async def refresh_session(request: Request) -> Response:
    client = _client_or_503()
    refresh_token = (request.cookies.get(REFRESH_COOKIE) or "").strip()
    old_access = (request.cookies.get(ACCESS_COOKIE) or "").strip()
    secure = _secure_cookie()
    if not refresh_token:
        response = JSONResponse({"detail": "Authentication required"}, status_code=401)
        clear_auth_cookies(response, secure=secure)
        return response
    try:
        access = await client.refresh(refresh_token)
    except DashboardAuthError as exc:
        response = JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        clear_auth_cookies(response, secure=secure)
        return response
    if old_access:
        client.forget(old_access)
    response = JSONResponse({"ok": True})
    apply_auth_cookies(response, access, None, secure=secure)
    return response


@router.post("/logout")
async def logout(request: Request) -> Response:
    access = (request.cookies.get(ACCESS_COOKIE) or "").strip()
    refresh = (request.cookies.get(REFRESH_COOKIE) or "").strip()
    client = client_from_settings()
    if client is not None:
        await client.logout(access, refresh)
    response = JSONResponse({"ok": True})
    clear_auth_cookies(response, secure=_secure_cookie())
    return response


@router.get("/me")
async def me(request: Request) -> dict[str, Any]:
    principal = getattr(request.state, "principal", None)
    profile = getattr(request.state, "dashboard_profile", None)
    if (
        not isinstance(principal, Principal)
        or not principal.authenticated
        or principal.auth_method is not PrincipalAuthMethod.DASHBOARD
        or not isinstance(profile, dict)
    ):
        raise HTTPException(status_code=401, detail="Authentication required")
    return profile
