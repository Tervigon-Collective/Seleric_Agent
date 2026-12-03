"""A06 (Meta Ads): every metric scored against its own history and the assigned goal, and Meta's share of the company goal."""

from datetime import date, timedelta

import pytest
import yaml

from seleric_swarm.paths import repo_root
from seleric_swarm.services.planning import a06 as A

CFG = yaml.safe_load((repo_root() / "config" / "planning.yaml").read_text())["a06"]
END = date(2026, 11, 30)


def days(n=60, **over):
    base = {"ssot_campaign_ad_spend": 35_000.0, "ssot_campaign_orders": 25.0, "ssot_campaign_net_profit": -3_000.0}
    return {END - timedelta(days=i): {**base, **({k: f(i) for k, f in over.items()})} for i in range(n)}


def meter(series, mid, goals=None):
    return next(m for m in A.meters(series, END, CFG, goals or {}) if m["id"] == mid)


def test_a_ratio_is_summed_over_the_window_not_averaged():
    s = days(ssot_campaign_orders=lambda i: 10.0 if i % 2 else 40.0)
    assert meter(s, "cpa")["value"] == pytest.approx(7 * 35_000 / (4 * 40 + 3 * 10))


def test_cpa_can_be_normal_for_its_history_and_still_lose_money():
    """October: CPA above break-even scores worst against the goal while being ordinary against history."""
    s = days(ssot_campaign_orders=lambda i: (23.0, 22.0, 24.0)[i // 7 % 3])
    m = meter(s, "cpa", {"cpa": (1_000.0, 1_051.0)})
    assert m["vs_goal"]["band"] == "Critical" and m["vs_normal"]["score"] < 0.8


def test_no_spend_or_too_few_orders_is_never_healthy():
    empty = days(ssot_campaign_ad_spend=lambda i: 0.0 if i < 7 else 35_000.0, ssot_campaign_orders=lambda i: 0.0 if i < 7 else 25.0)
    assert (meter(empty, "cpa")["vs_normal"]["score"], meter(empty, "cpa")["reason"]) == (None, "no_spend")
    few = days(ssot_campaign_orders=lambda i: 0.5 if i < 7 else 25.0)
    assert (meter(few, "cpa")["reason"], meter(few, "cpa")["value"]) == ("too_few_orders", 70_000.0)


def test_a_missing_day_is_missing_not_zero():
    s = days()
    del s[END - timedelta(days=2)]
    assert meter(s, "cpa")["reason"] == "incomplete"


def test_closure_reproduces_novembers_loss_and_says_what_is_short():
    nov = {"spend": 1_083_257.0, "orders": 789.0, "contribution": 1_014_709.0, "net_sales": 1_696_350.0}
    out = A.closure(nov, budget=1_083_257.0, target=50_000.0)
    assert out["expected_profit"] == pytest.approx(-68_548, abs=1)
    assert out["shortfall"] == pytest.approx(118_548, abs=1)
    assert out["cpa_needed"] == pytest.approx(1_083_257 * (1_014_709 / 789) / (50_000 + 1_083_257))
    assert out["meets_share"] is False


def test_closure_without_metas_share_is_unknown():
    nov = {"spend": 1.0, "orders": 1.0, "contribution": 1.0, "net_sales": 1.0}
    out = A.closure(nov, budget=None, target=-70_000.0)
    assert out["meets_share"] is None and out["missing"] == ["meta_monthly_budget"]
