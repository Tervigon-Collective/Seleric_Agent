"""LLM Gateway: thin facade over ``llm.service`` for helper / complete() callers.

Wraps a real ``LLMPort`` and, for each request, tries a priority-ordered list of
``ModelSpec`` candidates. Transient retries for a single model stay in the
adapter; model-to-model fallback, circuit breaking, and overloaded classification
live in ``llm.service`` so the agent bridge uses the same policy.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TypeVar

from pydantic import BaseModel

from seleric_swarm.llm.circuit_breaker import CircuitBreaker
from seleric_swarm.llm.model_spec import ModelSpec
from seleric_swarm.llm.port import LLMPort, LLMRequest, LLMResponse, StructuredLLMResponse
from seleric_swarm.llm.service import route

T = TypeVar("T", bound=BaseModel)
R = TypeVar("R")


class LLMGateway:
    def __init__(self, inner: LLMPort, models: list[ModelSpec]) -> None:
        if not models:
            raise ValueError("LLMGateway requires at least one ModelSpec")
        self._inner = inner
        self._models = sorted(models, key=lambda m: m.priority)
        # Exposed for existing unit tests that poke breaker thresholds.
        self._breakers = {m.id: CircuitBreaker() for m in self._models}

    async def _route(self, request: LLMRequest, call: Callable[[LLMRequest], Awaitable[R]]) -> R:
        async def attempt(spec: ModelSpec) -> R:
            routed = request.model_copy(
                # a caller's explicit timeout wins: the 15 s fallback cap timed out every gpt-5-mini bot extraction (12-07)
                update={"model": spec.id, "timeout_s": request.timeout_s if "timeout_s" in request.model_fields_set
                        else spec.timeout_s or request.timeout_s}
            )
            return await call(routed)

        return await route(
            self._models,
            attempt,
            breakers=self._breakers,
            supports=lambda spec: spec.supports(request),
        )

    async def complete(self, request: LLMRequest) -> LLMResponse:
        return await self._route(request, self._inner.complete)

    async def complete_structured(self, request: LLMRequest, schema: type[T]) -> StructuredLLMResponse:
        return await self._route(request, lambda r: self._inner.complete_structured(r, schema))
