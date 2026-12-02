"""Single source of LLM reliability: classify, cool down, retry/wait, and fall back.

Helpers (``LLMGateway``) and the agent/bots pydantic-ai bridge both decide
*whether / which / when* to call a model here. Provider I/O stays in adapters;
this module never opens an HTTP connection.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

from seleric_swarm.llm.circuit_breaker import CircuitBreaker
from seleric_swarm.llm.errors import LLMError, LLMErrorCode
from seleric_swarm.llm.model_spec import ModelSpec

logger = logging.getLogger(__name__)

T = TypeVar("T")

# Cooldown policy (seconds). Shared by gateway breakers' sibling (ModelHealth) and
# the agent bridge — previously duplicated in agent/model_health.py.
COOLDOWN_RATE_LIMITED_S = 45.0
COOLDOWN_RATE_LIMITED_MAX_S = float(os.getenv("AGENT_LLM_429_COOLDOWN_MAX_S", "600"))
COOLDOWN_TIMEOUT_S = 90.0
COOLDOWN_SERVER_ERROR_S = 30.0
COOLDOWN_UNAVAILABLE_S = 300.0  # auth / out of credits

# Same-request wait after the whole chain fails transiently (PatientModel budget).
LLM_WAIT_BUDGET_S = float(os.getenv("AGENT_LLM_WAIT_BUDGET_S", "60"))
_MAX_SINGLE_WAIT_S = 20.0
_MIN_WAIT_S = 2.0

_OVERLOAD_MARKERS = ("overloaded", "server busy", "high demand", "temporarily unavailable", "capacity")


def _causes(exc: BaseException) -> list[BaseException]:
    if isinstance(exc, BaseExceptionGroup):
        return [c for sub in exc.exceptions for c in _causes(sub)]
    return [exc]


def _status_code(exc: BaseException) -> int | None:
    code = getattr(exc, "status_code", None)
    return int(code) if isinstance(code, int) else None


def _message(exc: BaseException) -> str:
    return str(getattr(exc, "message", None) or exc).lower()


def is_overload_error(exc: BaseException) -> bool:
    """OpenAI (and peers) sometimes return a bare APIError with no HTTP status for overload."""
    text = _message(exc)
    return any(m in text for m in _OVERLOAD_MARKERS)


def normalize_error(exc: BaseException) -> LLMError:
    """Map any provider / SDK exception to a typed ``LLMError``.

    Bare ``openai.APIError`` with an overloaded / busy message is retryable
    ``UNAVAILABLE`` — that is the gap that let Marketing bot runs die without
    PatientModel waiting or the gateway falling back.
    """
    if isinstance(exc, LLMError):
        return exc

    # Lazy import so unit tests without openai still import this module.
    try:
        from openai import (
            APIConnectionError,
            APIError,
            APIStatusError,
            APITimeoutError,
            AuthenticationError,
            RateLimitError,
        )
    except ImportError:  # pragma: no cover
        APIConnectionError = APIError = APIStatusError = APITimeoutError = AuthenticationError = RateLimitError = ()  # type: ignore[misc, assignment]

    if AuthenticationError and isinstance(exc, AuthenticationError):
        return LLMError(LLMErrorCode.AUTH, str(exc), retryable=False)
    if RateLimitError and isinstance(exc, RateLimitError):
        return LLMError(LLMErrorCode.RATE_LIMIT, str(exc), retryable=True)
    if APITimeoutError and isinstance(exc, APITimeoutError):
        return LLMError(LLMErrorCode.TIMEOUT, str(exc), retryable=True)
    if APIConnectionError and isinstance(exc, APIConnectionError):
        return LLMError(LLMErrorCode.UNAVAILABLE, str(exc), retryable=True)
    if APIStatusError and isinstance(exc, APIStatusError):
        status = exc.status_code
        if status == 429 or is_overload_error(exc):
            return LLMError(LLMErrorCode.RATE_LIMIT if status == 429 else LLMErrorCode.UNAVAILABLE, str(exc), retryable=True)
        retryable = status in {408, 409} or status >= 500
        code = LLMErrorCode.UNAVAILABLE if retryable else LLMErrorCode.BAD_REQUEST
        return LLMError(code, str(exc), retryable=retryable)
    # Bare APIError (no status) — e.g. "Our servers are currently overloaded."
    if APIError and isinstance(exc, APIError) and is_overload_error(exc):
        return LLMError(LLMErrorCode.UNAVAILABLE, str(exc), retryable=True)
    if is_overload_error(exc):
        return LLMError(LLMErrorCode.UNAVAILABLE, str(exc), retryable=True)
    return LLMError(LLMErrorCode.UNAVAILABLE, str(exc), retryable=False)


def is_retryable(exc: BaseException) -> bool:
    """Adapter / tenacity predicate: should this single-model attempt be retried?"""
    if isinstance(exc, LLMError):
        return exc.retryable
    normalized = normalize_error(exc)
    if normalized.retryable:
        return True
    status = _status_code(exc)
    if status in {408, 409, 429} or (status is not None and status >= 500):
        return True
    name = type(exc).__name__.lower()
    if "timeout" in name or "connection" in name or "ratelimit" in name:
        return True
    return is_overload_error(exc)


def is_transient(exc: BaseException) -> bool:
    """Chain-level: something in the failure can heal by waiting / trying another model.

    Auth / credit / other 4xx are permanent for this request. Overload, 429, 5xx,
    timeouts, cooldown skips, and retryable ``LLMError`` are transient.
    """
    for c in _causes(exc):
        if isinstance(c, LLMError):
            if c.retryable:
                return True
            continue
        status = _status_code(c)
        if status == 429 or (status is not None and status >= 500):
            return True
        if status in (401, 402, 403, 400):
            continue
        if is_overload_error(c):
            return True
        # ModelAPIError / cooldown skip / timeout wrappers (imported lazily for agent path).
        type_name = type(c).__name__
        if type_name in ("ModelAPIError", "StreamStalled") or "timeout" in type_name.lower():
            # A ModelHTTPError with non-retryable 4xx was already skipped above via status.
            if status is not None and 400 <= status < 500 and status != 429:
                continue
            return True
        if is_retryable(c) and status is None:
            return True
    return False


def cooldown_seconds(exc: BaseException) -> float:
    """How long to cool a model after this failure (0 = do not cool)."""
    status = _status_code(exc)
    if status == 429:
        return COOLDOWN_RATE_LIMITED_S
    if status is not None and status >= 500:
        return COOLDOWN_SERVER_ERROR_S
    if status in (401, 402, 403):
        return COOLDOWN_UNAVAILABLE_S
    if status is not None and 400 <= status < 500:
        return 0.0
    if isinstance(exc, LLMError):
        if exc.code == LLMErrorCode.RATE_LIMIT:
            return COOLDOWN_RATE_LIMITED_S
        if exc.code == LLMErrorCode.AUTH:
            return COOLDOWN_UNAVAILABLE_S
        if exc.code in (LLMErrorCode.TIMEOUT, LLMErrorCode.UNAVAILABLE) or exc.retryable:
            return COOLDOWN_SERVER_ERROR_S if is_overload_error(exc) else COOLDOWN_TIMEOUT_S
        return 0.0
    if is_overload_error(exc):
        return COOLDOWN_SERVER_ERROR_S
    return COOLDOWN_TIMEOUT_S


def retry_after_hint(exc: BaseException) -> float | None:
    headers = getattr(exc, "headers", None) or {}
    raw = next((v for k, v in headers.items() if str(k).lower() == "retry-after"), None)
    try:
        return float(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


class ModelHealth:
    """Per-model cooldown store. Prefer trying a ready model over re-hitting a hot one."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._until: dict[str, float] = {}
        self._known: set[str] = set()
        self._strikes: dict[str, int] = {}

    def register(self, key: str) -> None:
        self._known.add(key)

    def cool(self, key: str, seconds: float) -> None:
        self._until[key] = self._clock() + seconds

    def recover(self, key: str) -> None:
        self._until.pop(key, None)
        self._strikes.pop(key, None)

    def rate_limited(self, key: str, base: float, hint: float | None = None) -> float:
        strikes = self._strikes.get(key, 0) + 1
        self._strikes[key] = strikes
        seconds = min(base * 2 ** (strikes - 1), max(base, COOLDOWN_RATE_LIMITED_MAX_S))
        return max(seconds, hint or 0.0)

    def record_failure(self, key: str, exc: BaseException) -> None:
        seconds = cooldown_seconds(exc)
        status = _status_code(exc)
        if status == 429 or (isinstance(exc, LLMError) and exc.code == LLMErrorCode.RATE_LIMIT):
            seconds = self.rate_limited(key, seconds or COOLDOWN_RATE_LIMITED_S, retry_after_hint(exc))
        if seconds:
            self.cool(key, seconds)

    def _cooling(self, key: str) -> bool:
        return self._until.get(key, 0.0) > self._clock()

    def should_skip(self, key: str) -> bool:
        if not self._cooling(key):
            return False
        return any(not self._cooling(other) for other in self._known if other != key)

    def seconds_until_any_ready(self) -> float:
        now = self._clock()
        remaining = [self._until.get(k, 0.0) - now for k in self._known]
        return max(0.0, min(remaining, default=0.0))


