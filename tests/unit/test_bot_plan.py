"""D-276: the day-plan math, on hand-computable data."""

from datetime import date, timedelta

from seleric_swarm.services.bots import plan

DAY = date(2026, 12, 13)  # a Sunday
CFG = {**plan.DEFAULTS}
# settled orders: Shopify sales before returns 1,00,000 with 8,000 returns + 2,000 RTO → 10%; margin 55,000 / 1,00,000
SETTLED = {"from": "x", "to": "y", "return_revenue": 8_000.0, "rto_revenue": 2_000.0,
           "shopify": {"gross_sales": 1_05_000.0, "discounts": 3_000.0, "cancels": 2_000.0,
                       "contribution_before_ads": 55_000.0, "net_sales": 1_00_000.0}}


def _daily(sales_by_offset: dict[int, float] | None = None, returns: dict[int, float] | None = None) -> dict:
    out = {}
    for i in range(1, 91):
        d = (DAY - timedelta(days=i)).isoformat()
        ret = (returns or {}).get(i, 2_000.0)
        sales = (sales_by_offset or {}).get(i, 100_000.0)
        out[d] = {"net_sales": sales - ret, "returns_closed": ret, "sales_br": sales, "contribution_before_ads": 55_000.0,
                  "placement": 120_000.0, "placement_orders": 40.0, "sessions": 2_000.0, "add_to_cart_rate": 0.04,
                  "checkout_rate": 0.02, "conversion_rate": 0.015}
    return out


def _data(daily: dict, **extra) -> dict:
    return {"daily": daily, "hourly": {}, "sessions_h": {}, "campaigns": [], "sku": [], "spend_h": {}, "settled": SETTLED} | extra


def test_forecast_weights_and_bulk_postings_do_not_move_it():
    sundays = {7 * i: 80_000.0 for i in range(1, 13)}
    daily = _daily(sundays)
    f = plan.forecast(daily, DAY, CFG)
    last7 = (6 * 100_000 + 80_000) / 7
    assert abs(f["value"] - (0.5 * 80_000 + 0.25 * 80_000 + 0.25 * last7)) < 1e-6
    # a ₹3 lakh bulk return posting on one day leaves sales before returns, and so the forecast, unchanged
    bulk = _daily(sundays, {3: 300_000.0})
    assert plan.forecast(bulk, DAY, CFG)["value"] == f["value"]
    assert plan.bulk_postings(bulk, DAY, 3.0) == {(DAY - timedelta(days=3)).isoformat(): 300_000.0}


def test_settled_rates():
    rate, margin = plan.settled_rates(SETTLED)
    assert abs(rate - 0.10) < 1e-12 and abs(margin - 0.55) < 1e-12


def test_cap_opening_and_scenarios():
    p = plan.compute(_data(_daily()), DAY, CFG)
    assert p["sales_forecast"] == 100_000.0 and p["mae"] == 0.0  # flat history: every replay is exact
    assert abs(p["forecast"] - 90_000.0) < 1e-6  # 1,00,000 x (1 − 10%)
    assert abs(p["cap"] - 36_000.0) < 1e-6 and abs(p["opening"] - 28_800.0) < 1e-6 and abs(p["reserve"] - 7_200.0) < 1e-6
    assert abs(p["k"] - 100_000 / 120_000) < 1e-9
    assert p["forecast_source"] == "sunday_weights"
    blocks = plan.blocks(p, _data(_daily()), DAY, CFG)
    # central / reserve used: 55% x 90,000 − 36,000 = 13,500
    assert "| Expected day, reserve spent | ₹90,000 | ₹36,000 | ₹13,500 |" in blocks["[[PLAN_FORECAST]]"]


def test_tool_forecast_metrics_drives_net_and_cap():
    """Production path: net = forecasted gross − returns; spend cap uses that net."""
    gross = 80_000.0 / 0.9
    tool_fc = {"net": 80_000.0, "p50": 80_000.0, "p10": 60_000.0, "p90": 1_00_000.0,
               "downside": 60_000.0, "strong": 1_00_000.0, "mae": 20_000.0,
               "sales_before_returns": gross, "estimated_returns": gross - 80_000.0,
               "engine": "chronos-2", "source": "forecast_metrics"}
    p = plan.compute(_data(_daily()), DAY, CFG, tool_fc=tool_fc)
    assert p["forecast_source"] == "forecast_metrics" and p["forecast_engine"] == "chronos-2"
    assert abs(p["sales_forecast"] - gross) < 1e-6  # forecasted gross
    assert abs(p["forecast"] - 80_000.0) < 1e-6  # net = gross − returns
    assert abs(p["cap"] - 32_000.0) < 1e-6 and abs(p["opening"] - 25_600.0) < 1e-6
    assert abs(p["downside"] - 60_000.0) < 1e-6 and abs(p["strong"] - 1_00_000.0) < 1e-6
    text = plan.blocks(p, _data(_daily()), DAY, CFG)["[[PLAN_FORECAST]]"]
    assert "gross sales" in text and "Net sales = gross − returns = ₹80,000" in text
    assert "₹60,000 on a weak day to ₹1,00,000 on a strong day" in text
    # the report is for business readers: no tool, engine or quantile names
    assert not any(w in text for w in ("Chronos", "chronos", "forecast_metrics", "P10", "P50", "P90", "Tool call"))
    s = plan.summary(p)
    assert s["forecast"] == s["p50"] == 80_000.0 and s["forecast_source"] == "forecast_metrics"
    assert abs(s["sales_before_returns"] - gross) < 1e-6


