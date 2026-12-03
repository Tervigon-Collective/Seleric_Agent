"""The shadow planner: one plan against shared cash, stock and dispatch, and an honest answer when no plan reaches the goal."""

from dataclasses import replace

import pytest

from seleric_swarm.services.planning import solver as S

GOAL = S.Gap(sales=0, profit=0)
ROOMY = S.Limits(cash=5_000_000, cash_floor=500_000, accepted_loss=100_000, dispatch=1_000, stock={"A": 1_000})


def option(cid="c1", spend=10_000.0, orders=20.0, adverse=8.0, per_order=954.0, sales=2_000.0, eligible=True, units=None):
    """``orders`` / ``adverse``: extra orders expected, and in the bad case."""
    return S.Option(campaign_id=cid, name=cid, step="raise" if spend > 0 else "lower", findings=(f"f-{cid}",), spend=spend,
                    orders=orders, sales=orders * sales, profit=orders * per_order - spend, adverse=adverse * per_order - spend,
                    units=units if units is not None else {"A": max(orders, 0)}, blocked=None if eligible else "over the budget cap")


def reply(plan, role):
    return next(r for r in plan["replies"] if r["role"] == role)


def test_the_reviews_ten_thousand_rupees_is_vetoed_by_cash():
    out = S.solve([option()], replace(ROOMY, cash=506_000), GOAL, days=1)
    assert (out["wanted"]["profit"], out["wanted"]["adverse"]) == (9_080, -2_368)
    finance = reply(out["wanted"], "Finance")
    assert (finance["reply"], finance["short"], finance["cash_after"]) == ("veto", 4_000, 496_000)
    assert out["verdict"] == "reject" and out["best"]["changes"] == []
    assert out["next"]["owner"] == "Finance"


def test_a_plan_that_closes_every_goal_is_chosen():
    out = S.solve([option(orders=50, adverse=40)], ROOMY, S.Gap(sales=90_000, profit=30_000), days=7)
    assert out["verdict"] == "act" and out["goal"]["reached"] is True
    assert out["goal"]["remaining"] == {"sales": 0, "profit": 0, "cash": 0}


def test_shared_stock_counts_every_campaign_that_sells_it():
    two = [option("c1", orders=20, adverse=15), option("c2", orders=20, adverse=15)]
    out = S.solve(two, replace(ROOMY, stock={"A": 30}), GOAL, days=1)
    assert len(out["best"]["changes"]) == 1
    assert (reply(out["wanted"], "Inventory")["reply"], reply(out["wanted"], "Inventory")["short"]) == ("veto", 10)


def test_campaigns_competing_for_the_same_cash_cannot_both_have_it():
    two = [option("c1", orders=40, adverse=30), option("c2", orders=30, adverse=25)]
    out = S.solve(two, replace(ROOMY, cash=512_000), GOAL, days=1)
    assert [c["campaign_id"] for c in out["best"]["changes"]] == ["c1"]


@pytest.mark.parametrize(("field", "role"), [("cash", "Finance"), ("accepted_loss", "Finance"), ("dispatch", "Warehouse"), ("stock", "Inventory")])
def test_an_unknown_limit_blocks_a_raise_and_still_shows_the_gap(field, role):
    limits = replace(ROOMY, **{field: {} if field == "stock" else None})
    out = S.solve([option()], limits, S.Gap(sales=200_000, profit=30_000), days=1)
    assert out["verdict"] == "needs_evidence" and out["best"]["changes"] == []
    assert reply(out["wanted"], role)["reply"] == "needs_evidence"
    assert out["goal"]["remaining"] == {"sales": 200_000, "profit": 30_000, "cash": None if field == "cash" else 0}


def test_cutting_a_losing_campaign_needs_no_cash_or_stock_figures():
    cut = option(spend=-600, orders=-0.1, adverse=-0.2)
    out = S.solve([cut], S.Limits(None, 500_000, None, None, {}), S.Gap(sales=200_000, profit=30_000), days=7)
    assert out["verdict"] == "act" and out["best"]["spend"] == -4_200


