"""Proposed regression checks for Seleric_Agent d0350e0 (monitoring).

From the repo root after installing the locked dev dependencies:
    .venv/bin/python -m pytest -q /path/to/test_seleric_decisions.py

These tests express desired behavior and fail on the reviewed revision.
They use synthetic findings, fake SQL results and fake provider replies.
They do not enable a real write path or require a service or an account.
Adapt the tests when replacing the existing APIs with typed decisions.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from seleric_swarm.services.bots import finding_handoff as handoff
from seleric_swarm.services.live_monitor import actions as executor
from seleric_swarm.services.monitoring import runner

OPTIONS = [{"id": "pause", "risk": "delivery"}, {"id": "budget_up", "risk": "spend"}]


@pytest.mark.parametrize(
    "reason", ["Do not pause. Check size availability.", "Fix the size guide."]
)
def test_unsupported_or_negated_proposal_must_abstain(reason):
    choice, _ = handoff.map_proposal_to_action(
        OPTIONS, [{"entity": "Campaign A", "reason": reason}]
    )
    assert choice in (None, "open_agent")


def fake_conn(row):
    conn = MagicMock()
    conn.execute.return_value.mappings.return_value.first.return_value = row
    return conn


def test_do_not_recommend_on_another_entity(monkeypatch):
    """A shared report on A reaches a finding on B through the merged-run path."""
    conn = fake_conn({"state": "open", "diagnosis": {"entity": {"id": "B"}, "actions": OPTIONS}})
    patches = {}
    monkeypatch.setattr(handoff.live_store, "set_diagnosis", lambda c, f, p: patches.update({f: p}))
    monkeypatch.setattr(handoff.live_store, "add_event", MagicMock())
    handoff.apply_bot_diagnosis(
        conn,
        "finding-B",
        bot_id="bot",
        run_id="run",
        outcome="action_needed",
        why="",
        answer="Pause campaign A only.",
        run_status="completed",
        report={"proposals": [{"entity": "A", "field": "status", "reason": "pause A"}]},
    )
    assert patches.get("finding-B", {}).get("recommended_action_id") in (None, "open_agent")


def test_signal_merged_into_cron_still_gets_a_disposition(monkeypatch):
    """If merging remains supported, dispatch results for every signal child."""
    monkeypatch.setattr(handoff, "apply_bot_diagnosis", MagicMock())
    written = handoff.write_back(
        MagicMock(),
        bot_id="bot",
        run_id="run",
        trigger_kind="cron",
        trigger={},
        merged=[{"kind": "signal", "finding_id": "f"}],
        outcome="no_action",
        why="test",
        answer="test",
        report={},
        run_status="completed",
    )
    assert "f" in written


def test_successful_empty_fetch_cannot_resolve_a_target_gap(monkeypatch):
    """Exercise runner.run and reconcile with empty rows and no fetch error."""
    item = runner.Loaded(
        runner.MetricDef("orders", "down", "day"), "Orders", runner.Band(2, 3, 5), 1
    )
    runtime = MagicMock()
    runtime.bootstrap.refresh_if_stale = AsyncMock()
    runtime.metrics.get.return_value = None
    monkeypatch.setattr(runner, "load_metrics", lambda *_: [item])
    monkeypatch.setattr(runner, "load_known_days", lambda *_: {})
    monkeypatch.setattr(runner, "create_engine", MagicMock())
    monkeypatch.setattr("seleric_swarm.bootstrap.build_runtime", lambda *_: runtime)
    monkeypatch.setattr(runner, "fetch_series", AsyncMock(return_value=({"orders": {}}, {})))
    monkeypatch.setattr(runner, "open_findings", lambda *_: [])
    fid = "20:orders:target_gap"

    def inspect_write(conn, brand, items, evaluations, desired, tz, **kw):
        frozen = {fid} if "orders" in kw["frozen_metrics"] else set()
        return runner.reconcile(desired, {fid: ("open", "critical")}, frozen)

    monkeypatch.setattr(runner, "write", inspect_write)
    result = asyncio.run(runner.run(20, "2026-12-01", 0, False))
    assert not any(op == "resolve" and key == fid for op, key, _ in result["written"])


def simulate_approval(monkeypatch, state, reply):
    plan = {"calls": [{"tool": "fake_action", "arguments": {}}], "summary": "Synthetic change"}
    request = {
        "request_id": "req",
        "finding_id": "f",
        "status": "previewed",
        "action_id": "pause",
        "expires_at": datetime.now(UTC) + timedelta(minutes=5),
        "plan": plan,
    }
    finding = {"finding_id": "f", "state": state, "diagnosis": {"actions": OPTIONS}}
    db = MagicMock()
    db.begin.return_value.__enter__.return_value = fake_conn(request)
    monkeypatch.setattr(executor.store, "engine", lambda: db)
    monkeypatch.setattr(executor.store, "add_event", MagicMock())
    monkeypatch.setattr(executor, "_load_finding", lambda *_: finding)
    monkeypatch.setattr(executor, "actions_enabled", lambda: True)
    client = MagicMock()
    client.raw = AsyncMock(return_value=reply)
    try:
        result = asyncio.run(executor.approve(client, "req", "simulated-reviewer"))
    except executor.ActionError:
        result = {"status": "rejected"}
    return result, client.raw.await_count


def test_resolved_finding_invalidates_preview(monkeypatch):
    _, calls = simulate_approval(monkeypatch, "resolved", {"success": True})
    assert calls == 0


@pytest.mark.parametrize("reply", [{}, {"status": "PENDING"}])
def test_unconfirmed_provider_reply_is_not_execution(monkeypatch, reply):
    result, _ = simulate_approval(monkeypatch, "open", reply)
    assert result["status"] != "executed"
