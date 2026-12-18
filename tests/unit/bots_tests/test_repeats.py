"""Repeated recommendations: unchanged repeats are not new action; pauses for idle campaigns are dropped."""

from __future__ import annotations

from datetime import datetime

from seleric_swarm.services.bots import repeats


def T(h):
    return datetime(2026, 12, 16, h, 30, tzinfo=repeats.IST)


RED = {"entity": "DOG JACKET-11DEC", "action": "reduce", "field": "daily budget", "current": 3000.0, "proposed": 2400.0}
PAUSE = {"entity": "TH-149-SCRATCHLOUNGE-10DEC", "action": "pause", "field": "status"}
KEEP = {"entity": "Account", "action": "keep", "field": "combined spend limit"}


def test_a_recommendation_stands_since_the_first_brief_of_its_unbroken_run():
    earlier = [(T(12), [RED, KEEP]), (T(11), [RED]), (T(10), []), (T(9), [RED])]
    stand = repeats.standing(earlier)
    assert list(stand) == [repeats.key(RED)] and stand[repeats.key(RED)][0] == T(11)


def test_only_repeats_and_idle_pauses_turn_action_needed_into_no_action():
    data = {"standing": {repeats.key(RED): {"since": "10:30", "entity": RED["entity"], "action": "reduce",
                                            "spent": 1268.0, "contribution": 2287.0}},
            "idle": ["TH-149-SCRATCHLOUNGE-10DEC"]}
    rep = {"proposals": [dict(RED), dict(PAUSE), dict(KEEP)]}
    outcome, why = repeats.restate(data, rep, "action_needed", "cuts due")
    assert outcome == "no_action" and "since 10:30" in why and "not delivering" in why
    assert [p["entity"] for p in rep["proposals"]] == [RED["entity"], "Account"]
    assert "Still waiting for a person since 10:30. ₹1,268 spent since, ₹2,287 attributed" in rep["proposals"][0]["reason"]


def test_a_changed_amount_is_new_action():
    data = {"standing": {repeats.key(RED): {"since": "10:30", "entity": RED["entity"], "action": "reduce"}}, "idle": []}
    rep = {"proposals": [{**RED, "proposed": 2100.0}]}
    assert repeats.restate(data, rep, "action_needed", "cut")[0] == "action_needed"


def test_no_data_or_no_actions_leaves_the_verdict():
    assert repeats.restate(None, {"proposals": [RED]}, "action_needed", "x") == ("action_needed", "x")
    assert repeats.restate({"standing": {}, "idle": []}, {"proposals": [KEEP]}, "action_needed", "x")[0] == "action_needed"


def test_the_note_lists_what_is_still_open_and_what_is_idle():
    text = repeats.note({"standing": {"k": {"since": "10:30", "entity": "A", "action": "reduce", "spent": 500.0,
                                            "contribution": None}}, "idle": ["B"]})
    assert "- A — reduce — since 10:30; ₹500 spent since" in text and "NOT DELIVERING" in text and "B" in text
