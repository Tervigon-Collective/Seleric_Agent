"""Pydantic-ai bridge over ``llm.service`` reliability.

Cooldown, transient classification, and wait budget live in ``seleric_swarm.llm.service``.
This module only wraps OpenAIChatModel / FallbackModel so tool-calling and streaming
still work, while every skip / cool / wait decision goes through the shared service.
"""

from __future__ import annotations

import asyncio
import contextvars
import os
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import structlog
from pydantic_ai.exceptions import (
    FallbackExceptionGroup,
    ModelAPIError,
    ModelHTTPError,
    UnexpectedModelBehavior,
)
from pydantic_ai.messages import ModelResponse, ModelResponseStreamEvent, TextPart, ToolCallPart
from pydantic_ai.models import StreamedResponse
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.wrapper import WrapperModel

from seleric_swarm.llm.service import (
    COOLDOWN_RATE_LIMITED_MAX_S,
    COOLDOWN_RATE_LIMITED_S,
    COOLDOWN_SERVER_ERROR_S,
    COOLDOWN_TIMEOUT_S,
    COOLDOWN_UNAVAILABLE_S,
    LLM_WAIT_BUDGET_S,
    MODEL_HEALTH,
    ModelHealth,
    cooldown_seconds,
    is_transient,
    normalize_error,
    retry_after_hint,
    wait_seconds,
)

_log = structlog.get_logger()

# Re-exports so existing tests / imports keep working.
AGENT_LLM_WAIT_BUDGET_S = LLM_WAIT_BUDGET_S
cooldown_for = cooldown_seconds  # name used by unit tests

# Wall-clock cap on ONE model request (agent-loop specific transport concern).
# High thinking (gpt-5-mini) often needs >60s before the first token; 180 keeps the per-request
# gate below AGENT_LLM_TIMEOUT_S / mission budget without false LLM_UNAVAILABLE (2026-12-06).
AGENT_LLM_REQUEST_CAP_S = float(os.getenv("AGENT_LLM_REQUEST_CAP_S", "300"))
AGENT_LLM_STALL_CAP_S = float(os.getenv("AGENT_LLM_STALL_CAP_S", "30"))
LIVE_STREAM: contextvars.ContextVar[bool] = contextvars.ContextVar("seleric_live_stream", default=False)


class StreamStalled(ModelAPIError):
    """A live stream broke after it had opened (stall, dropped connection). The loop redoes the turn unstreamed."""


def _spent_without_output(response: Any) -> bool:
    if getattr(response, "finish_reason", None) != "length":
        return False
    return not any(
        isinstance(part, ToolCallPart) or (isinstance(part, TextPart) and part.content.strip())
        for part in getattr(response, "parts", [])
    )


def _as_model_api_error(model_name: str, exc: BaseException) -> ModelAPIError:
    """Wrap provider errors so FallbackModel / PatientModel always see a ModelAPIError."""
    if isinstance(exc, ModelAPIError):
        return exc
    normalized = normalize_error(exc)
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return ModelHTTPError(status, model_name, body={"message": normalized.message})
    return ModelAPIError(model_name, normalized.message)


