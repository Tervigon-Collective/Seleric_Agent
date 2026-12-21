"""API security — optional API key + per-client rate limiting."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from hmac import compare_digest
from inspect import isawaitable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from seleric_swarm.conversations.contracts import Principal, PrincipalAuthMethod

PrincipalProvider = Callable[[Request], Principal | Awaitable[Principal]]
Authenticator = Callable[[Request], Principal | None | Awaitable[Principal | None]]
TrustedProxyPredicate = Callable[[Request], bool]


def _client_key(request: Request, *, trust_x_forwarded_for: bool = False) -> str:
    api_key = request.headers.get("x-api-key") or ""
    if api_key:
        return f"key:{api_key[:16]}"
    forwarded = request.headers.get("x-forwarded-for") if trust_x_forwarded_for else None
    if forwarded and forwarded.split(",")[0].strip():
        return f"ip:{forwarded.split(',')[0].strip()}"
    if request.client:
        return f"ip:{request.client.host}"
    return "ip:unknown"


_SECRET_PREFIXES = ("/v1/model-settings", "/v1/admin")
_OPS_PREFIXES = ("/v1/bots", "/v1/monitoring", "/v1/notifications", "/v1/causal")


def _forbidden(principal: Principal, path: str, method: str) -> bool:
    """Secrets need user-management. Marketing reads need a business page. Ads writes need attribution."""
    from seleric_swarm.api.access_scope import ADS_MODULES, SCREEN_MODULES

    normalized = path.rstrip("/") or "/"
    scopes = {scope.lower() for scope in principal.scopes}
    if normalized.startswith(_SECRET_PREFIXES):
        return not principal.is_admin
    if normalized.startswith(_OPS_PREFIXES):
        if method.upper() in {"GET", "HEAD"}:
            return not (principal.is_admin or bool(scopes & SCREEN_MODULES))
        return not (principal.is_admin or bool(scopes & ADS_MODULES))
    return False


def _is_exempt(path: str) -> bool:
    normalized = path.rstrip("/") or "/"
    # Office UI static bundle: public assets only; its /v1 calls stay guarded.
    if normalized == "/ui" or normalized.startswith("/ui/"):
        return True
    # Bot webhooks (D-244): the caller has no API key; the per-trigger secret header is checked by the route.
    if normalized.startswith(("/hooks/bots/", "/hooks/hot/")):
        return True
    # D-267 ad creatives for Meta: the route checks the signed, expiring link itself.
    if normalized.startswith("/public/creatives/"):
        return True
    # ChatGPT returns the browser here with no API key. The state value is the secret.
    if normalized in {"/v1/auth/login", "/v1/auth/refresh", "/v1/auth/logout"}:
        return True
    # Schema pages stay open only when nobody has to sign in. With Dashboard
    # login on, they need the same session as the rest of the API.
    if normalized in {"/docs", "/openapi.json", "/redoc"}:
        return _docs_are_public()
    return normalized in {
        "/",
        "/favicon.ico",
        "/health",
        "/readyz",
        "/ready",
        "/v1/voice/dev",
        "/auth/callback",
    }


def _docs_are_public() -> bool:
    try:
        from seleric_swarm.config.settings import get_settings

        return not (get_settings().dashboard_api_url or "").strip()
    except Exception:
        return False


def _identity_header(request: Request, *names: str, default: str) -> str:
    for name in names:
        value = (request.headers.get(name) or "").strip()
        if value:
            return value
    return default.strip()


class SlidingWindowRateLimiter:
    """In-process sliding window limiter (per API worker)."""

    def __init__(self, *, limit: int, window_s: float = 60.0) -> None:
        self.limit = max(1, int(limit))
        self.window_s = float(window_s)
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, *, now: float | None = None) -> tuple[bool, int, int]:
        """Return (allowed, remaining, retry_after_s)."""
        ts = now if now is not None else time.monotonic()
        q = self._hits[key]
        cutoff = ts - self.window_s
        while q and q[0] <= cutoff:
            q.popleft()
        if len(q) >= self.limit:
            retry = int(max(1, self.window_s - (ts - q[0])))
            return False, 0, retry
        q.append(ts)
        return True, self.limit - len(q), 0


class ApiSecurityMiddleware(BaseHTTPMiddleware):
    """Enforce optional API key and rate limits on mutating / mission routes."""

    def __init__(
        self,
        app: Callable,
        *,
        api_key: str = "",
        rate_limit_per_minute: int = 60,
        rate_limit_enabled: bool = True,
        default_workspace_id: str = "default",
        default_user_id: str = "default",
        trust_x_forwarded_for: bool = False,
        trust_identity_headers: bool = False,
        principal_provider: PrincipalProvider | None = None,
        authenticator: Authenticator | None = None,
        trusted_proxy: TrustedProxyPredicate | None = None,
    ) -> None:
        super().__init__(app)
        self.api_key = (api_key or "").strip()
        self.rate_limit_enabled = rate_limit_enabled and rate_limit_per_minute > 0
        self.limiter = SlidingWindowRateLimiter(limit=rate_limit_per_minute, window_s=60.0)
        self.default_workspace_id = default_workspace_id
        self.default_user_id = default_user_id
        self.trust_x_forwarded_for = trust_x_forwarded_for
        self.trust_identity_headers = trust_identity_headers
        self.principal_provider = principal_provider
        self.authenticator = authenticator
        self.trusted_proxy = trusted_proxy

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        path = request.url.path
        if _is_exempt(path) or request.method == "OPTIONS":
            return await call_next(request)

        candidate_principal: Principal | None = None
        if self.principal_provider is not None:
            provided_principal = self.principal_provider(request)
            if isawaitable(provided_principal):
                provided_principal = await provided_principal
            if isinstance(provided_principal, Principal):
                candidate_principal = provided_principal

        if self.authenticator is not None:
            candidate = self.authenticator(request)
            if isawaitable(candidate):
                candidate = await candidate
            if isinstance(candidate, Principal):
                candidate_principal = candidate
        # Prefer live settings so .env loaded after import still applies.
        api_key = self.api_key
        workspace_id = self.default_workspace_id
        user_id = self.default_user_id
        trust_identity_headers = self.trust_identity_headers
        try:
            from seleric_swarm.config.settings import get_settings

            settings = get_settings()
            api_key = (settings.api_key or "").strip() or api_key
        except Exception:  # noqa: S110 - fall back to the boot-time key on any settings error
            pass

        provided = (request.headers.get("x-api-key") or "").strip()
        auth = (request.headers.get("authorization") or "").strip()
        bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        external_authenticated = bool(
            candidate_principal is not None and candidate_principal.authenticated
        )
        # A room grant is the signed-in person for that voice thread. It is not
        # the shared key, and it is refused on every other route.
        if not external_authenticated and bearer:
            from seleric_swarm.voice.grant import grant_secret, principal_from_grant

            granted = principal_from_grant(
                bearer, secret=grant_secret(), path=path, method=request.method
            )
            if granted is not None:
                candidate_principal = granted
                external_authenticated = True
        configured_authenticator = (
            self.principal_provider is not None or self.authenticator is not None
        )
        api_key_ok = bool(
            api_key
            and (
                (provided and compare_digest(provided.encode(), api_key.encode()))
                or (bearer and compare_digest(bearer.encode(), api_key.encode()))
            )
        )
        # A configured user login is the only session. The shared key must not
        # stand in for a person, or anyone who still has the old browser key
        # skips Dashboard roles and lands as the default user.
        if configured_authenticator:
            api_key_ok = False
        authenticated = external_authenticated or (
            not configured_authenticator and (not api_key or api_key_ok)
        )

        # Identity headers are trusted-proxy inputs, not authentication. They never
        # apply once Dashboard login is the session: a header must not rewrite
        # who that person is or which role they have.
        trusted_identity_source = (
            not configured_authenticator
            and trust_identity_headers
            and (self.trusted_proxy is None or self.trusted_proxy(request))
        )
        if authenticated and trusted_identity_source:
            workspace_id = _identity_header(
                request,
                "x-workspace-id",
                "x-seleric-workspace-id",
                default=workspace_id,
            )
            user_id = _identity_header(
                request,
                "x-user-id",
                "x-seleric-user-id",
                default=user_id,
            )
        workspace_id = workspace_id.strip() or "default"
        user_id = user_id.strip() or "default"
        principal_id = (
            _identity_header(request, "x-principal-id", default=user_id)
            if authenticated and trusted_identity_source
            else user_id
        )
        roles = {
            role.strip().lower()
            for role in (
                _identity_header(request, "x-roles", "x-seleric-roles", default="")
                if authenticated and trusted_identity_source
                else ""
            ).split(",")
            if role.strip()
        }
        request.state.principal = (
            candidate_principal
            if external_authenticated
            else Principal(
                principal_id=principal_id,
                workspace_id=workspace_id,
                user_id=user_id,
                authenticated=authenticated,
                auth_method=(
                    PrincipalAuthMethod.SHARED_API_KEY
                    if api_key and authenticated
                    else PrincipalAuthMethod.SERVICE
                    if authenticated
                    else PrincipalAuthMethod.ANONYMOUS
                ),
                roles=roles,
            )
        )

        # A configured external authenticator is also fail-closed: merely returning
        # a Principal object is not proof of authentication.
        if not authenticated:
            return JSONResponse(
                status_code=401,
                content={
                    "detail": (
                        "Authentication required"
                        if configured_authenticator or not api_key
                        else "Missing or invalid API key"
                    )
                },
                headers={"WWW-Authenticate": "Bearer"},
            )

        principal = request.state.principal
        if _forbidden(principal, path, request.method):
            return JSONResponse(
                status_code=403,
                content={"detail": "You don't have permission for that."},
            )

        return await self._rate_limited(request, call_next, path=path)

    async def _rate_limited(self, request: Request, call_next: Callable, *, path: str) -> Response:
        if _is_exempt(path) or request.method == "OPTIONS":
            return await call_next(request)
        if self.rate_limit_enabled:
            key = _client_key(request, trust_x_forwarded_for=self.trust_x_forwarded_for)
            ok, remaining, retry_after = self.limiter.allow(key)
            if not ok:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Rate limit exceeded", "retry_after_s": retry_after},
                    headers={
                        "Retry-After": str(retry_after),
                        "X-RateLimit-Limit": str(self.limiter.limit),
                        "X-RateLimit-Remaining": "0",
                    },
                )
            response = await call_next(request)
            response.headers["X-RateLimit-Limit"] = str(self.limiter.limit)
            response.headers["X-RateLimit-Remaining"] = str(remaining)
            return response

        return await call_next(request)
