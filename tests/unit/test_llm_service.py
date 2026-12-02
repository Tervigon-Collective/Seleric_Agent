"""Shared llm.service reliability: overloaded classification, health, fallback routing."""

from __future__ import annotations

import pytest

from seleric_swarm.llm.circuit_breaker import CircuitBreaker
from seleric_swarm.llm.errors import LLMError, LLMErrorCode
from seleric_swarm.llm.model_spec import ModelSpec
from seleric_swarm.llm.service import (
    COOLDOWN_SERVER_ERROR_S,
    ModelHealth,
    is_overload_error,
    is_retryable,
    is_transient,
    normalize_error,
    route,
    wait_seconds,
)


class _FakeAPIError(Exception):
    """Stand-in for openai.APIError without importing openai shapes in every assert."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code


def test_overloaded_bare_api_error_is_retryable_unavailable():
    exc = _FakeAPIError("Our servers are currently overloaded. Please try again later.")
    assert is_overload_error(exc)
    err = normalize_error(exc)
    assert err.code == LLMErrorCode.UNAVAILABLE and err.retryable
    assert is_retryable(exc) and is_transient(exc)


def test_normalize_preserves_typed_llm_error():
    err = LLMError(LLMErrorCode.BAD_REQUEST, "nope", retryable=False)
    assert normalize_error(err) is err
    assert not is_transient(err)


def test_health_skips_cooling_model_when_another_is_ready():
    clock = {"now": 1000.0}
    health = ModelHealth(lambda: clock["now"])
    health.register("a")
    health.register("b")
    health.cool("a", 45.0)
    assert health.should_skip("a") and not health.should_skip("b")
    clock["now"] += 46.0
    assert not health.should_skip("a")


def test_record_failure_cools_overload_briefly():
    health = ModelHealth()
    health.register("m")
    health.record_failure("m", _FakeAPIError("overloaded"))
    assert health.should_skip("m") is False  # only one known model → never skip
    assert health.seconds_until_any_ready() == pytest.approx(COOLDOWN_SERVER_ERROR_S, abs=1.0)


def test_wait_seconds_respects_budget():
    clock = {"now": 0.0}
    health = ModelHealth(lambda: clock["now"])
    health.register("a")
    health.cool("a", 30.0)
    assert wait_seconds(health, started=0.0, attempt=0, budget_s=60.0, clock=lambda: clock["now"]) == 20.0
    assert wait_seconds(health, started=0.0, attempt=0, budget_s=5.0, clock=lambda: 6.0) is None


@pytest.mark.asyncio
async def test_route_falls_back_on_retryable_and_on_raw_overload():
    calls: list[str] = []

    async def call(spec: ModelSpec):
        calls.append(spec.id)
        if spec.id == "primary":
            raise _FakeAPIError("Our servers are currently overloaded. Please try again later.")
        return f"ok:{spec.id}"

    out = await route(
        [ModelSpec(id="primary", priority=0), ModelSpec(id="backup", priority=1)],
        call,
        breakers={"primary": CircuitBreaker(), "backup": CircuitBreaker()},
    )
    assert out == "ok:backup"
    assert calls == ["primary", "backup"]


@pytest.mark.asyncio
async def test_route_does_not_fall_back_on_non_retryable():
    async def call(spec: ModelSpec):
        raise LLMError(LLMErrorCode.BAD_REQUEST, "bad", retryable=False)

    with pytest.raises(LLMError) as ei:
        await route([ModelSpec(id="primary", priority=0), ModelSpec(id="backup", priority=1)], call)
    assert ei.value.code == LLMErrorCode.BAD_REQUEST