def test_hour_share_reforecast_and_release():
    hourly = {}
    for i in range(1, 91):
        d = (DAY - timedelta(days=i)).isoformat()
        for h in range(24):
            hourly[(d, h)] = (5_000.0, 1.0)  # 1,20,000 a day, flat: share by 11:00 = 11/24
    hourly[(DAY.isoformat(), 9)] = (60_000.0, 3.0)
    data = _data(_daily(), hourly=hourly, spend_h={9: 4_000.0, 12: 999.0})
    p = plan.compute(data, DAY, CFG, cut_hour=10)  # data complete through 10:59 → cut 11:00
    t = p["today"]
    assert t["cut"] == 11 and t["placement"] == 60_000.0 and t["spend"] == 4_000.0 and t["orders"] == 3.0
    assert abs(t["share"] - 11 / 24) < 1e-9
    re_net = 60_000 / (11 / 24) * (100_000 / 120_000) * 0.9
    assert abs(t["reforecast"] - re_net) < 1e-6
    assert t["release_ok"] is (0.55 * re_net - 36_000 >= 5_000)
    assert abs(t["allowance"] - min(36_000 - 4_000, 0.55 * re_net - 4_000 - 5_000)) < 1e-6
    assert abs(p["checkpoints"][0]["target"] - 120_000 * 11 / 24) < 1e-6
    assert t["released"] is False and t["allowed_now"] == 28_800.0 - 4_000.0  # before release hour: opening ceiling only
    hourly[(DAY.isoformat(), 9)] = (150_000.0, 9.0)  # a strong day: reforecast 1,50,000 net at an 18:00 cut
    late = plan.compute(data, DAY, CFG, cut_hour=17)  # complete through 17 → cut label 18
    assert late["today"]["released"] is True and late["today"]["allowed_now"] == late["today"]["allowance"]
    # Clock past release but settled cut still short of it → reserve stays closed
    early_cut = plan.compute(data, DAY, CFG, cut_hour=15, now_hour=17)  # cut label 16
    assert early_cut["today"]["released"] is False


def test_campaign_signals_rank_by_profit_per_rupee():
    rows = []
    for i in range(1, 12):
        d = (DAY - timedelta(days=i)).isoformat()
        # margin 0.5, rate 0.2: modelled profit = 0.4 x sales before returns − spend
        rows += [{"day": d, "name": "A", "channel": "meta", "profit": 0.0, "spend": 1000.0, "orders": 1.0, "sales_br": 2750.0},
                 {"day": d, "name": "B", "channel": "meta", "profit": -9e5, "spend": 1000.0, "orders": 1.0, "sales_br": 3250.0},
                 {"day": d, "name": "C", "channel": "google", "profit": 0.0, "spend": 500.0, "orders": 0.0, "sales_br": 1000.0}]
    y = (DAY - timedelta(days=1)).isoformat()
    rows += [{"day": y, "name": "N", "channel": "meta", "profit": 0.0, "spend": 50.0, "orders": 1.0, "sales_br": 500.0},
             {"day": (DAY - timedelta(days=4)).isoformat(), "name": "Off", "channel": "meta", "profit": 0.0, "spend": 90.0,
              "orders": 1.0, "sales_br": 900.0}]
    out = plan.campaign_rows(rows, DAY, 10, 0.5, 0.2)
    assert [(a["name"], a["signal"]) for a in out] == [("B", "Fund first"), ("A", "Fund first"), ("N", "Watch (new)"), ("C", "Reduce")]
    # B: (0.4 x 3,250 − 1,000) = 300 a day; prior 10 days = 3,000; a −9 lakh dashboard posting does not change the signal
    assert abs(out[0]["p_profit"] - 3000.0) < 1e-6 and abs(out[0]["y_profit"] - 300.0) < 1e-6 and out[0]["p_dash"] == -9e6
    # 'Off' did not spend yesterday: left out


