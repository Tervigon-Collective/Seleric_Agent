from datetime import date, timedelta

import pytest

from seleric_swarm.causal.today import build, group

DAY = date(2026, 12, 21)  # a Monday


def _hours(sales: float, orders: float, visits: float, carts: float, spend: float = 0.0) -> list[list[float]]:
    return [[sales, orders, visits, carts, spend] for _ in range(24)]  # flat day: by noon half of it is in


def _base(hour: int = 12, minute: int = 0) -> dict:
    hist = [{"day": (DAY - timedelta(k)).isoformat(), "hours": _hours(1000, 1, 50, 5)} for k in range(1, 29)]
    today = [[2000, 1, 40, 4, 300] if x < hour else [0, 0, 0, 0, 0] for x in range(24)]
    names = ["v_meta", "v_google", "v_unpaid", "o_meta", "o_google", "o_unpaid", "meta", "google"]
    return {"as_of": f"{DAY}T{hour:02d}:{minute:02d}+05:30", "hour": hour, "minute": minute,
            "today": {"day": DAY.isoformat(), "hours": today}, "history": hist,
            "sources": {"counts": names, "today": {"day": DAY.isoformat(), "hours": [[20, 12, 8, 1, 0, 0, 0, 0] if x < hour else [0] * 8 for x in range(24)]}}}


HOT = {
    "forecast": {"sales_before_returns": 30000.0, "p50": 27000.0, "p10": 18000.0, "p90": 36000.0, "return_rate": 0.1,
                 "margin": 0.6, "engine": "chronos-2"},
    "ad_spend": {"spend": 2500.0}, "google_ad_spend": {"spend": 1100.0}, "total_ad_spend": 3600.0,
    "channels": [{"lt_channel": "ig_feed", "net_sales": 9000.0}, {"lt_channel": "google_free_listing", "net_sales": 500.0},
                 {"lt_channel": "exchange_replacement", "net_sales": 800.0}],
    "meta_campaigns": [{"campaign_id": "1", "name": "A", "spend": 2000.0}, {"campaign_id": "2", "name": "B", "spend": 500.0}],
    "attr_campaigns": [{"lt_campaign_id": "1", "orders": 3, "net_sales": 6000.0},
                       {"lt_campaign_id": "__none__", "lt_campaign_name": "(no campaign)", "orders": 2, "net_sales": 1500.0}],
}


def test_expected_by_now_is_todays_forecast_over_a_usual_same_weekday_and_the_gap_inputs_line_up() -> None:
    r = build(_base(), HOT)
    e = r["expected"]
    assert e["days"] == ["2026-12-14", "2026-12-07", "2026-11-30", "2026-11-23"]  # the Campaign Pilot's four weekdays
    assert e["share_sales"] == pytest.approx(0.5) and e["sales"] == pytest.approx(15000)
    # the forecast (30k) is above a usual day (24k): volume scales by 1.25, the usual rates and ₹1,000 order value stay
    assert e["visits"] == pytest.approx(750) and e["carts"] == pytest.approx(75) and e["orders"] == pytest.approx(15)
    assert e["sales"] / e["orders"] == pytest.approx(1000)
    assert sum(e["hours"]) == pytest.approx(30000)
    assert r["today"] == {"sales": 24000, "orders": 12, "visits": 480, "carts": 48, "spend": 3600, "meta_spend": 2500, "google_spend": 1100}
    assert r["day_end"] == pytest.approx(48000)
    assert r["forecast"]["low"] == pytest.approx(20000) and r["forecast"]["high"] == pytest.approx(40000)  # net band to gross
    assert r["forecast"]["gross"] == 30000 and r["forecast"]["net"] == 27000  # the model's own figures, unconverted


def test_sales_are_on_the_forecasts_basis_gross_after_discounts_before_returns() -> None:
    # _deep: ₹2,000 an hour today with ₹100 off; a usual hour ₹1,000 with ₹50 off
    r = build(_deep(), HOT)
    assert r["today"]["sales"] == pytest.approx(12 * 1900) and r["hours"][0][0] == pytest.approx(1900)
    assert r["drivers"]["nodes"]["sales"]["usual"] == pytest.approx(12 * 950)
    assert r["drivers"]["nodes"]["order_value"]["usual"] == pytest.approx(950)
    # the house profit model on that basis: margin x sales after discounts x (1 - returns)
    assert r["profit"]["contribution"] == pytest.approx(0.6 * 12 * 1900 * 0.9)
    assert r["forecast"]["gross"] == 30000 and r["expected"]["sales"] == pytest.approx(15000)


def test_profit_is_the_house_model_and_sources_and_campaigns_are_todays() -> None:
    r = build(_base(), HOT)
    assert r["profit"]["contribution"] == pytest.approx(0.6 * 24000 * 0.9) and r["profit"]["profit"] == pytest.approx(0.6 * 24000 * 0.9 - 3600)
    assert r["sources"]["meta"] == {"visits": 240, "orders": 12, "sales": 9000, "spend": 2500}
    assert r["sources"]["unpaid"]["sales"] == 500  # free listings are unpaid; exchanges are in no group
    assert [(c["name"], c["orders"]) for c in r["campaigns"]] == [("A", 3), ("B", 0), ("(no campaign)", 2)]
    assert group("meta_unrendered") == "meta" and group("google_pmax") == "google" and group("organic") == "unpaid"