class HealthGatedChatModel(OpenAIChatModel):
    """``OpenAIChatModel`` that fails instantly while cooling down (via llm.service health)."""

    def __init__(
        self,
        model_name: str,
        *,
        health: ModelHealth,
        health_key: str,
        request_cap_s: float | None = None,
        **kwargs: Any,
    ):
        super().__init__(model_name, **kwargs)
        self._health = health
        self._health_key = health_key
        self._request_cap_s = request_cap_s
        health.register(health_key)

    def _gate(self) -> None:
        if self._health.should_skip(self._health_key):
            raise ModelAPIError(self.model_name, "skipped: model is cooling down after a failure")

    def _record_failure(self, exc: BaseException) -> None:
        self._health.record_failure(self._health_key, exc)

    async def request(self, *args: Any, **kwargs: Any) -> Any:
        self._gate()
        try:
            response = await self._capped(super().request(*args, **kwargs))
            if _spent_without_output(response):
                raise ModelAPIError(self.model_name, "hit its token limit before producing any output")
        except ModelAPIError as exc:
            self._record_failure(exc)
            raise
        except UnexpectedModelBehavior as exc:
            wrapped = ModelAPIError(self.model_name, f"malformed response: {exc}")
            self._record_failure(wrapped)
            raise wrapped from exc
        except Exception as exc:
            # Bare openai.APIError (overloaded) and peers → ModelAPIError so the
            # fallback chain and PatientModel treat them as transient.
            wrapped = _as_model_api_error(self.model_name, exc)
            self._record_failure(exc)
            raise wrapped from exc
        self._health.recover(self._health_key)
        return response

    async def _capped(self, call: Awaitable[Any]) -> Any:
        cap = AGENT_LLM_REQUEST_CAP_S if self._request_cap_s is None else self._request_cap_s
        if cap <= 0:
            return await call
        try:
            return await asyncio.wait_for(call, timeout=cap)
        except TimeoutError as exc:
            raise ModelAPIError(self.model_name, f"no response within {cap:.0f}s") from exc

    @asynccontextmanager
    async def request_stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        self._gate()
        try:
            async with super().request_stream(*args, **kwargs) as streamed:
                yield streamed
        except ModelAPIError as exc:
            self._record_failure(exc)
            raise
        except Exception as exc:
            wrapped = _as_model_api_error(self.model_name, exc)
            self._record_failure(exc)
            raise wrapped from exc
        self._health.recover(self._health_key)


class ProviderGatedModel(WrapperModel):
    """Wrap any pydantic-ai model so provider failures become ``ModelAPIError``.

    ``FallbackModel`` only falls through on ``ModelAPIError`` by default. ChatGPT's
    Responses path raises bare ``openai.APIError`` (e.g. subscription sharing quota),
    which used to abort the chain before Azure / Claude backups ran. Azure already
    goes through ``HealthGatedChatModel``; this is the same gate for the other providers.
    """

    def __init__(
        self,
        wrapped: Any,
        *,
        health: ModelHealth,
        health_key: str,
    ) -> None:
        super().__init__(wrapped)
        self._health = health
        self._health_key = health_key
        health.register(health_key)

    def _gate(self) -> None:
        if self._health.should_skip(self._health_key):
            raise ModelAPIError(self.model_name, "skipped: model is cooling down after a failure")

    async def request(self, *args: Any, **kwargs: Any) -> Any:
        self._gate()
        try:
            response = await self.wrapped.request(*args, **kwargs)
        except ModelAPIError as exc:
            self._health.record_failure(self._health_key, exc)
            raise
        except Exception as exc:
            wrapped = _as_model_api_error(self.model_name, exc)
            self._health.record_failure(self._health_key, exc)
            raise wrapped from exc
        self._health.recover(self._health_key)
        return response

    @asynccontextmanager
    async def request_stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        self._gate()
        try:
            async with self.wrapped.request_stream(*args, **kwargs) as streamed:
                yield streamed
        except ModelAPIError as exc:
            self._health.record_failure(self._health_key, exc)
            raise
        except Exception as exc:
            wrapped = _as_model_api_error(self.model_name, exc)
            self._health.record_failure(self._health_key, exc)
            raise wrapped from exc
        self._health.recover(self._health_key)


