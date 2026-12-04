"""The shadow planner: one plan against shared cash, stock and dispatch, and an honest answer when no plan reaches the goal."""

import copy
import subprocess
import sys
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest
import yaml

from seleric_swarm.services.planning import decide as D
from seleric_swarm.services.planning import records
from seleric_swarm.services.planning import solver as S

RECORDS = records.Objectives.model_validate(yaml.safe_load((Path(__file__).parents[1] / "fixtures/planning/objectives.yaml").read_text()))
ROOMY = S.Limits(cash={0: 5_000_000, 30: 5_000_000}, cash_floor=500_000, accepted_loss=100_000, dispatch=1_000, ad_budget=1_000_000, stock={"A": 1_000})
MET = S.Target(sales=300_000, profit=60_000, sales_goal=300_000, min_profit=30_000, min_margin=0.1)


def cash(amount):
    return {0: amount, 30: amount}


def option(owner="c1", spend=10_000.0, orders=20.0, adverse=8.0, per_order=954.0, sales=2_000.0, blocked=None, units=None):
    """``orders`` / ``adverse``: extra orders expected, and in the bad case."""
    return S.Option(owner=owner, campaign_id=owner, name=owner, step="raise" if spend > 0 else "lower", findings=(f"f-{owner}",), spend=spend,
                    orders=orders, sales=orders * sales, profit=orders * per_order - spend, adverse=adverse * per_order - spend,
                    units=units if units is not None else {"A": max(orders, 0)}, blocked=blocked)


def reply(plan, role):
    return next(r for r in plan["replies"] if r["role"] == role)


def test_the_reviews_ten_thousand_rupees_is_vetoed_by_cash():
    out = S.solve([option()], replace(ROOMY, cash=cash(506_000)), MET, days=1)
    assert (out["wanted"]["profit"], out["wanted"]["adverse"]) == (9_080, -2_368)
    finance = reply(out["wanted"], "Finance")
    assert (finance["reply"], finance["short"], finance["cash_after"]) == ("veto", 4_000, 496_000)
    assert out["verdict"] == "reject" and out["best"]["changes"] == [] and out["next"]["owner"] == "Finance"


def test_a_plan_that_meets_every_goal_is_feasible():
    out = S.solve([option(orders=50, adverse=40)], ROOMY, replace(MET, sales=210_000, profit=10_000), days=7)
    assert (out["verdict"], out["feasibility"]) == ("act", "feasible")
    assert out["goal"] == {"reached": True, "remaining": {"sales": 0, "profit": 0, "cash": 0}} and out["next"] is None


@pytest.mark.parametrize(("limits", "role", "short"), [
    ({"stock": {"A": 30}}, "Inventory", 10), ({"dispatch": 30}, "Warehouse", 10), ({"cash": cash(515_000)}, "Finance", 5_000),
    ({"ad_budget": 15_000}, "Marketing", 5_000)])
def test_individually_profitable_campaigns_can_exceed_what_they_share(limits, role, short):
    two = [option("c1", adverse=15), option("c2", adverse=15)]
    out = S.solve(two, replace(ROOMY, **limits), MET, days=1)
    assert len(out["best"]["changes"]) == 1
    assert (reply(out["wanted"], role)["reply"], reply(out["wanted"], role)["short"]) == ("veto", short)


def test_dispatch_must_also_hold_if_a_raise_works_better_than_expected():
    busy = replace(option(), busy_orders=40.0)
    out = S.solve([busy], replace(ROOMY, dispatch=30), MET, days=1)
    assert (reply(out["wanted"], "Warehouse")["reply"], reply(out["wanted"], "Warehouse")["short"]) == ("veto", 10)
    assert reply(S.solve([option()], replace(ROOMY, dispatch=30), MET, days=1)["wanted"], "Warehouse")["reply"] == "approve"


@pytest.mark.parametrize(("limits", "role"), [
    ({"cash": {}}, "Finance"), ({"cash": {0: 5_000_000}}, "Finance"), ({"accepted_loss": None}, "Finance"), ({"dispatch": None}, "Warehouse"),
    ({"stock": {}}, "Inventory"), ({"ad_budget": None}, "Marketing")])