def test_the_same_budget_can_move_from_a_losing_to_a_winning_campaign():
    move = [option("winner", spend=600, orders=2, adverse=1), option("loser", spend=-600, orders=-0.2, adverse=-0.4, units={})]
    out = S.solve(move, replace(ROOMY, cash=500_000), GOAL, days=7)  # no cash to spare
    assert {c["campaign_id"] for c in out["best"]["changes"]} == {"winner", "loser"} and out["best"]["spend"] == 0


def test_profitable_campaigns_that_cannot_reach_the_goal_are_reported_with_the_shortfall_and_next_owner():
    """Acceptance test: "When every shortlisted campaign looks profitable but none of the combinations can meet G1, Seleric
    must say so, quantify the shortfall and assign the next investigation to the right department."""
    good = [option(c, spend=300, orders=1, adverse=0.5) for c in "abc"]
    levers = {"conversion": (0.0148, 0.025, "Website"), "order_value": (2061, 2000, "Merchandising"), "realisation": (0.86, 0.9, "Logistics")}
    out = S.solve(good, ROOMY, S.Gap(sales=200_000, profit=30_000), days=7, levers=levers)
    assert len(out["best"]["changes"]) == 3 and out["best"]["profit"] > 0
    assert out["goal"]["reached"] is False
    assert out["goal"]["remaining"] == {"sales": 194_000, "profit": 30_000 - 3 * 654, "cash": 0}
    assert out["next"]["owner"] == "Website" and "conversion" in out["next"]["why"]


def test_the_limit_that_stands_between_the_plan_and_the_goal_names_the_next_owner():
    levers = {"conversion": (0.01, 0.025, "Website")}
    out = S.solve([option(orders=50, adverse=40)], replace(ROOMY, dispatch=10), S.Gap(sales=90_000, profit=30_000), days=1, levers=levers)
    assert out["goal"]["reached"] is False and out["next"]["owner"] == "Warehouse"


def test_unknown_overhead_keeps_the_goal_unknown():
    out = S.solve([option(orders=200, adverse=150)], ROOMY, S.Gap(sales=100, profit=100, profit_is_minimum=True), days=1)
    assert out["goal"]["reached"] is None and out["next"]["owner"] == "Finance"
    out = S.solve([], ROOMY, S.Gap(sales=0, profit=100, profit_is_minimum=True), days=1)
    assert out["goal"]["reached"] is False  # overhead can only widen the gap


def test_changes_over_the_cap_are_not_offered_as_eligible():
    out = S.solve([option(eligible=False)], ROOMY, GOAL, days=1, eligible_only=True)
    assert out["verdict"] == "nothing_to_decide" and out["wanted"]["changes"] == []


def test_campaigns_left_out_of_the_search_still_count_towards_what_is_possible():
    many = [option(f"c{i}", orders=20 + i, adverse=15) for i in range(4)]
    out = S.solve(many, ROOMY, S.Gap(sales=150_000, profit=0), days=1, max_campaigns=2)
    assert out["left_out"] == 2 and out["goal"]["reached"] is None  # the two left out could close it


def test_a_cut_must_pay_even_if_the_campaign_does_better_than_it_looks():
    thin = option(spend=-600, orders=-0.5, adverse=-0.8)  # profit 123, bad case -163
    assert S.solve([thin], ROOMY, S.Gap(sales=1, profit=1), days=7)["verdict"] == "nothing_to_decide"


def test_an_eligible_plan_stays_within_the_number_of_open_proposals():
    cuts = [option(f"c{i}", spend=-600, orders=-0.1, adverse=-0.2) for i in range(4)]
    out = S.solve(cuts, ROOMY, S.Gap(sales=200_000, profit=30_000), days=7, eligible_only=True, max_changes=2)
    assert len(out["best"]["changes"]) == 2
