"""Run contexts: which apply, the plan's last-complete-hour note, and which context opens ledger decisions."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from seleric_swarm.services.bots import contexts, plan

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
    monkeypatch.setattr("seleric_swarm.services.bots.repeats.read", lambda *a, **k: {})  # no DB in unit tests


async def test_plan_decides_on_the_last_complete_hour_without_waiting(pending_plan):
    # Owner 2026-12-17: the checkpoint hour settles ~75 min after it ends, so a 20-min requeue never helped.
    out = await contexts.PlanFigures().prepare(SimpleNamespace(mcp=None), {"brand_id": 20}, {"run_id": "r", "attempt": 0},
                                               {}, {})
    assert out.wait is None and out.campaigns == [ROW]
    assert "15:00 check's last hour is not settled yet" in out.text and "run to 14:00" in out.text
    assert out.report["plan"]["day"] == "2026-12-16"


async def test_plan_failure_says_what_is_missing(monkeypatch):
    async def broken(*_a, **_k):
        raise RuntimeError("store down")

    monkeypatch.setattr("seleric_swarm.services.bots.day_forecast.get_or_refresh", broken)
    out = await contexts.PlanFigures().prepare(None, {"brand_id": 20}, {"run_id": "r"}, {}, {})
    assert out.text.startswith("PLAN FIGURES: could not be computed (RuntimeError") and not out.campaigns
