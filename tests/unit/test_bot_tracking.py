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


def test_windows_from_decision_hour_to_last_complete_hour() -> None:
    ist = tracking.IST
    start, now = datetime(2026, 12, 4, 14, 20, tzinfo=ist), datetime(2026, 12, 4, 16, 15, tzinfo=ist)
    assert tracking.windows(start, now) == ([14, 15], [12, 13], False)
    assert tracking.windows(datetime(2026, 12, 4, 16, 2, tzinfo=ist), now) == ([16], [15], True)


def test_poisson_read_is_honest_about_small_samples() -> None:
    assert tracking.poisson_read(0, 0.4).startswith("too few orders")
    assert tracking.poisson_read(0, 6.0).startswith("below normal")
    assert tracking.poisson_read(9, 2.0).startswith("above normal")
    assert tracking.poisson_read(2, 2.5).startswith("in line")


def test_matched_prefers_exact_then_unique_containment() -> None:
    names = {"id=1": "TH-284-CRABDASH TOY-1DEC", "id=2": "TH-149-SCRATCHLOUNGE-3DEC", "id=3": "TH-149-SCRATCHLOUNGE-30NOV"}
    assert tracking.matched("th-284-crabdash toy-1dec", names) == "id=1"
    assert tracking.matched("Reduce TH-284-CRABDASH TOY-1DEC budget", names) == "id=1"
    assert tracking.matched("TH-149-SCRATCHLOUNGE", names) is None  # two candidates: never guess
    assert tracking.matched("CrabDash Toy, 1 Dec", names) == "id=1"
    assert tracking.matched("Scratch Lounge, 3 Dec", names) == "id=2"


def test_describe_row_and_missing_source_reads_na() -> None:
    hour = {"spend": 1200.0, "impressions": 4000.0, "clicks": 80.0, "orders": 1.0, "sales": 3000.0}
    m = {"now": hour, "before": {**hour, "spend": 2400.0}, "yesterday": {**hour, "spend": 1500.0}, "avg7": {**hour, "orders": 2.0}}
    row, said = tracking.describe("CrabDash", "daily_budget 4500.0→3400.0", m, "15:00–15:59", None)
    assert "₹1,200" in row and "-50%" in row and "-20%" in row and "2.00%" in row and "₹15" in row and "40%" in row
    assert "in line (1 vs 2.0 usual)" in said
    row, said = tracking.describe("CrabDash", "x", m, "15:00–15:59", None, {"sales": False, "spend": True})
    assert row.endswith("n/a | n/a | n/a |") and "orders n/a" in said
    assert tracking._rs(1234567.4) == "₹12,34,567" and tracking._rs(-674) == "−₹674"


def test_loaded_through_stops_at_first_part_loaded_hour() -> None:
    live = {0: 441.4, 1: 523.8, 13: 1620.4, 14: 1142.6, 15: 367.4}
    wh = {0: 442.7, 1: 525.2, 13: 1649.9, 14: 954.6}
    assert tracking.loaded_through(live, wh, 15) == 13  # 14:00 is 84% loaded
    assert tracking.loaded_through(live, {**wh, 14: 1142.0}, 15) == 14
    assert tracking.loaded_through({0: 300.0}, {}, 3) == -1
