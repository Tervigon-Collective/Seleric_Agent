"""D-274 decision ledger: what kind of change a proposal is, and how a follow-up reads."""

from __future__ import annotations

from datetime import UTC, datetime

from seleric_swarm.services.bots import decisions


def test_kind_of_reads_cuts_raises_pauses_and_ignores_advice():
    assert decisions.kind_of({"field": "daily budget", "current": 4000, "proposed": 3600}) == "cut"
    assert decisions.kind_of({"field": "daily budget", "current": 7098, "proposed": 7808}) == "raise"
    assert decisions.kind_of({"field": "daily budget", "current": 2000, "proposed": 0}) == "pause"
    assert decisions.kind_of({"field": "status", "proposed": "PAUSED"}) == "pause"
    assert decisions.kind_of({"field": "status", "proposed": "ACTIVE"}) == "resume"
    assert decisions.kind_of({"action": "resume", "field": "status", "proposed": "ACTIVE"}) == "resume"
    assert decisions.kind_of({"action": "pause", "field": "daily budget", "current": 3000, "proposed": 0}) == "pause"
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
    line, verdict, complete = decisions.reading(d, series, slots, ("2026-12-05", 16))
    assert line.startswith("**3 h follow-up** (14:00 12-05 – 15:59 12-05 IST)")
    assert "spend ₹600 (usual ₹300)" in line and "1 orders, ₹1,500 sales, ROAS 2.50×" in line
    assert complete and verdict is None  # usual under one order: too few to judge
    line, verdict, complete = decisions.reading(d, series, slots, ("2026-12-05", 14))
    assert "orders pending" in line and not complete and verdict is None
    quiet = decisions.reading({"hours": 3, "change": "launch"}, {}, slots, ("2026-12-05", 16))[0]
    assert "delivered nothing" in quiet and "usual" not in quiet


def test_a_verdict_reads_orders_against_the_usual_by_what_the_change_was_for():
    slots = [("2026-12-05", h) for h in range(10, 22)]
    def series(orders_now: int):
        out = {("2026-12-05", 10): {"spend": 3000, "impressions": 9000, "clicks": 90, "orders": orders_now, "sales": 1}}
        for day in range(28, 31):
            out[(f"2026-11-{day:02d}", 10)] = {"spend": 3000, "orders": 7}  # usual = 3 orders
        for day in range(1, 5):
            out[(f"2026-12-{day:02d}", 10)] = {"spend": 3000, "orders": 3}
        return out
    read = lambda change, n: decisions.reading({"hours": 24, "change": change}, series(n), slots, ("2026-12-05", 23))[1]
    assert read("raise", 12) == "working" and read("raise", 0) == "not_working" and read("raise", 4) == "no_change"
    assert read("cut", 4) == "working" and read("cut", 0) == "not_working"
    assert read("pause", 0) is None and read("launch", 9) is None


def test_a_filed_change_names_its_campaign_in_ledger_terms():
    from seleric_swarm.services.bots import proposals
    assert proposals.target([{"tool": "meta_campaigns_update_budget", "arguments": {"campaign_id": "7", "daily_budget": 300000}}]) == {
        "campaign_key": "id=7", "change": "budget", "after": 3000.0}
    assert proposals.target([{"tool": "meta_campaigns_set_status", "arguments": {"campaign_id": "7", "status": "PAUSED"}}])["change"] == "pause"
    assert proposals.target([{"tool": "meta_campaigns_create", "arguments": {"name": "x"}}]) is None


def test_a_decision_title_says_the_change_in_words():
    d = {"change": "cut", "campaign_name": "TH-336-PAWTECH-2DEC-UGC", "campaign_key": "id=1", "before_value": 4000,
         "after_value": 3600}
    assert decisions.title(d) == "Decision · Cut TH-336-PAWTECH-2DEC-UGC · ₹4,000 → ₹3,600 a day"


