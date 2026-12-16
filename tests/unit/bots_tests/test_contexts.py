"""Run contexts: which apply, the plan's settled-data wait, and which context opens ledger decisions."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from seleric_swarm.services.bots import contexts, plan, store

PLAN_TRIG = {"config": {"plan": {"cap_pct": 0.4}}}
SCOPE = {"campaigns": {"1": "X-PMF"}, "max_daily_budget": 3000}
ROW = {"name": "A", "channel": "Meta", "budget": "₹3,000", "signal": "Hold"}


def test_contexts_follow_declarations_not_bot_types():
    names = lambda bot, trig: [c.name for c, _ in contexts.declared(bot, trig)]
    assert names({}, None) == []
    assert names({}, PLAN_TRIG) == ["plan_figures"]
    assert names({"scope": SCOPE}, {"config": {}}) == ["pilot_state"]
    assert names({"scope": SCOPE}, PLAN_TRIG) == ["plan_figures", "pilot_state"]


@pytest.mark.parametrize("used, outcome, opened", [
    ([contexts.PlanFigures()], "action_needed", True),
    ([contexts.PlanFigures()], "no_action", False),
    ([contexts.PilotState()], "action_needed", False),  # a pilot's brief is advice, never a ledger decision
    ([], "action_needed", False),
])
def test_only_a_deciding_context_opens_ledger_decisions(monkeypatch, used, outcome, opened):
    calls = []
    monkeypatch.setattr(contexts.ledger, "recommend", lambda conn, **kw: calls.append(kw["run_id"]))
    contexts.record(None, {"brand_id": 20, "name": "B"}, {"run_id": "r1"}, used, outcome, {"proposals": []})
    assert calls == (["r1"] if opened else [])


@pytest.fixture
def pending_plan(monkeypatch):
    figs = {"day": "2026-12-16", "today": {"cut": 14}, "settled_pending": 15, "campaigns": [ROW]}

    async def build(*_a, **_k):
        return {"[[PLAN]]": "table"}, figs

    async def shared(*_a, **_k):
        return {}

    monkeypatch.setattr(plan, "build", build)
    monkeypatch.setattr("seleric_swarm.services.bots.day_forecast.get_or_refresh", shared)
    monkeypatch.setattr("seleric_swarm.services.bots.day_forecast.as_tool_fc", lambda s: None)


async def test_plan_waits_for_settled_data_then_says_it_is_incomplete(pending_plan):
    ctx, bot = contexts.PlanFigures(), {"brand_id": 20}
    early = await ctx.prepare(SimpleNamespace(mcp=None), bot, {"run_id": "r", "attempt": 0}, {}, {})
    assert early.wait and early.wait["need"] == 15 and early.wait["delay_s"] == 600.0 and not early.campaigns
    last = await ctx.prepare(SimpleNamespace(mcp=None), bot, {"run_id": "r", "attempt": store.BOT_LLM_MAX_REQUEUES}, {}, {})
    assert last.wait is None and last.campaigns == [ROW] and "still incomplete" in last.text
    assert last.report["plan"]["day"] == "2026-12-16"


async def test_plan_failure_says_what_is_missing(monkeypatch):
    async def broken(*_a, **_k):
        raise RuntimeError("store down")

    monkeypatch.setattr("seleric_swarm.services.bots.day_forecast.get_or_refresh", broken)
    out = await contexts.PlanFigures().prepare(None, {"brand_id": 20}, {"run_id": "r"}, {}, {})
    assert out.text.startswith("PLAN FIGURES: could not be computed (RuntimeError") and not out.campaigns