def test_an_unknown_limit_blocks_a_raise_and_is_not_called_infeasible(limits, role):
    out = S.solve([option(orders=50, adverse=8)], replace(ROOMY, **limits), replace(MET, sales=210_000, profit=10_000), days=7)
    assert out["verdict"] == "needs_evidence" and out["best"]["changes"] == [] and out["feasibility"] == "insufficient_evidence"
    assert reply(out["wanted"], role)["reply"] == "needs_evidence"


def test_a_raise_without_a_campaign_to_product_mapping_needs_evidence():
    out = S.solve([replace(option(), units=None)], ROOMY, MET, days=1)
    assert reply(out["wanted"], "Inventory")["reply"] == "needs_evidence" and out["best"]["changes"] == []


def test_the_lowest_dated_balance_counts_because_ads_are_paid_before_receipts():
    dip = replace(ROOMY, cash={0: 900_000, 3: 530_000, 6: 900_000})  # day 3 has already lost four days of spend
    finance = reply(S.solve([option()], dip, MET, days=7)["wanted"], "Finance")
    assert (finance["reply"], finance["cash_after"], finance["short"]) == ("veto", 490_000, 10_000)


def test_moving_budget_beats_a_raise_when_the_ad_budget_is_full():
    full = replace(ROOMY, ad_budget=0, cash=cash(500_000))
    moves = [option("winner", spend=600, orders=2, adverse=1), option("loser", spend=-600, orders=-0.2, adverse=-0.4, units={})]
    out = S.solve(moves, full, replace(MET, profit=0), days=7)
    assert (out["best"]["kind"], out["best"]["spend"]) == ("reallocate", 0) and out["by_kind"]["raise"] is None
    assert out["best"]["profit"] > out["by_kind"]["reduce"]["profit"]


def test_doing_nothing_wins_when_every_change_loses_money():
    out = S.solve([option(orders=5, adverse=2), option("c2", spend=-600, orders=-2, adverse=-3)], ROOMY, MET, days=7)
    assert out["best"]["kind"] == "nothing" and out["verdict"] == "nothing_to_decide" and out["feasibility"] == "feasible"


def test_two_changes_to_one_budget_never_combine():
    out = S.solve([option(), option(spend=20_000, orders=40, adverse=30)], ROOMY, MET, days=1)
    assert len(out["wanted"]["changes"]) == 1


def test_no_plan_reaching_the_goal_reports_the_gap_and_the_next_owner():
    good = [option(c, spend=300, orders=1, adverse=0.5) for c in "abc"]
    levers = {"conversion": (0.0148, 0.025, "Website"), "order_value": (2061.0, 2000.0, "Merchandising")}
    out = S.solve(good, ROOMY, replace(MET, sales=100_000, profit=0), days=7, levers=levers)
    assert len(out["best"]["changes"]) == 3 and out["feasibility"] == "none_among_compared"
    assert out["goal"]["remaining"] == {"sales": 194_000, "profit": 30_000 - 3 * 654, "cash": 0}
    assert out["next"]["owner"] == "Website" and "conversion" in out["next"]["why"]


def test_required_profit_is_the_larger_of_the_floor_and_the_margin_on_actual_sales():
    assert S.remaining(S.evaluate((), ROOMY, 7), replace(MET, sales=800_000), ROOMY)["profit"] == 20_000


def test_unknown_overhead_never_gives_a_positive_claim():
    out = S.solve([], ROOMY, replace(MET, unknown="overhead is missing"), days=1)
    assert (out["goal"]["reached"], out["feasibility"], out["next"]["owner"]) == (None, "insufficient_evidence", "Finance")


def test_a_limited_search_names_what_it_left_out():
    many = [option(f"c{i}", orders=20 + i, adverse=15) for i in range(4)]
    search = S.solve(many, ROOMY, replace(MET, sales=0), days=1, max_owners=2)["search"]
    assert search == {"compared": 4, "owners": 2, "left_out": ["c1", "c0"], "complete": False}


