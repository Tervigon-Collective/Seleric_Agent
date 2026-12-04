"""From a frozen snapshot of facts to a plan. Pure: the same snapshot always gives the same plan, so a stored one can be
replayed, and later goal edits or late returns cannot change what was decided.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from typing import Any

from scipy import stats

from seleric_swarm.services.live_monitor.core.stats import gamma_posterior, quantiles
from seleric_swarm.services.planning import a06, solver
from seleric_swarm.services.planning.records import APPROVALS, Goal, Policy

WEEK = 7
ASSUMPTIONS = [
    "Extra orders come from attributed averages, not a controlled test. Campaigns can take orders from each other, so the real gain is unknown.",
    "The bad case assumes every campaign does badly at once.",
    "Returns on recent orders are still arriving, so their contribution may fall.",
]


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:20]


def spare_stock(available: dict[str, float], sold_per_day: dict[str, float], days: int) -> dict[str, float | None]:
    """Units left for extra orders. A SKU that still sells at zero stock is being supplied some other way: not known."""
    return {sku: None if n <= 0 and sold_per_day.get(sku) else max(n - sold_per_day.get(sku, 0) * days, 0) for sku, n in available.items()}


def forecast(daily: dict[str, dict[str, float]], goal: Goal, policy: Policy, as_of: date) -> dict[str, Any]:
    """Where the company lands if nothing changes.

    ``daily``: ISO day -> net sales, returns booked, profit. Until the owner approves dates the period is treated as starting
    today, and the result is provisional. Every return is counted once, on the day it is booked: those due on orders already
    placed are shown apart from those on future orders."""
    end = as_of - timedelta(days=1)
    days = [end - timedelta(days=i) for i in range(policy.forecast_history_days)]
    rows = [daily.get(d.isoformat(), {}) for d in days]
    recent = rows[:policy.economics_days]

    def rate(key: str) -> float:
        return sum(r.get(key, 0.0) for r in recent) / len(recent)

    weeks = [sum(r.get("net_sales", 0.0) for r in rows[i:i + WEEK]) / WEEK for i in range(len(rows) - WEEK + 1)]
    low, _, high = quantiles(weeks) or (None, None, None)
    missing = [a for a in APPROVALS if goal.approval.get(a) is None]
    start, deadline = goal.approval.get("start"), goal.approval.get("deadline")
    if start and deadline:
        start, deadline = date.fromisoformat(str(start)), date.fromisoformat(str(deadline))
        total_days, left = (deadline - start).days + 1, max((deadline - max(as_of, start)).days + 1, 0)
        to_date = sum(r.get("net_sales", 0.0) for d, r in daily.items() if start.isoformat() <= d <= end.isoformat())
    else:
        total_days = left = goal.period_days
        to_date = 0.0
    sales, returns = rate("net_sales"), rate("returns")
    # Returns arrive evenly over the lag, so this share of those booked in the days left belongs to orders already placed.
    share = 1 - left / (2 * policy.return_lag_days) if left <= policy.return_lag_days else policy.return_lag_days / (2 * left)
    outstanding, future = -returns * left * share, (sales + returns) * left - returns * left * (1 - share)
    projected, need = to_date + outstanding + future, goal.net_sales * total_days
    return {
        "provisional": bool(missing), "not_approved": missing, "days_left": left,
        "sales_per_day": {"low": low, "central": sales, "high": high}, "profit_per_day": rate("net_profit"),
        "actual_to_date": to_date, "returns_on_placed_orders": outstanding, "future_orders": future, "total": projected,
        # Two readings of the goal, kept apart: the pace at the end, and the average over the whole period.
        "run_rate": {"target": goal.net_sales, "window_days": goal.final_window_days, "projected": sales, "short": max(goal.net_sales - sales, 0)},
        "average": {"target": need, "projected": projected, "short": max(need - projected, 0),
                    "needed_per_day": (need - to_date) / left if left else None},
    }


def options(campaigns: dict[str, dict[str, Any]], account: dict[str, float], policy: Policy, as_of: date, house: dict[str, float]) -> list[solver.Option]:
    """A raise and a cut for each budget. Small campaigns are pulled towards the account average. The tighter of our own
    limits (``house``) and the provider's applies."""
    if not account["orders"] or not account["spend"]:
        return []
    weight, limit = policy.prior_orders, policy.provider
    base = {k: account[k] / account["orders"] for k in ("contribution", "net_sales")}
    cap, stale = min(limit.max_daily_budget, house["max_daily_budget"]), as_of > limit.verified_on + timedelta(days=limit.valid_days)
    out = []
    for owner, c in campaigns.items():
        if c["wait"]:  # inside the 72-hour wait after a launch or an edit: not a choice at all
            continue
        a, b = gamma_posterior(c["orders"], c["spend"], account["orders"] / account["spend"], weight)
        per_order = {k: (c[k] + base[k] * weight) / (c["orders"] + weight) for k in base}
        for step, pct in (("raise", min(limit.max_raise_pct, house["step_pct"])), ("lower", -house["step_pct"])):
            spend = c["budget"] * pct / 100
            # Bad case: a raise brings few orders; a cut loses many.
            tail = policy.adverse_percentile if spend > 0 else 1 - policy.adverse_percentile
            orders, bad = spend * a / b, spend * float(stats.gamma.ppf(tail, a, scale=1 / b))
            busy = spend * float(stats.gamma.ppf(1 - tail, a, scale=1 / b))  # stock and dispatch must also hold if it works better than expected
            why = ("Seleric may only change campaigns it created" if limit.write_scope == "created_only" else "the provider's limits have not been checked recently" if stale
                   else f"the new budget would be over the {cap:,.0f} a day cap" if spend > 0 and c["budget"] + spend > cap else None)
            units = {s: n * max(orders, busy) for s, n in c["units"].items()} if c["units"] else None
            out.append(solver.Option(
                owner=owner, campaign_id=c["campaign_id"], name=c["name"], step=step, findings=tuple(c["findings"]), spend=spend, orders=orders,
                sales=orders * per_order["net_sales"], profit=orders * per_order["contribution"] - spend,
                adverse=bad * per_order["contribution"] - spend, units=units if spend > 0 else {}, blocked=why, busy_orders=busy))
    return out


