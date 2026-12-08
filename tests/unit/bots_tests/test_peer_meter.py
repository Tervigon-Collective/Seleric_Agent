"""D-281 campaign / ad meter: profit per rupee on the plan's basis, banded against everyone graded."""

from __future__ import annotations

from datetime import date

import pytest

from seleric_swarm.services.bots import peer_meter, plan

CFG = {"days": 14, "bad_below": -0.5, "good_at": 0.0, "min_spend": 1000.0}


def row(name, spend, net, returns=0.0, channel="meta", ad_id="", ad_name=""):
    return {"campaign_name": name, "finance_channel": channel, "campaign_ad_spend": str(spend), "campaign_net_sales": str(net),
            "campaign_returns_closed": str(returns), "ad_id": ad_id, "ad_name": ad_name}


def test_profit_per_rupee_is_the_plans_model_and_bands_are_break_even_lines():
    rows = [row("A", 10000, 30000), row("B", 10000, 20000, returns=2000), row("C", 10000, 10000), row("D", 10000, 5000),
            row("E", 10000, 40000), row("G", 9000, 90000, channel="google"), row("Unattributed", 5000, 9000),
            row("tiny", 200, 5000)]
    got = peer_meter.grade(rows, "campaign", margin=0.5, rate=0.2, cfg=CFG)
    by = {e["name"]: e for e in got["entities"]}
    assert "G" not in by and "Unattributed" not in by  # Meta only
    assert by["B"]["profit"] == pytest.approx(0.5 * 22000 * 0.8 - 10000)  # returns added back: sales before returns
    assert by["B"]["per_rupee"] == pytest.approx(-0.12)
    assert got["graded"] == 5 and by["tiny"]["band"] is None and by["tiny"]["reason"] == "low_spend"
    # E +0.6, A +0.2 make money; B −0.12 loses a little; C −0.6, D −0.8 lose more than ₹0.50 per ₹
    assert [by[n]["band"] for n in "EABCD"] == ["good", "good", "average", "bad", "bad"]
    assert got["cuts"] == {"low": -0.5, "high": 0.0} and got["entities"][0]["name"] == "E" and got["entities"][-1]["name"] == "tiny"
    even = peer_meter.grade([row("Z", 10000, 10000 / 0.4)], "campaign", margin=0.5, rate=0.2, cfg=CFG)["entities"][0]
    assert even["per_rupee"] == pytest.approx(0.0) and even["band"] == "good"  # break-even counts as making money


def test_ads_are_keyed_by_id_and_graded_without_needing_peers():
    rows = [row("A", 2000, 9000, ad_id="1", ad_name="Same"), row("A", 2000, 1000, ad_id="2", ad_name="Same")]
    got = peer_meter.grade(rows, "ad", margin=0.5, rate=0.2, cfg=CFG)
    assert [(e["id"], e["band"]) for e in got["entities"]] == [("1", "good"), ("2", "bad")]


def test_settings_are_checked():
    assert peer_meter.check({"days": "21", "bad_below": "-0.3", "good_at": 0.1, "min_spend": 0})["days"] == 21
    for bad in ({"days": 3, "bad_below": -0.5, "good_at": 0, "min_spend": 0}, {"days": 14, "bad_below": 0.2, "good_at": 0.1, "min_spend": 0},
                {"days": 14, "bad_below": -1.5, "good_at": 0, "min_spend": 0}, {"days": 14, "bad_below": -0.5, "good_at": 0, "min_spend": -1},
                {"days": 14, "low": 0.3, "high": 0.6, "min_spend": 0}):
        with pytest.raises(peer_meter.SettingsError):
            peer_meter.check(bad)


def test_the_window_is_complete_days_ending_yesterday():
    assert peer_meter.window(14, date(2026, 12, 8)) == (date(2026, 11, 24), date(2026, 12, 7))


def test_plan_summary_keeps_what_the_app_shows_and_tolerates_a_morning_plan():
    p = {"day": "2026-12-08", "forecast": 108145.0, "downside": 90000.0, "strong": 126000.0, "mae": 20000.0, "margin": 0.42,
         "return_rate": 0.15, "campaigns": [{}], "today": {"cut": 15, "placement": 70000.0, "pace_target": 80000.0, "reforecast": 99000.0, "spend": 1}}
    s = plan.summary(p)
    assert s["today"] == {"cut": 15, "placement": 70000.0, "pace_target": 80000.0, "reforecast": 99000.0} and "campaigns" not in s
    assert plan.summary({**p, "today": None})["today"] is None and plan.summary({"no_cut": True})["forecast"] is None
