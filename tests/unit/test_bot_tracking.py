"""D-268: the hourly brief's decision tracking — what changed is computed in code."""

from __future__ import annotations

from datetime import UTC, datetime

from seleric_swarm.services.bots import tracking

T = "meta_campaigns_list"


def _state(rows: dict | None, error: str | None = None) -> dict:
    return {T: {"rows": rows, "names": {"id=1": "CrabDash", "id=2": "PMax"}, "error": error}}


def test_diff_names_budget_and_status_changes() -> None:
    before = _state({"id=1": {"daily_budget": 4500.0, "effective_status": "ACTIVE"},
                     "id=2": {"daily_budget": 3000.0, "effective_status": "ACTIVE"}})
    after = _state({"id=1": {"daily_budget": 3400.0, "effective_status": "ACTIVE"}})
    lines = tracking.diff(before, after)
    assert any("CrabDash" in ln and "4500.0 -> 3400.0" in ln for ln in lines)
    assert any("PMax" in ln and "no longer in the result" in ln for ln in lines)


def test_diff_never_reports_no_change_when_a_side_is_missing() -> None:
    lines = tracking.diff(None, _state({"id=1": {"daily_budget": 1.0}}))
    assert lines == [f"{T}: cannot compare (no snapshot from the previous brief)."]
    lines = tracking.diff(_state({"id=1": {"daily_budget": 1.0}}), _state(None, "PERMISSION_DENIED"))
    assert "cannot compare (PERMISSION_DENIED)" in lines[0]


def test_block_carries_previous_decisions_and_changes() -> None:
    prev = {"run_id": "run_x", "finished_at": datetime(2026, 12, 4, 8, 50, tzinfo=UTC),
            "report": {"headline": "Hold spend.", "live_state": _state({"id=1": {"daily_budget": 4500.0}}),
                       "proposals": [{"entity": "CrabDash", "field": "daily budget", "current": 4500, "proposed": 3400}]}}
    text = tracking.block(prev, _state({"id=1": {"daily_budget": 3400.0}}))
    assert "14:20 IST" in text and "run_x" in text and '"proposed": 3400' in text and "4500.0 -> 3400.0" in text
    assert "no earlier brief" in tracking.block(None, {})
