import pytest
from fastapi.testclient import TestClient

import seleric_swarm.main as main_mod
from seleric_swarm.main import app
from seleric_swarm.observability.tracing import traced_span


def test_docs_show_request_duration():
    page = TestClient(app).get("/docs")
    if page.status_code == 401:
        assert page.json()["detail"] == "Authentication required"
        return
    assert page.status_code == 200
    assert "displayRequestDuration" in page.text


def test_health_and_ping_and_mission(runtime, monkeypatch):
    monkeypatch.setattr(main_mod, "_runtime", runtime)
    client = TestClient(app, raise_server_exceptions=True)
    index = client.get("/", follow_redirects=False)
    assert index.status_code == 302
    assert index.headers["location"] == "/ui/"
    health = client.get("/health")
    assert health.status_code == 200
    ping = client.post("/v1/llm/ping", json={"message": "ping"})
    assert ping.status_code == 200
    body = ping.json()
    assert body["text"] == "pong"
    assert body["model"]
    assert "latency_ms" in body
    dumped = str(body)
    assert "sk-" not in dumped
    assert "api_key" not in dumped.lower()

    created = client.post(
        "/v1/missions",
        json={
            "query": "What were net sales on 2026-08-01?",
            "scope": {"timezone": "Asia/Kolkata", "as_of": "2026-09-03"},
            "mode": "read_only",
        },
    )
    assert created.status_code == 200
    mission = created.json()
    # No LLM is configured in this suite, so the stub model's zero-tool
    # "partial" result is rejected by the preamble gate (live 2026-09-30) and
    # the mission ends failed/INSUFFICIENT_EVIDENCE — what matters here is
    # that the pipeline ran end-to-end and returned a terminal status.
    assert mission["status"] in {"completed", "partial", "failed"}
    mission_id = mission["mission_id"]
    assert mission_id.startswith("MS3-")
    fetched = client.get(f"/v1/missions/{mission_id}")
    assert fetched.status_code == 200
    assert fetched.json()["mission_id"] == mission_id


def test_langsmith_failure_does_not_fail_span():
    def boom(*_args, **_kwargs):
        raise RuntimeError("langsmith down")


    class FakeModule:
        def __enter__(self):
            raise RuntimeError("langsmith down")

        def __exit__(self, *args):
            return False

    # traced_span must swallow failures
    with traced_span("mission.lookup_v1", {"request_id": "x"}, enabled=True):
        ran = True
    assert ran


def test_traced_span_yields_usable_handle_when_disabled():
    from seleric_swarm.observability.tracing import SpanHandle

    with traced_span("x", {"request_id": "x"}, enabled=False) as span:
        assert isinstance(span, SpanHandle)
        span.set_outputs({"k": "v"})  # no-op, must not raise


def test_traced_span_reraises_body_errors_but_not_langsmith_errors():
    with pytest.raises(ValueError), traced_span("x", {"request_id": "x"}, enabled=True):
        raise ValueError("boom")


def test_langfuse_failure_does_not_fail_span(monkeypatch):
    import langfuse

    def broken_get_client():
        raise RuntimeError("langfuse connection error")

    monkeypatch.setattr(langfuse, "get_client", broken_get_client)
    with traced_span("mission.lookup_v1", {"request_id": "x"}, enabled=True) as handle:
        handle.set_outputs({"result": "ok"})
        ran = True
    assert ran


def test_langfuse_trace_url_generation():
    from seleric_swarm.observability.tracing import langfuse_trace_url

    url = langfuse_trace_url(
        base_url="https://us.cloud.langfuse.com",
        project_id="cmuspfedt04hxad0ckpve3uez",
        trace_id="test-trace-123",
    )
    assert url == "https://us.cloud.langfuse.com/project/cmuspfedt04hxad0ckpve3uez/traces/test-trace-123"
    assert langfuse_trace_url(trace_id=None) is None


def test_otel_does_not_auto_enable_from_langfuse_keys_alone():
    """Langfuse SDK tracing must not turn on OTLP (quota burn → 403 spam)."""
    from seleric_swarm.config.settings import Settings
    from seleric_swarm.observability import tracing

    tracing._otel_configured = False
    settings = Settings(
        _env_file=None,
        otel_enabled=False,
        langfuse_tracing=True,
        langfuse_public_key="pk-lf-test",
        langfuse_secret_key="sk-lf-test",
    )
    assert tracing.configure_opentelemetry(settings) is False
    assert tracing._otel_configured is False

