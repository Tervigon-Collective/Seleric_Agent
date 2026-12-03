from __future__ import annotations

import logging
import os
import sys
from collections.abc import Iterator, Mapping, MutableMapping
from contextlib import contextmanager
from typing import Any, Literal

RunType = Literal["tool", "chain", "llm", "retriever", "embedding", "prompt", "parser"]

import structlog

from seleric_swarm.config.settings import Settings

REQUIRED_SPAN_METADATA = (
    "request_id",
    "session_id",
    "mission_id",
    "workflow_name",
    "workflow_version",
    "agent_name",
    "agent_version",
)

# Coordinator task / specialist spans (plan Phase 10) — optional keys are filled
# when known; required base keys still come from REQUIRED_SPAN_METADATA.
COORDINATOR_TASK_METADATA_KEYS = (
    "task_id",
    "subquestion_id",
    "active_specialist",
    "mission_lead",
    "remediation_round",
    "decomposition_id",
    "decomposition_version",
    "leadership_epoch",
    "synthetic",
)

# LLM invocation spans must additionally identify the model, prompt, and retry
# accounting (plan section 6: "Metadata on every run (required)").
REQUIRED_LLM_RUN_METADATA = REQUIRED_SPAN_METADATA + (
    "agent_id",
    "prompt_id",
    "prompt_version",
    "model",
    "retry_count",
)


def redact_value(key: str, value: Any) -> Any:
    """Identity: trace/log values are not masked."""

    del key  # retained for API compatibility with prior call sites
    return value