def test_release_allowance():
    assert plan.release_allowance(40_000, 30_000, 12_000, 5_000) == 7_000
    assert plan.release_allowance(40_000, 38_000, 12_000, 5_000) == 2_000
    assert plan.release_allowance(40_000, 30_000, 3_000, 5_000) == 0.0


def test_sku_windows_and_pipe_in_names():
    d = (DAY - timedelta(days=1)).isoformat()
    out = plan.sku_windows([(d, 10, "X | Unisex", 2.0), (d, 12, "X | Unisex", 1.0), (d, 21, "Y", 1.0)], [d], [], 6)
    assert out[0] == {"product": "X | Unisex", "recent": [2.0, 1.0, 0, 0, 0], "weekdays": [0, 0, 0, 0, 0]}
    assert plan._table(["a"], [["X | Unisex"]]).splitlines()[-1] == "| X / Unisex |"


def test_title_date():
    assert plan.title_date("2026-12-07") == "Monday 7 December 2026"
    assert plan.title_date("2026-12-07", 12) == "Monday 7 December 2026, to 12:00 IST"


def test_release_needs_clock_and_settled_cut():
    # D-289: reserve opens only when clock AND cut through release_hour (17:00) are both ready.
    hourly = {((DAY - timedelta(days=i)).isoformat(), h): (5_000.0, 1.0) for i in range(1, 91) for h in range(24)}
    hourly[(DAY.isoformat(), 9)] = (150_000.0, 9.0)  # strong day
    data = _data(_daily(), hourly=hourly, spend_h={9: 4_000.0})
    lagging = plan.compute(data, DAY, CFG, cut_hour=14, now_hour=17)["today"]  # cut through 15:00 only
    assert lagging["release_ok"] and not lagging["released"] and lagging["allowed_now"] == 28_800.0 - 4_000.0
    ready = plan.compute(data, DAY, CFG, cut_hour=16, now_hour=17)["today"]  # cut through 17:00
    assert ready["release_ok"] and ready["released"] and ready["allowed_now"] == ready["allowance"]
    early = plan.compute(data, DAY, CFG, cut_hour=16, now_hour=16)["today"]
    assert not early["released"] and early["allowed_now"] == 28_800.0 - 4_000.0


def test_bad_inputs_fail_clearly_not_midway():
    import pytest

    with pytest.raises(ValueError, match="settled_days"):
        plan.check_config({"settled_days": [60, 31]})
    with pytest.raises(ValueError, match="weights"):
        plan.check_config({"weights": {"last_7": 0}})
    losing = {**SETTLED, "shopify": {**SETTLED["shopify"], "contribution_before_ads": -1.0}}
    with pytest.raises(ValueError, match="margin"):
        plan.compute(_data(_daily(), settled=losing), DAY, CFG)
    with pytest.raises(ValueError, match="time column"):
        plan._stamp({"net_sales": 1})
    # no placement history: pacing is '—', the rest of the plan still renders
    daily = {d: {k: v for k, v in r.items() if k != "placement"} for d, r in _daily().items()}
    p = plan.compute(_data(daily), DAY, CFG)
    assert p["k"] is None and "—" in plan.blocks(p, _data(daily), DAY, CFG)["[[PLAN_FORECAST]]"]


def test_live_budgets_by_exact_name_only():
    live = {"meta_campaigns_list": {"rows": {"id=1": {"daily_budget": 3000.0, "delivering": True},
                                             "id=2": {"daily_budget": 2500.0, "delivering": False}},
                                    "names": {"id=1": "TH-487-COMFY-25NOV", "id=2": "TH-1 | Sale"}}}
    camps = [{"name": "TH-487-COMFY-25NOV", "channel": "meta"}, {"name": "TH-1 / Sale", "channel": "meta"},
             {"name": "TH-487-COMFY", "channel": "meta"}, {"name": "PMax", "channel": "google"},
             {"name": "Unattributed", "channel": "—"}]
    plan.live_budgets(camps, live)
    assert [c["budget"] for c in camps] == ["₹3,000", "₹2,500", "not active", "—", "—"]
    assert [c.get("no_ad") for c in camps[:3]] == [False, True, True]  # absent from ACTIVE list = no_ad
    plan.live_budgets(camps, {"meta_campaigns_list": {"rows": None}})
    assert camps[0]["budget"] == "not read"


