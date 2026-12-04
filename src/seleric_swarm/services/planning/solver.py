"""Which combination of budget changes is worth making, given the cash, stock, dispatch and ad budget every campaign shares.

Pure functions, no I/O. ``None`` always means "not known", and an unknown limit blocks any change that needs it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import product
from typing import Any

KINDS = ("raise", "reduce", "reallocate")


@dataclass(frozen=True)
class Option:
    """One change to one daily budget. ``owner`` is whatever holds that budget (a campaign or an ad set), so two changes to
    it can never be combined. All figures are the expected change per day."""

    owner: str
    campaign_id: str
    name: str
    step: str  # raise | lower
    findings: tuple[str, ...]
    spend: float
    orders: float
    sales: float
    profit: float  # after the ad spend
    adverse: float  # profit in the bad case
    units: dict[str, float] | None = field(default_factory=dict)  # by SKU; None = what it sells is not known
    blocked: str | None = None  # why it cannot be applied today
    busy_orders: float | None = None  # extra orders if it works better than expected: what stock and dispatch must carry


@dataclass(frozen=True)
class Limits:
    cash: dict[int, float]  # day of the test (0 = first) -> expected bank balance before the plan; must reach its last day
    cash_floor: float
    accepted_loss: float | None
    dispatch: float | None  # spare orders a day
    ad_budget: float | None  # spare ad spend a day under the monthly ceiling
    stock: dict[str, float | None]  # spare units by SKU, after normal demand and safety stock


@dataclass(frozen=True)
class Target:
    """The goal per day, and where the company lands if nothing changes."""

    sales: float
    profit: float
    sales_goal: float
    min_profit: float
    min_margin: float
    unknown: str | None = None  # why the profit figure cannot be trusted as final (overhead not entered, ...)


def _reply(role: str, reply: str, reason: str, resources: list[str], short: float | None = None, **extra: Any) -> dict[str, Any]:
    return {"role": role, "reply": reply, "reason": reason, "resources": resources, "short": short, **extra}


def _over(role: str, what: str, need: float, spare: float | None, unit: str, resource: str) -> dict[str, Any]:
    if need <= 0:
        return _reply(role, "approve", "no extra orders to serve", [resource])
    if spare is None:
        return _reply(role, "needs_evidence", f"{what} is missing or out of date", [resource])
    if need > spare:
        return _reply(role, "veto", f"{need - spare:,.0f} {unit} short", [resource], round(need - spare, 2))
    return _reply(role, "approve", f"enough {unit}", [resource])


def _marketing(chosen: tuple[Option, ...], per_day: float, profit: float, adverse: float, limits: Limits) -> dict[str, Any]:
    owners = [o.owner for o in chosen]
    if per_day > 0 and limits.ad_budget is None:
        return _reply("Marketing", "needs_evidence", "the monthly ad budget ceiling is missing or out of date", owners)
    if limits.ad_budget is not None and per_day > max(limits.ad_budget, 0):
        short = per_day - max(limits.ad_budget, 0)
        return _reply("Marketing", "veto", f"{short:,.0f} a day over the ad budget ceiling", owners, round(short, 2))
    return _reply("Marketing", "approve", f"expected profit {profit:,.0f}, bad case {adverse:,.0f}", owners)


def _inventory(chosen: tuple[Option, ...], limits: Limits, days: int) -> dict[str, Any]:
    units: dict[str, float] = {}
    for o in chosen:
        if o.units is None and o.spend > 0:
            return _reply("Inventory", "needs_evidence", f"which products {o.name} sells is not known", [o.owner])
        for sku, n in (o.units or {}).items():
            units[sku] = units.get(sku, 0.0) + n * days
    worst = ("veto", "needs_evidence", "approve")
    replies = [_over("Inventory", f"stock of {sku}", n, limits.stock.get(sku), f"units of {sku}", sku) for sku, n in units.items()]
    return min(replies, key=lambda r: (worst.index(r["reply"]), -(r["short"] or 0)), default=_reply("Inventory", "approve", "no extra stock needed", []))


def _finance(per_day: float, adverse: float, limits: Limits, days: int) -> dict[str, Any]:
    """Ads are paid before any receipts they bring, so each dated balance loses everything spent up to that day."""
    res, spend = ["bank balance"], round(per_day * days, 2)
    after = min((b - per_day * min(d + 1, days) for d, b in limits.cash.items()), default=None)
    after = None if after is None else round(after, 2)
    if spend > 0:
        if after is None or max(limits.cash) < days - 1:
            return _reply("Finance", "needs_evidence", "the expected bank balance is missing for part of the test", res)
        if after < limits.cash_floor:
            short = round(limits.cash_floor - after, 2)
            return _reply("Finance", "veto", f"cash would fall to {after:,.0f}, {short:,.0f} under the floor", res, short, cash_after=after)
        if adverse < 0 and limits.accepted_loss is None:
            return _reply("Finance", "needs_evidence", "no accepted loss is set", res, cash_after=after)
    if adverse < 0 and limits.accepted_loss is not None and -adverse > limits.accepted_loss:
        short = round(-adverse - limits.accepted_loss, 2)
        return _reply("Finance", "veto", f"the bad case loses {-adverse:,.0f}, {short:,.0f} more than accepted", res, short, cash_after=after)
    return _reply("Finance", "approve", "cash and loss limits hold" if spend > 0 else "needs no extra cash", res, cash_after=after)


def evaluate(chosen: tuple[Option, ...], limits: Limits, days: int) -> dict[str, Any]:
    """The plan's totals over ``days`` and each department's reply to it. A reply is an analysis, not permission to act."""
    per_day = sum(o.spend for o in chosen)
    spend, profit, adverse = (round(sum(getattr(o, f) for o in chosen) * days, 2) for f in ("spend", "profit", "adverse"))
    steps = {o.step for o in chosen}
    return {
        "kind": "nothing" if not steps else "reallocate" if len(steps) == 2 else "raise" if "raise" in steps else "reduce",
        "changes": [{"owner": o.owner, "campaign_id": o.campaign_id, "name": o.name, "step": o.step, "findings": list(o.findings),
                     "spend_per_day": round(o.spend, 2), "blocked": o.blocked} for o in chosen],
        "spend": spend, "profit": profit, "adverse": adverse,
        "sales_per_day": round(sum(o.sales for o in chosen), 2), "profit_per_day": round(sum(o.profit for o in chosen), 2),
        "replies": [_marketing(chosen, round(per_day, 2), profit, adverse, limits), _inventory(chosen, limits, days),
                    _over("Warehouse", "dispatch capacity", sum(max(o.orders, o.busy_orders or 0) for o in chosen), limits.dispatch, "dispatch slots a day", "dispatch"),
                    _finance(per_day, adverse, limits, days)],
    }


def _approved(plan: dict[str, Any]) -> bool:
    return all(r["reply"] == "approve" for r in plan["replies"])


def remaining(plan: dict[str, Any], target: Target, limits: Limits) -> dict[str, float | None]:
    """What the plan leaves short per day. Required profit is the larger of the floor and the margin on actual sales."""
    sales, profit = target.sales + plan["sales_per_day"], target.profit + plan["profit_per_day"]
    cash = plan["replies"][-1].get("cash_after")
    return {"sales": round(max(target.sales_goal - sales, 0), 2),
            "profit": round(max(max(target.min_profit, target.min_margin * sales) - profit, 0), 2),
            "cash": None if cash is None else round(max(limits.cash_floor - cash, 0), 2)}


def _reached(left: dict[str, float | None], target: Target) -> bool | None:
    if any(left.values()):
        return False
    return None if target.unknown or None in left.values() else True


def solve(options: list[Option], limits: Limits, target: Target, days: int, *, levers: dict[str, tuple[float | None, float, str]] | None = None,
          max_owners: int = 10, eligible_only: bool = False, max_changes: int | None = None) -> dict[str, Any]:
    """Compare every combination, "change nothing" included. ``best`` passes every limit; ``wanted`` is the most
    profitable one before limits, so its replies say what stands in the way."""
    by_owner: dict[str, list[Option]] = {}
    for o in options:
        # Never a change expected to lose money, nor a cut that only pays if the campaign is as bad as it looks.
        if o.profit > 0 and (o.spend > 0 or o.adverse > 0) and not (eligible_only and o.blocked):
            by_owner.setdefault(o.owner, []).append(o)
    ranked = sorted(by_owner.values(), key=lambda opts: max(o.profit for o in opts), reverse=True)
    searched, rest = ranked[:max_owners], ranked[max_owners:]
    combos = (tuple(o for o in combo if o) for combo in product(*([None, *opts] for opts in searched)))
    plans = [evaluate(c, limits, days) for c in combos if max_changes is None or len(c) <= max_changes]

    def rank(p: dict[str, Any]) -> tuple[bool, float, float]:
        left = remaining(p, target, limits)
        return not (left["sales"] or left["profit"]), p["profit"], -p["spend"]

    allowed = [p for p in plans if not p["changes"] or _approved(p)]
    best, wanted = max(allowed, key=rank), max(plans, key=rank)
    # A plan that would meet the sales and profit goals and is held up only by missing facts: not proof that none exists.
    open_question = any(not (g["sales"] or g["profit"]) and not any(r["reply"] == "veto" for r in p["replies"])
                        for p in plans for g in [remaining(p, target, limits)])
    left = remaining(best, target, limits)
    reached, wanted_reaches = _reached(left, target), _reached(remaining(wanted, target, limits), target)
    if best["changes"]:
        verdict = "act"
    elif not wanted["changes"]:
        verdict = "nothing_to_decide"
    else:
        verdict = "reject" if any(r["reply"] == "veto" for r in wanted["replies"]) else "needs_evidence"
    return {"verdict": verdict, "best": best, "wanted": wanted,
            "by_kind": {k: max((p for p in allowed if p["kind"] == k), key=rank, default=None) for k in KINDS},
            "search": {"compared": len(plans), "owners": len(searched), "left_out": [opts[0].name for opts in rest], "complete": not rest},
            "feasibility": "feasible" if reached else "insufficient_evidence" if reached is None or open_question else "none_among_compared",
            "goal": {"reached": reached, "remaining": left}, "next": _next_owner(wanted, reached, wanted_reaches, target, levers or {})}


def _next_owner(wanted: dict[str, Any], reached: bool | None, wanted_reaches: bool | None, target: Target,
                levers: dict[str, tuple[float | None, float, str]]) -> dict[str, str] | None:
    """Who investigates next: the department whose limit stands between the plan and the goal, else the owner of the
    sales lever furthest below its goal value."""
    stops = [r for r in wanted["replies"] if r["reply"] != "approve"]
    if stops and (reached is not False or wanted_reaches is not False):
        stop = min(stops, key=lambda r: r["reply"] != "veto")
        return {"owner": stop["role"], "why": stop["reason"]}
    if reached:
        return None
    if reached is None:
        return {"owner": "Finance", "why": target.unknown or "the goal cannot be confirmed until the expected bank balance is entered"}
    short = {name: 1 - now / goal for name, (now, goal, _) in levers.items() if now is not None and now < goal}
    if short:
        name = max(short, key=lambda n: short[n])
        now, goal, owner = levers[name]
        shown = [f"{v:.1%}" if goal <= 1 else f"{v:,.0f}" for v in (now, goal)]
        return {"owner": owner, "why": f"{name.replace('_', ' ')} is {shown[0]} against {shown[1]} needed, the sales lever furthest below its goal value"}
    return {"owner": "Marketing", "why": "no compared budget change closes the gap and every sales lever is at its goal value or unmeasured"}
