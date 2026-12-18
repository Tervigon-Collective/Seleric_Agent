"""D-274: recommendations are judged against what is actually running on Meta, and approval keeps the brand's limits."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from seleric_swarm.services.bots import live_state, proposals

PAW, CAT, NEW = "id=111", "id=222", "id=333"
NAMES = {PAW: "TH-336-PAWTECH-2DEC-UGC", CAT: "CAT SCRATCHER-3DEC-CS", NEW: "CHRISM_MASS-5DEC"}


def live(campaigns: dict, active_ads: list[str], when: str = "2026-12-05T11:07:00+00:00") -> dict:
    ads = {f"adset_id=9,campaign_id={c},id=a{i}": {"campaign_id": c, "effective_status": "ACTIVE"} for i, c in enumerate(active_ads)}
    return live_state.annotate({live_state.CAMPAIGNS: {"rows": campaigns, "names": dict(NAMES), "checked_at": when},
                                live_state.ADS: {"rows": ads, "names": {}, "checked_at": when}})


def cut(entity: str, current: float, proposed: float) -> dict:
    return {"entity": entity, "field": "daily budget", "current": current, "proposed": proposed}


ON = {"effective_status": "ACTIVE", "daily_budget": 4000.0, "lifetime_budget": None}


def test_a_campaign_whose_ads_are_all_paused_is_not_running_though_it_says_active():
    now = live({PAW: dict(ON)}, active_ads=[])
    v = live_state.verdict(cut("TH-336-PAWTECH-2DEC-UGC", 4000, 3600), now)
    assert v["state"] == "not_running" and "none of its ads is active" in v["note"]
    assert live_state.verdict(cut("TH-336-PAWTECH-2DEC-UGC", 4000, 3600), live({PAW: dict(ON)}, ["111"]))["state"] == "open"


def test_a_paused_campaign_is_found_by_the_name_it_had_when_the_advice_was_written():
    now = live({}, active_ads=[])
    now[live_state.CAMPAIGNS]["names"] = {}
    v = live_state.verdict(cut("CAT SCRATCHER-3DEC-CS", 2000, 1800), now, names={CAT: "CAT SCRATCHER-3DEC-CS"})
    assert v["state"] == "not_running" and "no longer active" in v["note"]
    pause = {"entity": "CAT SCRATCHER-3DEC-CS", "field": "status", "proposed": "PAUSED"}
    assert live_state.verdict(pause, now, names={CAT: "CAT SCRATCHER-3DEC-CS"})["state"] == "done"


def test_resume_is_open_when_off_and_done_when_delivering():
    off = live({}, active_ads=[])
    resume = {"entity": "CAT SCRATCHER-3DEC-CS", "field": "status", "proposed": "ACTIVE", "action": "resume"}
    assert live_state.verdict(resume, off, names={CAT: "CAT SCRATCHER-3DEC-CS"})["state"] == "open"
    ads_off = live({CAT: dict(ON)}, active_ads=[])
    assert live_state.verdict(resume, ads_off, names={CAT: "CAT SCRATCHER-3DEC-CS"})["state"] == "open"
    on = live({CAT: dict(ON)}, active_ads=["222"])
    assert live_state.verdict(resume, on, names={CAT: "CAT SCRATCHER-3DEC-CS"})["state"] == "done"


def test_missing_delivering_fails_closed():
    """ACTIVE row without delivering (skew / unpaired ads) must not approve as open."""
    when = "2026-12-05T11:07:00+00:00"
    snap = {live_state.CAMPAIGNS: {"rows": {PAW: dict(ON)}, "names": dict(NAMES), "checked_at": when}}
    cut_p = cut("TH-336-PAWTECH-2DEC-UGC", 4000, 3600)
    assert live_state.verdict(cut_p, snap)["state"] == "not_running"
    assert "out of sync" in live_state.verdict(cut_p, snap)["note"]


def test_a_budget_already_moved_is_done_or_changed_never_offered_again():
    at = lambda b: live({PAW: {**ON, "daily_budget": b}}, ["111"])
    assert live_state.verdict(cut("TH-336-PAWTECH-2DEC-UGC", 4000, 3600), at(3600.0))["state"] == "done"
    v = live_state.verdict(cut("TH-336-PAWTECH-2DEC-UGC", 4000, 3600), at(3000.0))
    assert v["state"] == "changed" and "₹3,000" in v["note"] and "₹4,000" in v["note"]


def test_advice_on_no_campaign_has_no_verdict():
    assert live_state.verdict({"entity": "Account", "field": ""}, live({PAW: dict(ON)}, ["111"])) is None


def test_runs_are_judged_only_by_a_read_newer_than_the_run(monkeypatch):
    now = live({PAW: dict(ON)}, [])
    monkeypatch.setattr(live_state, "latest", lambda conn, brand: now)
    run = lambda fin: {"brand_id": 20, "finished_at": fin, "report": {"proposals": [cut("TH-336-PAWTECH-2DEC-UGC", 4000, 3600)]}}
    old, new = run(datetime(2026, 12, 5, 9, 48, tzinfo=UTC)), run(datetime(2026, 12, 5, 11, 30, tzinfo=UTC))
    live_state.check_runs(None, [old, new])
    assert old["report"]["proposals"][0]["live"]["state"] == "not_running"
    assert "live" not in new["report"]["proposals"][0]


def test_approval_keeps_step_floor_and_gap(monkeypatch):
    from seleric_swarm.services.live_monitor.config import TenantActions

    tenant = type("T", (), {"actions": TenantActions(budget_step_pct=20, min_daily_budget_minor=50000, min_hours_between_changes=3)})()
    monkeypatch.setattr("seleric_swarm.services.live_monitor.config.meta_tenant", lambda brand: tenant)
    long_ago = (datetime.now(UTC) - timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%S%z")
    just_now = (datetime.now(UTC) - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%S%z")
    now = live({PAW: {**ON, "updated_time": long_ago}}, ["111"])
    proposals.guardrail(cut("TH-336-PAWTECH-2DEC-UGC", 4000, 3600), now, {}, 20)  # 10 %: fine
    with pytest.raises(proposals.ProposalError, match="limit is 20%"):
        proposals.guardrail(cut("TH-336-PAWTECH-2DEC-UGC", 4000, 2000), now, {}, 20)
    with pytest.raises(proposals.ProposalError, match="floor"):
        proposals.guardrail(cut("TH-336-PAWTECH-2DEC-UGC", 4000, 400), live({PAW: {**ON, "daily_budget": 450.0}}, ["111"]), {}, 20)
    with pytest.raises(proposals.ProposalError, match="one change per 3 hours"):
        proposals.guardrail(cut("TH-336-PAWTECH-2DEC-UGC", 4000, 3600), live({PAW: {**ON, "updated_time": just_now}}, ["111"]), {}, 20)


def test_at_the_run_cap_a_change_still_folds_into_the_waiting_run(monkeypatch):
    from seleric_swarm.services.bots import schedule, store

    calls = []
    monkeypatch.setattr(store, "scheduled_runs_today", lambda conn, bot: 72)
    monkeypatch.setattr(store, "skip_run", lambda *a, **k: calls.append("skip"))
    monkeypatch.setattr(store, "enqueue_run", lambda *a, **k: calls.append("enqueue") or {"status": "merged"})
    bot, trig = {"bot_id": "b", "limits": {"max_scheduled_runs_per_day": 72}}, {"trigger_id": "t"}
    monkeypatch.setattr(store, "waiting_run", lambda *a: ("run_waiting",))
    assert schedule.fire(None, trig, bot, kind="watch", reason="x", dedupe_key=None) == "merged"
    monkeypatch.setattr(store, "waiting_run", lambda *a: None)
    assert schedule.fire(None, trig, bot, kind="watch", reason="x", dedupe_key=None) == "skipped"
    assert calls == ["enqueue", "skip"]


def test_an_ad_live_with_issues_still_counts_as_serving():
    rows = {"campaign_id=111,id=a": {"campaign_id": "111", "effective_status": "WITH_ISSUES"},
            "campaign_id=222,id=b": {"campaign_id": "222", "effective_status": "PAUSED"}}
    assert live_state.delivering(rows) == {"111"}


def test_pause_while_no_ad_delivers_is_done_not_left_open():
    """Waiting for you must clear when Meta already shows no delivery (DOG HARNESS-style stuck pause)."""
    pause = {"entity": "TH-336-PAWTECH-2DEC-UGC", "field": "status", "proposed": "PAUSED", "action": "pause"}
    off = live({PAW: dict(ON)}, active_ads=[])
    assert live_state.verdict(pause, off)["state"] == "done"
    on = live({PAW: dict(ON)}, active_ads=["111"])
    assert live_state.verdict(pause, on)["state"] == "open"