def test_an_eligible_plan_skips_blocked_changes_and_stays_within_the_open_proposal_limit():
    cuts = [option(f"c{i}", spend=-600, orders=-0.1, adverse=-0.2) for i in range(4)]
    out = S.solve([*cuts, option("big", blocked="over the cap")], ROOMY, replace(MET, sales=0), days=7, eligible_only=True, max_changes=2)
    assert len(out["best"]["changes"]) == 2 and all(c["blocked"] is None for c in out["wanted"]["changes"])


# --- a whole decision from a frozen snapshot -------------------------------------------------------------------------

TODAY = date(2026, 12, 3)


def snapshot(**over):
    """A company at 2,00,000 a day with one strong campaign, every figure entered, and a provider that allows changes."""
    policy = RECORDS.policy.model_dump(mode="json")
    policy["provider"] |= {"write_scope": "any", "max_daily_budget": 100_000}
    row = {"net_sales": 200_000.0, "returns": 20_000.0, "net_cogs": 80_000.0, "ad_spend": 60_000.0, "adjustments": 0.0, "net_profit": 60_000.0, "orders": 100.0, "gross_sales": 220_000.0}
    daily = {(TODAY - timedelta(days=i + 1)).isoformat(): dict(row) for i in range(56)}
    return {
        "as_of": TODAY.isoformat(), "brand_id": 20, "scenario": "G1", "records_version": RECORDS.version, "omitted": [],
        "goal": RECORDS.goals["G1"].model_dump(mode="json"), "policy": policy, "house": {"step_pct": 20, "max_daily_budget": 100_000},
        "known": {"accepted_loss": 100_000.0, "overhead_per_day": 5_000.0, "dispatch_capacity_per_day": 500.0, "meta_monthly_budget": 3_000_000.0, "meta_monthly_profit": 100_000.0},
        "cash": {TODAY.isoformat(): 2_000_000.0, (TODAY + timedelta(days=7)).isoformat(): 2_000_000.0}, "input_ids": [1, 2],
        "daily": {"company": daily, "website": copy.deepcopy(daily), "marketplace": {}}, "levers": {"conversion": 0.015, "order_value": 2_100.0, "realisation": 0.9},
        "account": {"orders": 2_000.0, "net_sales": 4_000_000.0, "spend": 1_680_000.0, "contribution": 2_000_000.0},
        "campaigns": {"c1": {"campaign_id": "c1", "name": "STRONG", "budget": 10_000.0, "findings": ["f1"], "wait": None, "orders": 600.0,
                             "net_sales": 1_200_000.0, "spend": 280_000.0, "contribution": 600_000.0, "units": {"A": 1.0}}},
        "stock": {"A": 5_000.0}, "demand": {"A": 20.0}, **over}


def test_replaying_a_snapshot_gives_the_same_decision_and_a_later_edit_gives_a_new_one():
    first, again = D.decide(snapshot()), D.decide(snapshot())
    assert first == again and first["applied"] is False and first["realised_incremental_profit"] is None
    late = snapshot()
    late["daily"]["company"]["2026-11-20"]["returns"] += 5_000  # a late return
    goal = snapshot()
    goal["goal"]["net_sales"] = 250_000
    assert len({first["plan_id"], D.decide(late)["plan_id"], D.decide(goal)["plan_id"]}) == 3


def test_every_reply_says_what_it_is_about_and_who_acts_next():
    plan = D.decide(snapshot())["any"]["best"]
    assert [r["role"] for r in plan["replies"]] == ["Marketing", "Inventory", "Warehouse", "Finance"]
    for r in plan["replies"]:
        assert r["plan_id"] == plan["id"] and r["evidence"] and r["as_of"] and r["review_on"] == "2026-12-10" and r["reason"] and "next_owner" in r