def test_early_in_the_day_there_is_no_projection_and_no_hot_store_leaves_todays_sales_standing() -> None:
    assert build(_base(hour=3), HOT)["day_end"] is None  # a flat day has 1/8 in by 3am
    r = build(_base(), {})
    assert r["forecast"] is None and r["expected"] is None and r["profit"]["profit"] is None
    assert r["today"]["sales"] == 24000 and r["today"]["spend"] == 3600  # spend from the hourly ad tables


def _deep(hour: int = 12) -> dict:
    """``_base`` plus the detail block: usual hour = 40 product views, 3 checkouts, 1 order (new, prepaid), ₹50 off,
    Meta ₹100 for 1,000 impressions and 20 link clicks; today busier at the top and better at checkout."""
    b = _base(hour)
    names = ["views", "checkouts", "new", "cod", "disc", "m_spend", "m_imp", "m_clk", "g_imp", "g_clk"]
    b["detail"] = {"counts": names,
                   "today": {"day": DAY.isoformat(), "hours": [[36, 3, 0.5, 0.5, 100, 200, 1600, 30, 500, 10] if x < hour else [0] * 10 for x in range(24)]},
                   "history": [{"day": d["day"], "hours": [[40, 3, 1, 0, 50, 100, 1000, 20, 400, 8]] * 24} for d in b["history"]]}
    b["sources"]["history"] = [{"day": d["day"], "hours": [[25, 15, 10, 0.5, 0.3, 0.2, 100, 50]] * 24} for d in b["history"]]
    return b


def test_the_gap_to_a_usual_weekday_splits_exactly_over_five_funnel_steps_and_by_who_brought_the_visits() -> None:
    r = build(_deep(), HOT)
    g = r["drivers"]
    nodes = g["nodes"]
    assert g["note"] is None and [s["id"] for s in g["steps"]] == ["visits", "view_rate", "cart_rate", "order_rate", "order_value"]
    # against a usual Monday by noon (₹11,400 after discounts), unscaled: the forecast's pace (₹15,000) is beside it, not in it
    assert nodes["sales"]["usual"] == pytest.approx(11400) and r["expected"]["sales"] == pytest.approx(15000)
    assert sum(s["effect"] for s in g["steps"]) == pytest.approx(22800 - 11400)
    assert sum(nodes[f"{x}_visits"]["effect"] for x in ("meta", "google", "unpaid")) == pytest.approx(nodes["visits"]["effect"])
    assert nodes["unpaid_visits"]["today"] == 480 - 240 - 144 == r["sources"]["unpaid"]["visits"]  # one unpaid figure
    assert nodes["google_visits"]["usual"] == pytest.approx(180) and nodes["google_visits"]["scope"] == "weekday"
    assert nodes["view_rate"]["usual"] == pytest.approx(0.8) and nodes["order_value"]["usual"] == pytest.approx(950)
    assert nodes["order_rate"]["usual"] == pytest.approx(0.2) and nodes["view_rate"]["scope"] == "day"
    # ad delivery over the complete hours before the latest one in today's ad table (here 0-10): ₹2,200 / 17,600
    assert g["ad_hours"] == {"meta": 11, "google": 11}
    assert nodes["meta_cpm"]["today"] == pytest.approx(125) and nodes["meta_cpm"]["usual"] == pytest.approx(100)
    assert nodes["google_spend"]["usual"] == pytest.approx(550) and nodes["google_spend"]["through"] == 11
    assert nodes["meta_spend"]["today"] == 2500 and nodes["meta_spend"]["usual"] == pytest.approx(1200)
    assert nodes["discount_rate"]["usual"] == pytest.approx(50 / 950) and nodes["cod_share"]["today"] == pytest.approx(0.5)
    # rates range over every earlier day (28 here), volumes over the same weekdays (4 here)
    assert (g["days"], g["weekdays"]) == (28, 4)
    p = nodes["profit"]
    assert p["effect"] == pytest.approx(p["today"] - p["usual"]) == pytest.approx(nodes["contribution"]["effect"] + nodes["spend"]["effect"])


def test_a_day_the_hourly_ad_table_missed_sets_no_meta_range_or_usual() -> None:
    b = _deep()
    gap = b["history"][6]["day"]  # a Monday, one of the four usual ones
    d = b["detail"]["counts"]
    for name in ("m_spend", "m_imp", "m_clk"):
        b["detail"]["history"][6]["hours"] = [r[:d.index(name)] + [0] + r[d.index(name) + 1:] for r in b["detail"]["history"][6]["hours"]]
    m = b["sources"]["counts"].index("meta")
    b["sources"]["history"][6]["hours"] = [r[:m] + [0] + r[m + 1:] for r in b["sources"]["history"][6]["hours"]]
    b["ad_gaps"] = {"meta": [gap], "google": []}
    nodes = build(b, HOT)["drivers"]["nodes"]
    assert nodes["meta_spend"]["lo"] > 0 and nodes["meta_spend"]["usual"] == pytest.approx(1200)  # the other three Mondays
    assert nodes["meta_cpm"]["usual"] == pytest.approx(100)
    assert nodes["google_spend"]["usual"] == pytest.approx(550)  # Google's table had the day: untouched


def test_no_split_when_orders_are_thin_or_part_of_the_funnel_is_missing() -> None:
    assert build(_deep(hour=3), HOT)["drivers"]["note"].startswith("Too few orders")
    b = _deep()
    for row in b["detail"]["today"]["hours"]:
        row[0] = 0  # no product views recorded yet
    g = build(b, HOT)["drivers"]
    assert g["steps"] is None and "product views" in g["note"]
    assert build(_base(), HOT)["drivers"] is None  # no detail block: no graph numbers, the rest stands