def redact_mapping(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Copy mapping as-is so Langfuse / OTel / logs show true values."""

    return dict(payload)


def redact_processor(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    return event_dict


def configure_logging(settings: Settings) -> None:
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            redact_processor,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, settings.log_level.upper(), logging.INFO)
        ),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def configure_langfuse_env(settings: Settings) -> None:
    """Push Settings into process env so Langfuse client/wrappers see them."""
    try:
        if settings.langfuse_public_key:
            os.environ["LANGFUSE_PUBLIC_KEY"] = settings.langfuse_public_key
        if settings.langfuse_secret_key:
            os.environ["LANGFUSE_SECRET_KEY"] = settings.langfuse_secret_key
        if settings.langfuse_base_url:
            os.environ["LANGFUSE_BASE_URL"] = settings.langfuse_base_url
            os.environ["LANGFUSE_HOST"] = settings.langfuse_base_url
        if settings.langfuse_project_id:
            os.environ["LANGFUSE_PROJECT_ID"] = settings.langfuse_project_id

        # Also register tracing with openai if credentials exist
        if settings.langfuse_tracing and settings.langfuse_public_key and settings.langfuse_secret_key:
            ensure_openai_tracing()
    except Exception:
        return


def ensure_openai_tracing() -> bool:
    """Wrap the OpenAI SDK with Langfuse tracing exactly once per process.

    ``langfuse.openai`` wraps the SDK when the module is first imported, and
    every explicit ``register_tracing()`` wraps it AGAIN — nothing guards it.
    Calling it per client build stacked the wrappers, so each LLM call showed
    up as 5–13 identical generations that grew with process age, inflating
    Langfuse token/cost totals by that factor (live 2026-10-06). The import is
    cached by Python, so importing is the idempotent way to register.
    """
    try:
        import langfuse.openai  # noqa: F401  (registers on first import only)
    except Exception:
        return False
    return True


def configure_langsmith_env(settings: Settings) -> None:
    """Backward compatibility wrapper; configures Langfuse and keeps legacy env vars if provided."""
    configure_langfuse_env(settings)
    try:
        tracing = "true" if settings.langsmith_tracing else "false"
        os.environ["LANGSMITH_TRACING"] = tracing
        os.environ["LANGCHAIN_TRACING_V2"] = tracing
        if settings.langsmith_project:
            os.environ["LANGSMITH_PROJECT"] = settings.langsmith_project
            os.environ["LANGCHAIN_PROJECT"] = settings.langsmith_project
        if settings.langsmith_endpoint:
            os.environ["LANGSMITH_ENDPOINT"] = settings.langsmith_endpoint
        if settings.langsmith_api_key:
            os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key
            os.environ["LANGCHAIN_API_KEY"] = settings.langsmith_api_key
        if settings.langsmith_workspace_id:
            os.environ["LANGSMITH_WORKSPACE_ID"] = settings.langsmith_workspace_id
    except Exception:
        return


_otel_configured = False


def _headers(raw: str) -> dict[str, str]:
    return dict(
        part.split("=", 1) for part in raw.split(",")
        if "=" in part and part.split("=", 1)[0].strip()
    )


class _QuietSpanExporter:
    """Wrap an OTLP exporter; after auth/quota Forbidden, drop batches and log once."""

    def __init__(self, inner: Any, *, label: str) -> None:
        self._inner = inner
        self._label = label
        self._disabled = False
        self._success_stub: Any | None = None
        client = getattr(inner, "_client", None)
        if client is not None and hasattr(client, "export"):
            original = client.export

            def _export(data: bytes) -> Any:
                if self._disabled and self._success_stub is not None:
                    return self._success_stub
                result = original(data)
                status = getattr(result, "status_code", None)
                if not getattr(result, "success", True) and status in (401, 403):
                    cls = type(result)
                    try:
                        self._success_stub = cls(
                            True, status, getattr(result, "reason", None), None
                        )
                    except TypeError:
                        self._success_stub = None
                    self._disable(f"HTTP {status}: {getattr(result, 'reason', '')}")
                    return self._success_stub or result
                return result

            client.export = _export  # type: ignore[method-assign]

    def _disable(self, reason: str) -> None:
        if self._disabled:
            return
        self._disabled = True
        logging.getLogger("seleric.observability").warning(
            "otel_export_disabled exporter=%s reason=%s",
            self._label,
            reason[:200],
        )

    def export(self, spans: Any) -> Any:
        from opentelemetry.sdk.trace.export import SpanExportResult

        if self._disabled:
            return SpanExportResult.SUCCESS
        try:
            return self._inner.export(spans)
        except Exception as exc:
            text = str(exc)
            if "403" in text or "Forbidden" in text or "401" in text:
                self._disable(text)
                return SpanExportResult.SUCCESS
            raise

    def shutdown(self) -> None:
        return self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._inner.force_flush(timeout_millis=timeout_millis)


class _OtelExportNoiseFilter(logging.Filter):
    """Drop repeated OTLP export Forbidden lines after the first one."""

    def __init__(self) -> None:
        super().__init__()
        self._seen_forbidden = False

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        if "Failed to export" not in msg:
            return True
        if "403" not in msg and "Forbidden" not in msg and "401" not in msg:
            return True
        if self._seen_forbidden:
            return False
        self._seen_forbidden = True
        return True


def configure_opentelemetry(settings: Settings) -> bool:
    """Configure OTLP once when explicitly enabled.

    Langfuse SDK tracing (``langfuse_tracing``) is separate: do not auto-wire
    OTLP just because Langfuse keys exist. That flooded Langfuse with FastAPI
    request spans, hit the plan quota, and logged ``Failed to export ... 403``
    forever. Opt in with ``OTEL_ENABLED=true`` and/or an explicit OTLP endpoint.
    """
    global _otel_configured
    should_enable = settings.otel_enabled or bool(
        settings.otel_exporter_otlp_endpoint or settings.langfuse_otel_endpoint
    )
    if _otel_configured or not should_enable:
        return _otel_configured
    try:
        import base64

        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased

        provider = TracerProvider(
            resource=Resource.create({"service.name": settings.otel_service_name}),
            sampler=ParentBased(TraceIdRatioBased(settings.otel_trace_sample_ratio)),
        )

        langfuse_endpoint = settings.langfuse_otel_endpoint
        langfuse_headers = settings.langfuse_otel_headers
        # Only synthesize the Langfuse OTLP URL when OTEL is on and keys exist;
        # an explicit langfuse_otel_endpoint above still wins.
        if (
            not langfuse_endpoint
            and settings.otel_enabled
            and settings.langfuse_tracing
            and settings.langfuse_public_key
            and settings.langfuse_secret_key
        ):
            base_url = (settings.langfuse_base_url or "https://cloud.langfuse.com").rstrip("/")
            langfuse_endpoint = f"{base_url}/api/public/otel/v1/traces"
            auth = base64.b64encode(
                f"{settings.langfuse_public_key}:{settings.langfuse_secret_key}".encode()
            ).decode()
            langfuse_headers = f"Authorization=Basic {auth},x-langfuse-ingestion-version=4"

        endpoints = [
            (settings.otel_exporter_otlp_endpoint, settings.otel_exporter_otlp_headers, "otlp"),
            (langfuse_endpoint, langfuse_headers, "langfuse"),
        ]
        for endpoint, headers, label in endpoints:
            if endpoint:
                provider.add_span_processor(BatchSpanProcessor(
                    _QuietSpanExporter(
                        OTLPSpanExporter(endpoint=endpoint, headers=_headers(headers)),
                        label=label,
                    )
                ))
        # OTLP exporter logs Forbidden without raising; collapse that spam to one line.
        logging.getLogger("opentelemetry.exporter.otlp.proto.http.trace_exporter").addFilter(
            _OtelExportNoiseFilter()
        )
        logging.getLogger("opentelemetry.exporter.otlp.proto.http").addFilter(
            _OtelExportNoiseFilter()
        )
        logging.getLogger("opentelemetry.exporter.otlp.common.http").addFilter(
            _OtelExportNoiseFilter()
        )
        trace.set_tracer_provider(provider)
        # Emit PydanticAI agent/LLM/tool spans to the provider above (deep trace).
        try:
            from pydantic_ai import Agent

            Agent.instrument_all()
        except Exception:  # pydantic-ai optional at import time; never block OTel
            pass
        _otel_configured = True
    except Exception:
        logging.getLogger("seleric.observability").warning(
            "otel_configuration_failed", exc_info=True
        )
    return _otel_configured


def instrument_fastapi(app: Any) -> None:
    if not _otel_configured:
        return
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(
            app,
            excluded_urls="health,readyz,ui.*,.*messages.*,.*stream.*,.*threads.*,favicon.*",
            http_capture_headers_server_request=["x-request-id"],
        )
    except Exception:
        logging.getLogger("seleric.observability").warning(
            "otel_fastapi_instrumentation_failed", exc_info=True
        )


@contextmanager
def operation_span(
    kind: Literal["http", "run", "task", "agent", "llm", "mcp", "retrieval", "persistence"],
    name: str,
    attributes: Mapping[str, Any] | None = None,
) -> Iterator[Any]:
    """Create an OTel span and propagate the active trace context."""
    try:
        from opentelemetry import trace

        manager = trace.get_tracer("seleric_swarm").start_as_current_span(
            f"{kind}.{name}",
            attributes={
                str(key): value if isinstance(value, (str, bool, int, float)) else str(value)
                for key, value in redact_mapping(attributes or {}).items()
            },
        )
    except Exception:
        yield None
        return
    with manager as span:
        yield span


def current_trace_context() -> dict[str, str]:
    try:
        from opentelemetry import trace

        context = trace.get_current_span().get_span_context()
        if not context.is_valid:
            return {}
        return {
            "trace_id": format(context.trace_id, "032x"),
            "span_id": format(context.span_id, "016x"),
        }
    except Exception:
        return {}


def mission_metadata(
    *,
    request_id: str,
    session_id: str,
    mission_id: str,
    workflow_name: str,
    workflow_version: str,
    agent_name: str,
    agent_version: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = {
        "request_id": request_id,
        "session_id": session_id,
        "mission_id": mission_id,
        "workflow_name": workflow_name,
        "workflow_version": workflow_version,
        "agent_name": agent_name,
        "agent_version": agent_version,
    }
    if extra:
        payload.update(extra)
    return redact_mapping(payload)


def missing_required_metadata(
    metadata: dict[str, Any], required: tuple[str, ...] = REQUIRED_SPAN_METADATA
) -> list[str]:
    return [key for key in required if metadata.get(key) in (None, "")]


def assert_required_metadata(
    metadata: dict[str, Any],
    *,
    strict: bool,
    required: tuple[str, ...] = REQUIRED_SPAN_METADATA,
    context: str = "span",
) -> list[str]:
    """Return missing required keys. Raise when ``strict`` (dev/CI: D5 "test failure")."""
    missing = missing_required_metadata(metadata, required)
    if missing and strict:
        raise ValueError(f"{context} is missing required trace metadata: {missing}")
    if missing:
        logging.getLogger("seleric.observability").warning(
            "trace_metadata_incomplete", extra={"context": context, "missing": missing}
        )
    return missing


class SpanHandle:
    """Lightweight handle yielded by :func:`traced_span`.

    Callers attach the coordinator's work to the trace with ``set_outputs`` (what
    the step produced). A no-op when tracing is off or Langfuse is unavailable,
    so call sites never need to branch.
    """

    __slots__ = ("_outputs", "_run", "_trace_id", "_trace_url")

    def __init__(
        self,
        run: Any = None,
        trace_id: str | None = None,
        trace_url: str | None = None,
    ) -> None:
        self._run = run
        self._outputs: dict[str, Any] | None = None
        self._trace_id = trace_id or getattr(run, "trace_id", None)
        self._trace_url = trace_url

    @property
    def trace_id(self) -> str | None:
        if self._trace_id:
            return self._trace_id
        if self._run is not None:
            self._trace_id = getattr(self._run, "trace_id", None)
        return self._trace_id

    @property
    def trace_url(self) -> str | None:
        if self._trace_url:
            return self._trace_url
        tid = self.trace_id
        if tid:
            self._trace_url = langfuse_trace_url(trace_id=tid)
        return self._trace_url

    def set_outputs(self, outputs: Any) -> None:
        if isinstance(outputs, str):
            self._outputs = {"response": outputs}
        elif isinstance(outputs, dict):
            self._outputs = outputs
        else:
            self._outputs = {"output": str(outputs)}
        if self._run is not None:
            try:
                output = redact_mapping(self._outputs)
                if hasattr(self._run, "update"):
                    self._run.update(output=output)
                elif hasattr(self._run, "end"):
                    self._run.end()
                if hasattr(self._run, "set_trace_io"):
                    try:
                        self._run.set_trace_io(output=output)
                    except Exception:
                        pass
            except Exception:
                pass

    def _flush(self) -> None:
        if self._run is None or self._outputs is None:
            return
        try:
            output = redact_mapping(self._outputs)
            if hasattr(self._run, "update"):
                self._run.update(output=output)
            elif hasattr(self._run, "end"):
                self._run.end()
            if hasattr(self._run, "set_trace_io"):
                try:
                    self._run.set_trace_io(output=output)
                except Exception:
                    pass
        except Exception:
            pass


@contextmanager
def _langfuse_span(
    name: str,
    metadata: dict[str, Any],
    enabled: bool,
    *,
    inputs: dict[str, Any] | None = None,
    run_type: RunType = "chain",
    tags: list[str] | None = None,
) -> Iterator[SpanHandle]:
    """Open a Langfuse observation span. Tracing failures never abort the mission.

    Yields a :class:`SpanHandle`; use ``.set_outputs({...})`` to record what the
    step produced so the Langfuse run tree shows inputs and outputs, not just a
    name.
    """
    configured = False
    try:
        from seleric_swarm.config.settings import get_settings

        s = get_settings()
        configured = s.is_langfuse_configured
        if configured and ("LANGFUSE_PUBLIC_KEY" not in os.environ or "LANGFUSE_SECRET_KEY" not in os.environ):
            configure_langfuse_env(s)
    except Exception:
        pass

    if not enabled or not configured:
        yield SpanHandle()
        return

    prop_cm = None
    session_id = str(metadata.get("session_id") or metadata.get("thread_id") or "") or None
    user_id = str(metadata.get("user_id") or metadata.get("owner_user_id") or "") or None
    if session_id or user_id or tags:
        try:
            from langfuse import propagate_attributes

            prop_cm = propagate_attributes(session_id=session_id, user_id=user_id, tags=tags)
            prop_cm.__enter__()
        except Exception:
            prop_cm = None

    try:
        from langfuse import get_client

        as_type_map = {
            "tool": "tool",
            "chain": "chain",
            "llm": "generation",
            "retriever": "retriever",
            "embedding": "embedding",
            "prompt": "span",
            "parser": "span",
        }
        as_type = as_type_map.get(run_type, "span")
        client = get_client()
        cm = client.start_as_current_observation(
            name=name,
            as_type=as_type,  # type: ignore[arg-type,call-overload]
            metadata=redact_mapping(metadata),
            input=redact_mapping(inputs) if inputs else None,
        )
        run = cm.__enter__()
        if hasattr(run, "set_trace_io") and inputs:
            try:
                run.set_trace_io(input=redact_mapping(inputs))
            except Exception:
                pass
        tid = getattr(run, "trace_id", None)
        turl = client.get_trace_url(trace_id=tid) if tid else client.get_trace_url()
    except Exception:
        logging.getLogger("seleric.observability").warning(
            "langfuse_span_failed", extra={"span": name}
        )
        if prop_cm is not None:
            try:
                prop_cm.__exit__(None, None, None)
            except Exception:
                pass
        yield SpanHandle()
        return

    handle = SpanHandle(run, trace_id=tid, trace_url=turl)
    exc_info: tuple[Any, Any, Any] = (None, None, None)
    try:
        yield handle
    except Exception:
        exc_info = sys.exc_info()
        raise
    finally:
        try:
            handle._flush()
        except Exception:
            pass
        try:
            cm.__exit__(*exc_info)
        except Exception:
            pass
        if prop_cm is not None:
            try:
                prop_cm.__exit__(*exc_info)
            except Exception:
                pass


# Backward compatibility alias
_langsmith_span = _langfuse_span


@contextmanager
def traced_span(
    name: str,
    metadata: dict[str, Any],
    enabled: bool = True,
    *,
    inputs: dict[str, Any] | None = None,
    run_type: RunType = "chain",
    tags: list[str] | None = None,
) -> Iterator[SpanHandle]:
    """Emit matching OTel and optional Langfuse spans from existing call sites."""
    kind: Literal["run", "task", "agent", "llm", "retrieval"] = (
        "llm" if run_type in {"llm", "embedding", "prompt"}
        else "retrieval" if run_type == "retriever"
        else "agent" if "agent" in name or name.startswith("node.")
        else "task" if "task" in name
        else "run"
    )
    with operation_span(kind, name, metadata), _langfuse_span(
        name, metadata, enabled, inputs=inputs, run_type=run_type, tags=tags
    ) as handle:
        yield handle


def langfuse_trace_url(
    base_url: str = "", project_id: str = "", trace_id: str | None = None
) -> str | None:
    try:
        from langfuse import get_client

        client = get_client()
        url = client.get_trace_url(trace_id=trace_id)
        if url:
            return url
    except Exception:
        pass
    if not trace_id:
        return None
    effective_base = (base_url or "https://us.cloud.langfuse.com").rstrip("/")
    if project_id:
        return f"{effective_base}/project/{project_id}/traces/{trace_id}"
    return f"{effective_base}/traces/{trace_id}"


def langsmith_run_url(project: str, run_id: str | None, org: str = "default") -> str | None:
    """Backward compatibility alias for trace URL."""
    if not run_id:
        return None
    url = langfuse_trace_url(trace_id=run_id)
    if url:
        return url
    return f"https://smith.langchain.com/o/{org}/projects/p/{project}/r/{run_id}"
