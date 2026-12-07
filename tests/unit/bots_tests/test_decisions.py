"""D-274 decision ledger: what kind of change a proposal is, and how a follow-up reads."""

from __future__ import annotations

from datetime import UTC, datetime

from seleric_swarm.services.bots import decisions


def test_kind_of_reads_cuts_raises_pauses_and_ignores_advice():
    assert decisions.kind_of({"field": "daily budget", "current": 4000, "proposed": 3600}) == "cut"
    assert decisions.kind_of({"field": "daily budget", "current": 7098, "proposed": 7808}) == "raise"
    assert decisions.kind_of({"field": "daily budget", "current": 2000, "proposed": 0}) == "pause"
    assert decisions.kind_of({"field": "status", "proposed": "PAUSED"}) == "pause"
    assert decisions.kind_of({"field": "", "current": None, "proposed": None}) is None
    assert decisions.kind_of({"field": "daily budget", "current": 3000, "proposed": 3000}) is None


def test_follow_up_hours_start_after_the_change_and_stop_at_the_last_complete_hour():
    start = datetime(2026, 12, 5, 8, 20, tzinfo=UTC)  # 13:50 IST
    end = datetime(2026, 12, 5, 11, 40, tzinfo=UTC)  # 17:10 IST
    assert decisions.hour_slots(start, end) == [("2026-12-05", 14), ("2026-12-05", 15), ("2026-12-05", 16)]


def test_a_reading_compares_with_the_same_hours_of_the_week_before():
    slots = [("2026-12-05", 14), ("2026-12-05", 15)]
    series = {("2026-12-05", 14): {"spend": 300, "impressions": 1000, "clicks": 20, "orders": 1, "sales": 1500},
              ("2026-12-05", 15): {"spend": 300, "impressions": 1000, "clicks": 20, "orders": 0, "sales": 0}}
    for day in range(28, 31):  # three of the seven days before had the same spend
        series[(f"2026-11-{day:02d}", 14)] = {"spend": 700, "orders": 2}
    d = {"hours": 3, "change": "cut"}
    line = decisions.reading(d, series, slots, ("2026-12-05", 16))
    assert line.startswith("**3 h follow-up** (14:00 12-05 – 15:59 12-05 IST)")
    assert "spend ₹600 (usual ₹300)" in line and "1 orders, ₹1,500 sales, ROAS 2.50×" in line
    assert "orders pending" in decisions.reading(d, series, slots, ("2026-12-05", 14))
    quiet = decisions.reading({"hours": 3, "change": "launch"}, {}, slots, ("2026-12-05", 16))
    assert "delivered nothing" in quiet and "usual" not in quiet


def test_a_decision_title_says_the_change_in_words():
    d = {"change": "cut", "campaign_name": "TH-336-PAWTECH-2DEC-UGC", "campaign_key": "id=1", "before_value": 4000,
         "after_value": 3600}
    assert decisions.title(d) == "Decision · Cut TH-336-PAWTECH-2DEC-UGC · ₹4,000 → ₹3,600 a day"