def test_drop_overtaken_clears_pause_when_already_not_delivering_or_ad_returns(monkeypatch):
    """Pause for 'no active ad' must leave Waiting for you once Meta shows done, or once delivery resumes."""
    from seleric_swarm.services.bots import live_state

    key, name = "id=99", "DOG HARNESS-CTL-9DEC"
    when = "2026-12-14T07:00:00+00:00"
    said = {"run_id": "r1", "bot": "Campaign Execution", "at": "2026-12-13T09:21:00+00:00",
            "reason": "no active ad; estimated loss ₹3,865 over the prior ten days."}
    base = {
        "decision_id": "d1", "brand_id": 20, "campaign_key": key, "campaign_name": name,
        "change": "pause", "state": "recommended", "recommended_by": [said],
        "updated_at": datetime(2026, 12, 13, 9, 21, tzinfo=UTC), "events": [],
    }
    dropped_lines: list[str] = []

    class _Map:
        def mappings(self):
            return [base]

    class _DropConn:
        def execute(self, sql, params=None):
            q = str(sql)
            if "FROM bots.decisions WHERE state = 'recommended'" in q:
                return _Map()
            if "UPDATE bots.decisions SET events" in q:
                dropped_lines.append(str((params or {}).get("e") or ""))
            return _Map()

    # Case 1: still no delivering ad → verdict done → drop
    off = live_state.annotate({
        live_state.CAMPAIGNS: {"rows": {key: {"effective_status": "ACTIVE", "daily_budget": 3000.0}},
                               "names": {key: name}, "checked_at": when},
        live_state.ADS: {"rows": {}, "names": {}, "checked_at": when},
    })
    monkeypatch.setattr(live_state, "latest", lambda conn, brand: off)
    assert decisions.drop_overtaken(_DropConn(), datetime(2026, 12, 14, 7, 5, tzinfo=UTC)) == 1
    assert dropped_lines and "Already not running" in dropped_lines[0]

    # Case 2: an ad is delivering again → drop stale no-active-ad pause
    dropped_lines.clear()
    on = live_state.annotate({
        live_state.CAMPAIGNS: {"rows": {key: {"effective_status": "ACTIVE", "daily_budget": 3000.0}},
                               "names": {key: name}, "checked_at": when},
        live_state.ADS: {"rows": {"campaign_id=99,id=a1": {"campaign_id": "99", "effective_status": "ACTIVE"}},
                         "names": {}, "checked_at": when},
    })
    monkeypatch.setattr(live_state, "latest", lambda conn, brand: on)
    assert decisions.drop_overtaken(_DropConn(), datetime(2026, 12, 14, 7, 5, tzinfo=UTC)) == 1
    assert dropped_lines and "delivering again" in dropped_lines[0].casefold()


class _Rows:
    def __init__(self, row):
        self.row = row

    def mappings(self):
        return self

    def first(self):
        return self.row


class _Conn:
    """Answers the one run lookup _resolve makes."""

    def __init__(self, runs):
        self.runs = runs

    def execute(self, _sql, params):
        return _Rows(self.runs.get(params["r"]))


def test_an_open_recommendation_resolves_to_the_newest_run_that_names_it():
    names = {"id=1": "DOG HARNESS-CS-3DEC", "id=2": "TH-284-CRABDASH TOY-1DEC"}
    old = {"bot_id": "b", "report": {"proposals": [{"entity": "TH-284-CRABDASH TOY-1DEC", "field": "daily budget",
                                                     "current": 3000, "proposed": 2400}]}}
    new = {"bot_id": "b", "report": {"proposals": [
        {"entity": "DOG HARNESS-CS-3DEC", "field": "daily budget", "current": 3000, "proposed": 2700},
        {"entity": "TH-284-CRABDASH TOY-1DEC", "field": "daily budget", "current": 4800, "proposed": 3840}]}}
    d = {"change": "cut", "campaign_key": "id=2", "recommended_by": [{"run_id": "r_old"}, {"run_id": "r_new"}]}
    got = decisions._resolve(_Conn({"r_old": old, "r_new": new}), d, names)
    assert (got["run_id"], got["index"], got["proposal"]["proposed"]) == ("r_new", 1, 3840)
    # A raise for the same campaign is a different decision: nothing in these runs approves it.
    assert decisions._resolve(_Conn({"r_old": old, "r_new": new}), {**d, "change": "raise"}, names) is None