# Process-wide health for the agent loop bridge (one chain per process).
MODEL_HEALTH = ModelHealth()


def wait_seconds(health: ModelHealth, *, started: float, attempt: int, budget_s: float,
                 clock: Callable[[], float] = time.monotonic) -> float | None:
    """Seconds to sleep before re-trying the same request, or None if the budget is spent."""
    left = budget_s - (clock() - started)
    if left <= 0:
        return None
    wait = health.seconds_until_any_ready() or _MIN_WAIT_S * (2**attempt)
    return max(_MIN_WAIT_S, min(wait, _MAX_SINGLE_WAIT_S, left))


async def route(
    models: list[ModelSpec],
    call: Callable[[ModelSpec], Awaitable[T]],
    *,
    breakers: dict[str, CircuitBreaker] | None = None,
    supports: Callable[[ModelSpec], bool] | None = None,
) -> T:
    """Try models in priority order; skip open circuits; fall through on retryable errors."""
    if not models:
        raise LLMError(LLMErrorCode.UNAVAILABLE, "No models configured in llm_service routing table", retryable=True)
    ordered = sorted(models, key=lambda m: m.priority)
    gates = breakers if breakers is not None else {m.id: CircuitBreaker() for m in ordered}
    last_error: LLMError | None = None
    first_candidate: str | None = None
    for spec in ordered:
        if supports is not None and not supports(spec):
            continue
        gate = gates.setdefault(spec.id, CircuitBreaker())
        if not gate.allow():
            continue
        if first_candidate is None:
            first_candidate = spec.id
        try:
            result = await call(spec)
        except LLMError as exc:
            gate.record_failure()
            logger.warning(
                "llm_service.model_failed model=%s code=%s retryable=%s",
                spec.id, exc.code, exc.retryable,
            )
            last_error = exc
            if not exc.retryable:
                raise
            continue
        except Exception as exc:
            gate.record_failure()
            normalized = normalize_error(exc)
            logger.warning(
                "llm_service.model_failed model=%s code=%s retryable=%s",
                spec.id, normalized.code, normalized.retryable,
            )
            last_error = normalized
            if not normalized.retryable:
                raise normalized from exc
            continue
        gate.record_success()
        if spec.id != first_candidate:
            logger.info("llm_service.fallback_served model=%s", spec.id)
        return result
    if last_error is not None:
        raise last_error
    raise LLMError(
        LLMErrorCode.UNAVAILABLE,
        "No capable/healthy model available in the llm_service routing table",
        retryable=True,
    )