def test_blocks_follow_the_reference_layout():
    """D-279: page 1 = three tiles; campaigns = all that spent, one row each; pace on page 4."""
    p = plan.compute(_data(_daily()), DAY, CFG)
    b = plan.blocks(p, _data(_daily()), DAY, {**CFG, "actions": plan.DEFAULTS["actions"]})
    assert b["[[PLAN_EXECUTION]]"].splitlines()[0] == "| Expected net sales today | Ad spend limit until 5 p.m. | Maximum ad spend today |"
    assert "Checkpoint" not in b["[[PLAN_EXECUTION]]"]
    assert "Back-test day" not in b["[[PLAN_FORECAST]]"] and "Pacing:" in b["[[PLAN_FORECAST]]"]
    head = next(line for line in b["[[PLAN_CAMPAIGNS]]"].splitlines() if line.startswith("| Campaign"))
    assert head.count("|") == 5 and "| Unattributed |" not in b["[[PLAN_CAMPAIGNS]]"]
    many = [{"name": f"C{i}", "channel": "meta", "signal": "Fund first" if i == 0 else "Reduce", "y_spend": float(i),
             "y_profit": -1.0, "p_profit": -1.0, "y_orders": 3.0, "budget": "₹1", "no_ad": i == 14} for i in range(15)]
    text = plan._campaigns({**p, "campaigns": many, "actions": plan.DEFAULTS["actions"]}, DAY, 10)
    rows = [line for line in text.splitlines() if line.startswith("| C") and not line.startswith("| Campaign")]
    assert len(rows) == 15  # every campaign that spent — no 9-row cap, no paired rows
    assert rows[0] == "| C0 | −₹1 | −₹1 | First priority. 3 orders yesterday. |"
    assert rows[1] == "| C14 | −₹1 | −₹1 | Pause: budget set but no active ad. |"  # next by y_spend among Reduce
    assert rows[-1] == "| C1 | −₹1 | −₹1 | Reduce first; keep outside the priority budget. |"
    assert "All 15 campaigns that spent yesterday" in text and "smaller campaigns" not in text


def test_hour_windows_follow_checkpoints():
    assert plan.hour_windows([11, 14, 17, 20]) == ((0, 11), (11, 14), (14, 17), (17, 20), (20, 24))
    assert plan.hour_windows([12, 18]) == ((0, 12), (12, 18), (18, 24))
    assert plan.WINDOWS == plan.hour_windows()


def test_sku_timing_and_control_recheck():
    assert plan._sku_action({"recent": [1, 1, 1, 1, 1], "weekdays": [0] * 5}, "Sunday") == "Too few orders to time"
    assert plan._sku_action({"recent": [10, 9, 3, 3, 4], "weekdays": [2, 6, 1, 1, 0]}, "Sunday") == "Push 11–14"
    assert plan._sku_action({"recent": [5, 3, 3, 9, 4], "weekdays": [2, 9, 1, 1, 0]}, "Sunday") == "Push 17–20; Sundays lean 11–14"
    a = {"signal": "Control", "y_profit": -5.0, "y_orders": 1.0}
    assert plan._action(a, False, "2 p.m.", plan.DEFAULTS["actions"]) == "Control budget. Recheck at 2 p.m."
    assert plan._action({**a, "no_ad": True}, False, "2 p.m.", plan.DEFAULTS["actions"]).endswith("2 p.m. No active ad.")
    with __import__("pytest").raises(ValueError, match="actions"):
        plan.check_config({"actions": {"scale": "x"}})


def test_tracking_goes_before_the_outcome_line():
    from seleric_swarm.services.bots import report

    out = report.final_answer("Head", ["**Last brief's decisions: what was done**\n\n| a | b |"], "action_needed", "x")
    assert out.splitlines()[-1] == "OUTCOME: action_needed — x" and "| a | b |" in out
    assert report.final_answer("Head", [""], None, "") == "Head"


def test_checkpoint_decision_needs_settled_prior_hour():
    # Decision at H needs cut through H:00. Same for every checkpoint, not only 17.
    cps = [11, 14, 17, 20]
    assert plan.pending_checkpoint(10, now_hour=10, checkpoints=cps) is None  # before first checkpoint
    assert plan.pending_checkpoint(10, now_hour=11, checkpoints=cps) == 11
    assert plan.pending_checkpoint(11, now_hour=11, checkpoints=cps) is None
    assert plan.pending_checkpoint(13, now_hour=14, checkpoints=cps) == 14
    assert plan.pending_checkpoint(16, now_hour=17, checkpoints=cps) == 17
    assert plan.pending_checkpoint(17, now_hour=17, checkpoints=cps) is None
    assert plan.pending_checkpoint(17, now_hour=20, checkpoints=cps) == 20
    assert plan.pending_checkpoint(None, now_hour=17, checkpoints=cps) == 17
    # back-compat alias for the release-hour-only check
    assert plan.five_pm_cut_ready(16, now_hour=17, release_hour=17) is False
    assert plan.five_pm_cut_ready(17, now_hour=17, release_hour=17) is True