class PatientModel(WrapperModel):
    """Retries the SAME model request when the whole chain failed transiently (llm.service policy)."""

    def __init__(
        self,
        wrapped: Any,
        *,
        health: ModelHealth = MODEL_HEALTH,
        budget_s: float | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(wrapped)
        self._health = health
        self._budget_s = LLM_WAIT_BUDGET_S if budget_s is None else budget_s
        self._sleep = sleep
        self._clock = clock

    async def _wait_or_raise(self, exc: BaseException, started: float, attempt: int) -> None:
        if not is_transient(exc):
            raise exc
        wait = wait_seconds(self._health, started=started, attempt=attempt, budget_s=self._budget_s, clock=self._clock)
        if wait is None:
            raise exc
        _log.warning("llm_chain_unavailable_waiting", wait_s=round(wait, 1), attempt=attempt + 1)
        await self._sleep(wait)

    def _catchable(self, exc: BaseException) -> bool:
        return isinstance(exc, (ModelAPIError, FallbackExceptionGroup)) or is_transient(exc)

    async def request(self, *args: Any, **kwargs: Any) -> Any:
        started, attempt = self._clock(), 0
        while True:
            try:
                return await self.wrapped.request(*args, **kwargs)
            except Exception as exc:
                if not self._catchable(exc):
                    raise
                await self._wait_or_raise(exc, started, attempt)
                attempt += 1

    @asynccontextmanager
    async def request_stream(
        self, messages: Any, model_settings: Any, model_request_parameters: Any, run_context: Any = None
    ) -> AsyncIterator[Any]:
        if not LIVE_STREAM.get():
            response = await self.request(messages, model_settings, model_request_parameters)
            yield ReplayedStreamedResponse(model_request_parameters=model_request_parameters, response=response)
            return
        started, attempt = self._clock(), 0
        while True:
            stack = AsyncExitStack()
            try:
                inner = await stack.enter_async_context(
                    self.wrapped.request_stream(messages, model_settings, model_request_parameters, run_context)
                )
                events = inner.__aiter__()
                first = await _first_event(events, AGENT_LLM_REQUEST_CAP_S)
                break
            except Exception as exc:
                await stack.aclose()
                if isinstance(exc, UnexpectedModelBehavior):
                    exc = ModelAPIError("stream", f"malformed response: {exc}")
                elif not self._catchable(exc):
                    raise
                else:
                    exc = _as_model_api_error("stream", exc) if not isinstance(exc, (ModelAPIError, FallbackExceptionGroup)) else exc
                await self._wait_or_raise(exc, started, attempt)
                attempt += 1
        try:
            yield _LiveStream(inner, events, first, AGENT_LLM_STALL_CAP_S)
        finally:
            await stack.aclose()


_NO_EVENT = object()


async def _first_event(events: AsyncIterator[Any], cap_s: float) -> Any:
    try:
        return await asyncio.wait_for(events.__anext__(), timeout=cap_s) if cap_s > 0 else await events.__anext__()
    except StopAsyncIteration:
        return _NO_EVENT
    except TimeoutError as exc:
        raise ModelAPIError("stream", f"no first token within {cap_s:.0f}s") from exc


class _LiveStream:
    def __init__(self, inner: Any, events: AsyncIterator[Any], first: Any, stall_cap_s: float) -> None:
        self._inner, self._events, self._first, self._cap = inner, events, first, stall_cap_s

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def __aiter__(self) -> AsyncIterator[Any]:
        return self._iterate()

    async def _iterate(self) -> AsyncIterator[Any]:
        if self._first is _NO_EVENT:
            return
        yield self._first
        while True:
            try:
                event = await asyncio.wait_for(self._events.__anext__(), timeout=self._cap) if self._cap > 0 \
                    else await self._events.__anext__()
            except StopAsyncIteration:
                return
            except TimeoutError as exc:
                raise StreamStalled("stream", f"no output for {self._cap:.0f}s mid-answer") from exc
            except Exception as exc:
                raise StreamStalled("stream", f"stream broke: {type(exc).__name__}: {exc}") from exc
            yield event


@dataclass
class ReplayedStreamedResponse(StreamedResponse):
    response: ModelResponse | None = None

    def __post_init__(self) -> None:
        assert self.response is not None
        self._usage = self.response.usage
        self.provider_response_id = self.response.provider_response_id
        self.provider_details = self.response.provider_details
        self.finish_reason = self.response.finish_reason
        self.metadata = self.response.metadata

    async def _get_event_iterator(self) -> AsyncIterator[ModelResponseStreamEvent]:
        assert self.response is not None
        for index, part in enumerate(self.response.parts):
            yield self._parts_manager.handle_part(vendor_part_id=index, part=part)

    async def close_stream(self) -> None:
        pass

    @property
    def model_name(self) -> str:
        assert self.response is not None
        return self.response.model_name or ""

    @property
    def provider_name(self) -> str | None:
        assert self.response is not None
        return self.response.provider_name

    @property
    def provider_url(self) -> str | None:
        assert self.response is not None
        return self.response.provider_url

    @property
    def timestamp(self) -> datetime:
        assert self.response is not None
        return self.response.timestamp