def test_a_change_the_provider_refuses_is_a_scenario_not_an_eligible_plan():
    snap = snapshot()
    snap["policy"]["provider"]["max_daily_budget"] = 10_500  # a 10 % raise would need 11,000
    plan = D.decide(snap)
    assert plan["any"]["best"]["kind"] == "raise" and "cap" in plan["any"]["best"]["changes"][0]["blocked"]
    assert plan["eligible"]["best"]["changes"] == []
    assert D.decide(snapshot())["eligible"]["best"]["kind"] == "raise"
    snap = snapshot()
    snap["policy"]["provider"]["write_scope"] = "created_only"
    assert D.decide(snap)["eligible"]["best"]["changes"] == []


def test_the_stricter_of_our_step_and_the_providers_applies():
    assert D.decide(snapshot())["any"]["best"]["changes"][0]["spend_per_day"] == 1_000  # 10 %, not our 20 %


def test_a_campaign_inside_the_waiting_period_is_left_out_and_named():
    snap = snapshot()
    snap["campaigns"]["c1"]["wait"] = "edited in the last 72 hours"
    plan = D.decide(snap)
    assert plan["any"]["wanted"]["changes"] == [] and plan["omitted"] == [{"name": "STRONG", "why": "edited in the last 72 hours"}]


def test_missing_figures_never_give_a_positive_claim():
    snap = snapshot(cash={})
    snap["known"] = dict.fromkeys(snap["known"])
    plan = D.decide(snap)
    assert plan["any"]["best"]["kind"] in {"nothing", "reduce"} and plan["any"]["feasibility"] != "feasible"
    assert plan["meta_share"]["verdict"] == "needs_evidence" and len(plan["evidence_quality"]["missing"]) == 6
    assert plan["bridge"]["company_profit"] is None


def test_profit_lines_that_do_not_add_up_block_a_positive_claim():
    snap = snapshot()
    snap["goal"]["net_sales"] = 150_000
    assert D.decide(snap)["any"]["feasibility"] == "feasible"
    for r in snap["daily"]["company"].values():
        r["net_cogs"] += 1_000  # a cost the profit line does not carry
    plan = D.decide(snap)
    assert plan["bridge"]["unexplained"] == -1_000 and plan["any"]["feasibility"] == "insufficient_evidence"


def test_goal_dates_must_be_approved_before_it_can_be_certified():
    view = D.decide(snapshot())
    assert view["goal"]["certified"] is False and len(view["no_change"]["not_approved"]) == 5


@pytest.mark.parametrize("left", [10, 30, 45])
def test_each_return_is_counted_once_between_placed_and_future_orders(left):
    snap = snapshot()
    snap["goal"]["approval"] |= {"start": "2026-11-23", "deadline": (TODAY + timedelta(days=left - 1)).isoformat()}
    view = D.decide(snap)["no_change"]
    assert view["days_left"] == left and view["actual_to_date"] == 10 * 200_000
    assert view["total"] == pytest.approx((10 + left) * 200_000) and view["returns_on_placed_orders"] < 0
    # The pace at the end and the average over the period are separate answers.
    assert view["run_rate"]["target"] == 300_000 and view["average"]["target"] == 300_000 * (10 + left)


# --- it cannot act ---------------------------------------------------------------------------------------------------

def test_the_planner_never_loads_a_write_client():
    code = ("import sys, seleric_swarm.services.planning.run, seleric_swarm.services.planning.meters\n"
            "print([m for m in sys.modules if 'live_monitor.adapters' in m or 'live_monitor.actions' in m or m.endswith('live_monitor.mcp')])")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env={"ADS_ACTIONS_ENABLED": "true", "PATH": ""}, check=True)
    assert done.stdout.strip() == "[]"


async def test_the_reader_refuses_every_tool_that_is_not_a_read(monkeypatch):
    monkeypatch.setenv("ADS_ACTIONS_ENABLED", "true")
    calls = []

    class Recorder:
        async def call_tool(self, name, arguments):
            calls.append(name)
            return {"rows": []}

    reader = records.Reader(Recorder())
    for tool in ("meta_update", "meta_create", "meta_approve", "ads_execute", "metrics_query_and_write"):
        with pytest.raises(PermissionError):
            await reader.call(tool, {})
    assert calls == []
    await reader.call("metrics_query", {})
    assert calls == ["metrics_query"]