def decide(snap: dict[str, Any]) -> dict[str, Any]:
    """``snap``: JSON facts and the versions of every record used (see ``run.collect``)."""
    as_of, goal, policy = date.fromisoformat(snap["as_of"]), Goal.model_validate(snap["goal"]), Policy.model_validate(snap["policy"])
    inputs, account, daily = snap["known"], snap["account"], snap["daily"]
    snapshot_id = digest(snap)
    view = forecast(daily["company"], goal, policy, as_of)
    recent = [daily["company"].get((as_of - timedelta(days=i + 1)).isoformat(), {}) for i in range(policy.economics_days)]
    total = {k: sum(r.get(k, 0.0) for r in recent) for k in ("net_sales", "net_cogs", "ad_spend", "adjustments", "net_profit", "orders")}

    # --- profit after everything, each cost once
    overhead = inputs["overhead_per_day"]
    bridge = {k: v / policy.economics_days for k, v in total.items() if k != "orders"}
    bridge |= {"costs_not_yet_counted": overhead, "company_profit": None if overhead is None else bridge["net_profit"] - overhead,
               "unexplained": round(bridge["net_sales"] - bridge["net_cogs"] - bridge["ad_spend"] + bridge["adjustments"] - bridge["net_profit"], 2)}
    unknown = ("the profit lines do not add up" if abs(bridge["unexplained"]) > 1 else
               "costs not yet counted (overhead, tax) are missing or out of date" if overhead is None else None)
    target = solver.Target(sales=view["run_rate"]["projected"], profit=bridge["net_profit"] - (overhead or 0), sales_goal=goal.net_sales,
                           min_profit=goal.min_profit, min_margin=goal.min_margin, unknown=unknown)

    # --- what every campaign shares
    ceiling, capacity = inputs["meta_monthly_budget"], inputs["dispatch_capacity_per_day"]
    meta_per_day = account["spend"] / policy.economics_days
    limits = solver.Limits(
        cash={(date.fromisoformat(d) - as_of).days: v for d, v in snap["cash"].items() if date.fromisoformat(d) >= as_of},
        cash_floor=goal.min_cash, accepted_loss=inputs["accepted_loss"],
        dispatch=None if capacity is None else max(capacity - total["orders"] / policy.economics_days, 0),
        ad_budget=None if ceiling is None else ceiling / a06.MONTH_DAYS - meta_per_day,
        stock=spare_stock(snap["stock"], snap["demand"], policy.test_days + policy.safety_stock_days))
    opts = options(snap["campaigns"], account, policy, as_of, snap["house"])
    view |= {"margin": total["net_profit"] / total["net_sales"] if total["net_sales"] > 0 else None,
             "min_cash": min(limits.cash.values(), default=None)}
    levers = {k: (snap["levers"].get(k), spec["goal"], spec["owner"]) for k, spec in goal.levers.items()}
    kw: dict[str, Any] = {"levers": levers, "max_owners": policy.max_owners}
    anything = solver.solve(opts, limits, target, policy.test_days, **kw)
    eligible = solver.solve(opts, limits, target, policy.test_days, eligible_only=True, max_changes=policy.max_changes, **kw)

    review = (as_of + timedelta(days=policy.test_days)).isoformat()
    for out in (anything, eligible):
        for plan in (out["best"], out["wanted"], *out["by_kind"].values()):
            if plan:
                _sign(plan, snapshot_id, snap, review)
    missing = sorted(k for k, v in inputs.items() if v is None) + ([] if limits.cash else ["cash_balance"])
    return {
        "plan_id": f"plan_{snapshot_id}", "snapshot_id": snapshot_id, "applied": False, "realised_incremental_profit": None,
        "goal": {"id": snap["scenario"], "records_version": snap["records_version"], **{k: snap["goal"][k] for k in ("label", "net_sales", "min_profit", "min_margin", "min_cash")},
                 "certified": False if view["provisional"] else None},
        "no_change": view, "by_channel": {k: {f: forecast(v, goal, policy, as_of)[f] for f in ("sales_per_day", "profit_per_day", "total")} for k, v in daily.items() if k != "company"}, "bridge": bridge,
        "levers": {k: {"now": v[0], "goal": v[1], "owner": v[2]} for k, v in levers.items()},
        "omitted": snap["omitted"] + [{"name": c["name"], "why": c["wait"]} for c in snap["campaigns"].values() if c["wait"]],
        "verdict": anything["verdict"], "any": anything, "eligible": eligible,
        "meta_share": a06.closure(account, policy.economics_days, ceiling, inputs["meta_monthly_profit"]),
        "evidence_quality": {"level": "scenario", "missing": missing, "why": "extra orders are attributed averages, not measured lift"},
        "applied_by": "A person in Ads Manager: Seleric may only change campaigns it created." if policy.provider.write_scope == "created_only" else "A named approver.",
        "assumptions": ASSUMPTIONS, "data_until": (as_of - timedelta(days=1)).isoformat(), "review_on": review,
    }


def _sign(plan: dict[str, Any], snapshot_id: str, snap: dict[str, Any], review: str) -> None:
    """Each department's reply names the plan it is about, what it rests on, who acts next and when to look again."""
    plan["id"] = "bundle_" + digest([snapshot_id, [(c["owner"], c["spend_per_day"]) for c in plan["changes"]]])
    for r in plan["replies"]:
        r |= {"plan_id": plan["id"], "evidence": snapshot_id, "as_of": snap["as_of"], "review_on": review,
              "next_owner": None if r["reply"] == "approve" else r["role"]}
