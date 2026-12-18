"""Central-agent gap plan: brand-scoped docs, open findings, recall insights, rule-only narrate, bot playbook."""
from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from seleric_swarm.agent.local_tools import ANALYSIS_TOOLS, build_local_tools
from seleric_swarm.agent.mcp_toolset import TurnState
from seleric_swarm.agent.prompt import PREAMBLE
from seleric_swarm.services.bots import worker
from seleric_swarm.services.live_monitor import narrate as N
from seleric_swarm.services.monitoring.read import compact_open_findings, shape_state


def _tool(name: str):
    return next(t for t in build_local_tools(TurnState()) if t.__name__ == name)


def _ctx(*, brand_id: str | None = "20", user_id: str = "user-1"):
    return SimpleNamespace(deps=SimpleNamespace(brand_id=brand_id, principal=SimpleNamespace(user_id=user_id)))


@pytest.mark.asyncio
async def test_search_brand_documents_uses_session_brand(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    async def fake(brand_id: str, query: str) -> dict:
        seen.append(brand_id)
        return {"available": True, "passages": [], "note": "ok"}

    monkeypatch.setattr("seleric_swarm.services.bots.hindsight.brand_documents", fake)
    await _tool("search_brand_documents")(_ctx(brand_id="99"), query="SOP")
    assert seen == ["99"]


@pytest.mark.asyncio
async def test_search_brand_documents_falls_back_to_default(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    async def fake(brand_id: str, query: str) -> dict:
        seen.append(brand_id)
        return {"available": True, "passages": []}

    monkeypatch.setattr("seleric_swarm.services.bots.hindsight.brand_documents", fake)
    monkeypatch.setattr(
        "seleric_swarm.config.settings.get_settings",
        lambda: SimpleNamespace(default_brand_id="20"),
    )
    await _tool("search_brand_documents")(_ctx(brand_id=None), query="x")
    assert seen == ["20"]


def test_compact_open_findings_drops_resolved_and_keeps_ages() -> None:
    now = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
    older = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    state = shape_state(
        [
            {"finding_id": "f1", "metric_id": "net_sales", "label": "Net sales", "detector": "band",
             "state": "open", "severity": "critical", "summary": "below floor", "opened_at": older,
             "updated_at": now, "resolved_at": None},
            {"finding_id": "f2", "metric_id": "ad_spend", "label": "Spend", "detector": "band",
             "state": "resolved", "severity": "warning", "summary": "ok", "opened_at": older,
             "updated_at": now, "resolved_at": now},
        ],
        [],
        [],
    )
    rows = compact_open_findings(state)
    assert [r["finding_id"] for r in rows] == ["f1"]
    assert rows[0]["severity"] == "critical" and rows[0]["opened_at"].startswith("2026-11-29")


@pytest.mark.asyncio
async def test_get_open_findings_reads_compact_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime(2026, 11, 30, tzinfo=UTC)
    fake_state = shape_state(
        [{"finding_id": "f1", "metric_id": "orders", "label": "Orders", "detector": "band",
          "state": "open", "severity": "warning", "summary": "soft", "opened_at": now,
          "updated_at": now, "resolved_at": None}],
        [],
        [],
    )
    monkeypatch.setattr(
        "seleric_swarm.services.monitoring.read.read_state",
        lambda conn, brand_id: fake_state,
    )
    monkeypatch.setattr(
        "seleric_swarm.config.settings.get_settings",
        lambda: SimpleNamespace(database_url="sqlite://"),
    )

    class _Conn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class _Eng:
        def connect(self):
            return _Conn()

        def dispose(self):
            return None

    monkeypatch.setattr("sqlalchemy.create_engine", lambda *a, **k: _Eng())
    out = await _tool("get_open_findings")(_ctx(brand_id="20"))
    assert out["available"] is True and out["brand_id"] == 20
    assert out["findings"][0]["metric_id"] == "orders"
    assert "diagnosis" not in out["findings"][0]


@pytest.mark.asyncio
async def test_recall_bot_insights_uses_brand_and_bot_banks(monkeypatch: pytest.MonkeyPatch) -> None:
    called: dict = {}

    class Mem:
        def shared_bank(self, bot):
            return f"p-b{bot['brand_id']}-shared"

        def platform_bank(self):
            return "p-platform"

        def bot_bank(self, bot):
            return f"p-b{bot['brand_id']}-bot-{bot['bot_id']}"

        async def recall(self, bot, query, banks=None):
            called["banks"] = list(banks or [])
            called["query"] = query
            return ([{"text": "Spend was calm last week", "at": "2026-11-20", "bank": "x"}], None)

    monkeypatch.setattr("seleric_swarm.services.bots.hindsight.memory", lambda: Mem())
    out = await _tool("recall_bot_insights")(_ctx(brand_id="20", user_id="bot:bot_9"), query="spend")
    assert out["available"] is True and out["insights"][0]["text"].startswith("Spend was calm")
    assert called["banks"][0].endswith("bot-bot_9") and "p-b20-shared" in called["banks"]


@pytest.mark.asyncio
async def test_narrate_is_rule_only_even_with_llm() -> None:
    finding = {
        "title": "CTR drop", "summary": "CTR fell 30%", "diagnosis": {"entity": {"path": ["Camp A"]}},
    }
    text, source = await N.narrate(object(), "gpt-x", "eased", finding, {})
    assert source == "rule" and "Camp A" in text and "CTR fell 30%" in text
    text2, source2 = await N.narrate(None, "", "resolved", finding, {})
    assert source2 == "rule" and text2.startswith("Resolved:")


def test_analysis_allowlist_includes_new_tools() -> None:
    assert {"get_open_findings", "recall_bot_insights", "build_report_pdf", "build_report_xlsx"} <= ANALYSIS_TOOLS
    names = {t.__name__ for t in build_local_tools(TurnState(), only=ANALYSIS_TOOLS)}
    assert {"get_open_findings", "recall_bot_insights", "build_report_pdf", "build_report_xlsx"} <= names


def test_bot_playbook_is_in_brief_not_chat_preamble() -> None:
    assert "Bot standing task" not in PREAMBLE  # excluded from chat system prompt assembly
    from seleric_swarm.agent import prompt_modules as pm

    body = pm.one("playbooks", worker.BOT_PLAYBOOK)
    assert "submit_run_result" in body and "unless a tool result says it was applied" in body
    brief = worker.brief(
        {"bot_id": "b1", "brand_id": 20, "name": "Marketing", "role": "watcher", "template": "t",
         "instructions": "Watch ads", "instructions_version": 1, "skills": []},
        {"trigger_kind": "cron", "reason": "due", "query": "", "merged": []},
        [],
    )
    assert "submit_run_result" in brief and "Watch ads" in brief and "unless a tool result says it was applied" in brief
    # how to read PLAN FIGURES / LIVE STATE is bot-only playbook text, not chat and not worker code
    assert "never retype or invent" in brief and "Live state (only when" in brief
    assert "never retype or invent" not in PREAMBLE and "Live state (only when" not in PREAMBLE


# --- technical edge cases ---


@pytest.mark.asyncio
async def test_get_open_findings_refuses_without_brand(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("seleric_swarm.exploration.space.default_brand_id", lambda: "")
    out = await _tool("get_open_findings")(_ctx(brand_id=None))
    assert out["available"] is False and out["findings"] == [] and "no brand" in out["reason"]


@pytest.mark.asyncio
async def test_get_open_findings_store_error_is_soft(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr("sqlalchemy.create_engine", boom)
    monkeypatch.setattr(
        "seleric_swarm.config.settings.get_settings",
        lambda: SimpleNamespace(database_url="postgresql://x"),
    )
    out = await _tool("get_open_findings")(_ctx(brand_id="20"))
    assert out["available"] is False and "unreachable" in out["reason"]


@pytest.mark.asyncio
async def test_get_open_findings_empty_list_when_healthy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "seleric_swarm.services.monitoring.read.read_state",
        lambda conn, brand_id: shape_state([], [], []),
    )
    monkeypatch.setattr(
        "seleric_swarm.config.settings.get_settings",
        lambda: SimpleNamespace(database_url="sqlite://"),
    )

    class _Eng:
        def connect(self):
            class C:
                def __enter__(self): return self
                def __exit__(self, *a): return False
            return C()

        def dispose(self):
            return None

    monkeypatch.setattr("sqlalchemy.create_engine", lambda *a, **k: _Eng())
    out = await _tool("get_open_findings")(_ctx(brand_id="20"))
    assert out["available"] is True and out["findings"] == [] and out["counts"] == {"critical": 0, "warning": 0, "info": 0}


@pytest.mark.asyncio
async def test_recall_chat_user_skips_bot_bank(monkeypatch: pytest.MonkeyPatch) -> None:
    called: dict = {}

    class Mem:
        def shared_bank(self, bot): return f"p-b{bot['brand_id']}-shared"
        def platform_bank(self): return "p-platform"
        def bot_bank(self, bot): raise AssertionError("chat must not open a bot bank")
        async def recall(self, bot, query, banks=None):
            called["banks"] = list(banks or [])
            return ([], None)

    monkeypatch.setattr("seleric_swarm.services.bots.hindsight.memory", lambda: Mem())
    out = await _tool("recall_bot_insights")(_ctx(brand_id="20", user_id="human"), query="ROAS")
    assert out["available"] is True and out["insights"] == []
    assert called["banks"] == ["p-b20-shared", "p-platform"]


@pytest.mark.asyncio
async def test_recall_unavailable_when_memory_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("seleric_swarm.services.bots.hindsight.memory", lambda: None)
    out = await _tool("recall_bot_insights")(_ctx(), query="x")
    assert out["available"] is False and "not configured" in out["reason"]


@pytest.mark.asyncio
async def test_recall_filters_document_passages(monkeypatch: pytest.MonkeyPatch) -> None:
    class Mem:
        def shared_bank(self, bot): return "s"
        def platform_bank(self): return "p"
        def bot_bank(self, bot): return "b"
        async def recall(self, bot, query, banks=None):
            return ([
                {"text": "learning", "at": "2026-11-01", "bank": "s"},
                {"text": "SOP passage", "at": "", "bank": "s", "doc": "sop.pdf"},
            ], None)

    monkeypatch.setattr("seleric_swarm.services.bots.hindsight.memory", lambda: Mem())
    out = await _tool("recall_bot_insights")(_ctx(user_id="bot:b1"), query="x")
    assert [i["text"] for i in out["insights"]] == ["learning"]


def test_narrate_fallback_helpers() -> None:
    assert N.fallback("resolved", "T", "S", ["A", "B"]) == "Resolved: T on A › B."
    assert N.fallback("eased", "T", "S", []) == "Account: S"


def test_compact_open_findings_orders_by_severity() -> None:
    now = datetime(2026, 11, 30, tzinfo=UTC)
    state = shape_state(
        [
            {"finding_id": "w", "metric_id": "a", "label": "A", "detector": "d", "state": "open",
             "severity": "warning", "summary": "w", "opened_at": now, "updated_at": now, "resolved_at": None},
            {"finding_id": "c", "metric_id": "b", "label": "B", "detector": "d", "state": "open",
             "severity": "critical", "summary": "c", "opened_at": now, "updated_at": now, "resolved_at": None},
            {"finding_id": "i", "metric_id": "c", "label": "C", "detector": "d", "state": "open",
             "severity": "info", "summary": "i", "opened_at": now, "updated_at": now, "resolved_at": None},
        ],
        [],
        [],
    )
    assert [r["finding_id"] for r in compact_open_findings(state)] == ["c", "w", "i"]


def test_bots_get_the_guides_but_not_email() -> None:
    names = {t.__name__ for t in build_local_tools(TurnState(), only=ANALYSIS_TOOLS)}
    assert "search_brand_documents" in names  # D-269: a bot reads the team's guides before it plans
    assert "draft_mom_email" not in names
    assert "get_open_findings" in names and "recall_bot_insights" in names


def test_chat_gets_docs_findings_and_email() -> None:
    names = {t.__name__ for t in build_local_tools(TurnState())}
    assert {"search_brand_documents", "get_open_findings", "recall_bot_insights", "draft_mom_email"} <= names


def test_helper_tools_prompt_names_new_tools() -> None:
    from seleric_swarm.agent import prompt_modules as pm
    text = pm.one("behaviour", "helper_tools")
    assert "get_open_findings" in text and "recall_bot_insights" in text


def test_question_standing_task_has_no_layout_block() -> None:
    asked = worker.question(
        {"trigger_kind": "cron", "reason": "due", "query": ""},
        {"kind": "cron", "config": {"cron": "0 9 * * *", "timezone": "Asia/Kolkata", "task": "Check Meta spend"}},
    )
    assert asked.startswith("Your schedule") and "OUTCOME:" not in asked and "## Movers" not in asked


def test_question_chat_is_plain_operator_words() -> None:
    assert worker.question({"trigger_kind": "chat", "query": "what's breaching?", "reason": "chat"}, None) == "what's breaching?"


# --- user perspective: what the operator / bot would see ---


def test_user_asking_whats_breaching_has_findings_tool_in_chat() -> None:
    """Operator in chat: the model can call get_open_findings (prompt + tool present)."""
    from seleric_swarm.agent import prompt_modules as pm
    assert "get_open_findings" in pm.one("behaviour", "helper_tools")
    assert "get_open_findings" in {t.__name__ for t in build_local_tools(TurnState())}


def test_user_bot_run_brief_tells_model_how_to_answer() -> None:
    """Standing bot run: brief carries goal + OUTCOME layout; question is only the task."""
    bot = {"bot_id": "b1", "brand_id": 20, "name": "Marketing", "role": "watcher", "template": "t",
           "instructions": "Watch Meta ads daily", "instructions_version": 3, "skills": []}
    run = {"trigger_kind": "cron", "reason": "schedule due", "query": "", "merged": []}
    brief = worker.brief(bot, run, [])
    q = worker.question(run, {"kind": "cron", "config": {"cron": "0 * * * *", "timezone": "Asia/Kolkata",
                                                         "title": "Hourly", "task": "Review spend and ROAS"}})
    assert "Watch Meta ads daily" in brief
    assert "submit_run_result" in brief and "format document" in brief and "standing section list" in brief
    assert "Review spend and ROAS" in q and "OUTCOME:" not in q
    assert "## What was achieved" not in brief and "## Movers" not in brief


def test_user_chat_preamble_does_not_force_bot_outcome_line() -> None:
    """Chat answers must not be forced into bot OUTCOME / Movers layout."""
    assert "Bot standing task" not in PREAMBLE
    assert "## Movers" not in PREAMBLE


@pytest.mark.asyncio
async def test_user_notification_text_readable_without_llm() -> None:
    """Live-monitor card text stays readable when LLM is gone."""
    finding = {
        "title": "ROAS below floor",
        "summary": "ROAS 0.8 vs floor 1.2",
        "diagnosis": {"entity": {"path": ["Meta", "Prospecting", "Camp X"]}},
    }
    text, source = await N.narrate(None, "unused", "escalated", finding, {"target_roas": 1.5})
    assert source == "rule"
    assert "Meta › Prospecting › Camp X" in text
    assert "ROAS 0.8 vs floor 1.2" in text


@pytest.mark.asyncio
async def test_web_search_returns_results_and_survives_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    from ddgs.ddgs import DDGS  # the class pydantic-ai builds its tool from

    monkeypatch.setattr("seleric_swarm.config.settings.get_settings", lambda: SimpleNamespace(langsearch_api_key=""))
    monkeypatch.setattr(DDGS, "text", lambda self, q, max_results=None: [{"title": "t", "href": "https://x", "body": q}])
    out = await _tool("web_search")(_ctx(), query="diwali sale dates")
    assert out["available"] is True and out["results"][0]["body"] == "diwali sale dates"

    def boom(self, q, max_results=None):
        raise RuntimeError("ratelimit")

    monkeypatch.setattr(DDGS, "text", boom)
    out = await _tool("web_search")(_ctx(), query="x")
    assert out == {"available": False, "reason": "web search failed: RuntimeError", "results": []}


@pytest.mark.asyncio
async def test_web_search_uses_langsearch_when_keyed(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    sent: dict = {}

    async def post(self, url, json=None, headers=None):
        sent.update(url=url, json=json, auth=headers["Authorization"])
        page = {"name": "Diwali 2026", "url": "https://t.example/d", "snippet": "Sun, Nov 8, 2026"}
        return httpx.Response(200, json={"code": 200, "data": {"webPages": {"value": [page]}}},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr("seleric_swarm.config.settings.get_settings", lambda: SimpleNamespace(langsearch_api_key=" k1 "))
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    out = await _tool("web_search")(_ctx(), query="diwali 2026")
    assert sent == {"url": "https://api.langsearch.com/v1/web-search", "json": {"query": "diwali 2026", "count": 5},
                    "auth": "Bearer k1"}
    assert out["results"] == [{"title": "Diwali 2026", "href": "https://t.example/d", "body": "Sun, Nov 8, 2026"}]

    async def refused(self, url, json=None, headers=None):
        return httpx.Response(401, json={"code": "401", "message": "Invalid API KEY"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", refused)
    out = await _tool("web_search")(_ctx(), query="x")
    assert out == {"available": False, "reason": "web search failed: HTTPStatusError", "results": []}
