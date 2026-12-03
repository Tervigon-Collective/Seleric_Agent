"""Which combination of budget changes is worth making, given the cash, stock and dispatch every campaign shares.

Pure functions, no I/O. ``None`` always means "not known", and an unknown limit blocks any change that needs it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import product
from typing import Any

ALTERNATIVES = 3


@dataclass(frozen=True)
class Option:
    """One change to one campaign's daily budget. All figures are the expected change per day."""

    campaign_id: str
    name: str
    step: str  # raise | lower
    findings: tuple[str, ...]
    spend: float
    orders: float
    sales: float
    profit: float  # after the ad spend
    adverse: float  # profit in the bad case
    units: dict[str, float] = field(default_factory=dict)  # by SKU
    blocked: str | None = None  # why it cannot be applied today


@dataclass(frozen=True)
class Limits:
    cash: float | None  # lowest expected bank balance before the plan
    cash_floor: float
    accepted_loss: float | None
    dispatch: float | None  # spare orders a day
    stock: dict[str, float | None]  # spare units by SKU, after normal demand


@dataclass(frozen=True)
class Gap:
    """What is still missing per day to reach the goal."""

    sales: float
    profit: float
    profit_is_minimum: bool = False  # overhead is not known, so the real gap is larger


def _reply(role: str, reply: str, reason: str, short: float | None = None, **extra: Any) -> dict[str, Any]:
    return {"role": role, "reply": reply, "reason": reason, "short": short, **extra}


def _over(role: str, what: str, need: float, spare: float | None, unit: str) -> dict[str, Any]:
    if need <= 0:
        return _reply(role, "approve", "no extra orders to serve")
    if spare is None:
        return _reply(role, "needs_evidence", f"{what} is missing or out of date")
    if need > spare:
        return _reply(role, "veto", f"{need - spare:,.0f} {unit} short", round(need - spare, 2))
    return _reply(role, "approve", f"enough {unit}")


def evaluate(chosen: tuple[Option, ...], limits: Limits, days: int) -> dict[str, Any]:
    """The plan's totals over ``days`` and each department's reply to it."""
    spend, profit, adverse = (round(sum(getattr(o, f) for o in chosen) * days, 2) for f in ("spend", "profit", "adverse"))
    units: dict[str, float] = {}
    for o in chosen:
        for sku, n in o.units.items():
            units[sku] = units.get(sku, 0.0) + n * days
    stock = [_over("Inventory", f"stock of {sku}", n, limits.stock.get(sku), f"units of {sku}") for sku, n in units.items()]
    severity = ("veto", "needs_evidence", "approve")
    replies = [
        _reply("Marketing", "approve", f"expected profit {profit:,.0f}, bad case {adverse:,.0f}"),
        min(stock, key=lambda r: (severity.index(r["reply"]), -(r["short"] or 0)), default=_reply("Inventory", "approve", "no extra stock needed")),
        _over("Warehouse", "dispatch capacity", sum(o.orders for o in chosen), limits.dispatch, "dispatch slots a day"),
        _finance(spend, adverse, limits),
    ]
    return {
        "changes": [{"campaign_id": o.campaign_id, "name": o.name, "step": o.step, "findings": list(o.findings),
                     "spend_per_day": round(o.spend, 2), "blocked": o.blocked} for o in chosen],
        "spend": spend, "profit": profit, "adverse": adverse,
        "sales_per_day": round(sum(o.sales for o in chosen), 2), "profit_per_day": round(sum(o.profit for o in chosen), 2),
        "replies": replies,
    }


def _finance(spend: float, adverse: float, limits: Limits) -> dict[str, Any]:
    after = None if limits.cash is None else round(limits.cash - spend, 2)
    if spend > 0:
        if after is None:
            return _reply("Finance", "needs_evidence", "lowest bank balance is missing or out of date")
        if after < limits.cash_floor:
            short = round(limits.cash_floor - after, 2)
            return _reply("Finance", "veto", f"cash would fall to {after:,.0f}, {short:,.0f} under the floor", short, cash_after=after)
        if adverse < 0 and limits.accepted_loss is None:
            return _reply("Finance", "needs_evidence", "no accepted loss is set", cash_after=after)
    if adverse < 0 and limits.accepted_loss is not None and -adverse > limits.accepted_loss:
        short = round(-adverse - limits.accepted_loss, 2)
        return _reply("Finance", "veto", f"the bad case loses {-adverse:,.0f}, {short:,.0f} more than accepted", short, cash_after=after)
    return _reply("Finance", "approve", "cash and loss limits hold", cash_after=after)


def _approved(plan: dict[str, Any]) -> bool:
    return all(r["reply"] == "approve" for r in plan["replies"])


def _remaining(plan: dict[str, Any], gap: Gap, limits: Limits) -> dict[str, float | None]:
    return {"sales": round(max(gap.sales - plan["sales_per_day"], 0), 2),
            "profit": round(max(gap.profit - plan["profit_per_day"], 0), 2),
            "cash": None if limits.cash is None else round(max(limits.cash_floor - limits.cash + plan["spend"], 0), 2)}


def _reached(plan: dict[str, Any], gap: Gap, limits: Limits) -> bool | None:
    remaining = _remaining(plan, gap, limits)
    if any(remaining.values()):
        return False
    return None if gap.profit_is_minimum or None in remaining.values() else True


def solve(options: list[Option], limits: Limits, gap: Gap, days: int, *, levers: dict[str, tuple[float | None, float, str]] | None = None,
          max_campaigns: int = 12, eligible_only: bool = False, max_changes: int | None = None) -> dict[str, Any]:
    """Compare every combination, "change nothing" included. ``best`` passes every limit; ``wanted`` is the most
    profitable one before limits, so its replies say what stands in the way."""
    by_campaign: dict[str, list[Option]] = {}
    for o in options:
        # Never a change expected to lose money, nor a cut that only pays if the campaign is as bad as it looks.
        if o.profit > 0 and (o.spend > 0 or o.adverse > 0) and not (eligible_only and o.blocked):
            by_campaign.setdefault(o.campaign_id, []).append(o)
    ranked = sorted(by_campaign.values(), key=lambda opts: max(o.profit for o in opts), reverse=True)
    searched, rest = ranked[:max_campaigns], ranked[max_campaigns:]
    combos = (tuple(o for o in combo if o) for combo in product(*([None, *opts] for opts in searched)))
    plans = [evaluate(c, limits, days) for c in combos if max_changes is None or len(c) <= max_changes]

    def rank(p: dict[str, Any]) -> tuple[bool, float, float]:
        left = _remaining(p, gap, limits)
        return not (left["sales"] or left["profit"]), p["profit"], -p["spend"]

    best = max((p for p in plans if not p["changes"] or _approved(p)), key=rank)
    wanted = max(plans, key=rank)
    remaining, reached = _remaining(best, gap, limits), _reached(best, gap, limits)
    if reached is False and rest:
        # Not searched: even taking the best of each with no limits, could they close what is left?
        extra = {f: sum(max(0.0, *(getattr(o, f) for o in opts)) for opts in rest) for f in ("sales", "profit")}
        if all(extra[k] >= (remaining[k] or 0) for k in extra):
            reached = None
    if best["changes"]:
        verdict = "act"
    elif not wanted["changes"]:
        verdict = "nothing_to_decide"
    else:
        verdict = "reject" if any(r["reply"] == "veto" for r in wanted["replies"]) else "needs_evidence"
    others = sorted((p for p in plans if p not in (best, wanted) and p["changes"]), key=rank, reverse=True)[:ALTERNATIVES]
    return {"verdict": verdict, "best": best, "wanted": wanted, "alternatives": others, "compared": len(plans), "left_out": len(rest),
            "goal": {"reached": reached, "remaining": remaining}, "next": _next_owner(wanted, reached, _reached(wanted, gap, limits), levers or {})}


def _next_owner(wanted: dict[str, Any], reached: bool | None, wanted_reaches: bool | None, levers: dict[str, tuple[float | None, float, str]]) -> dict[str, str] | None:
    """Who investigates next: the department whose limit stands between the plan and the goal, else the owner of the
    sales lever furthest below its goal value."""
    stops = [r for r in wanted["replies"] if r["reply"] != "approve"]
    if stops and (reached is not False or wanted_reaches is not False):
        stop = min(stops, key=lambda r: r["reply"] != "veto")
        return {"owner": stop["role"], "why": stop["reason"]}
    if reached:
        return None
    if reached is None:
        return {"owner": "Finance", "why": "the goal cannot be confirmed until cash and overhead are entered and every campaign is compared"}
    short = {name: 1 - now / goal for name, (now, goal, _) in levers.items() if now is not None and now < goal}
    if short:
        name = max(short, key=lambda n: short[n])
        now, goal, owner = levers[name]
        shown = [f"{v:.1%}" if goal <= 1 else f"{v:,.0f}" for v in (now, goal)]
        return {"owner": owner, "why": f"{name.replace('_', ' ')} is {shown[0]} against {shown[1]} needed, the sales lever furthest below its goal value"}
    return {"owner": "Marketing", "why": "no budget change closes the gap and every sales lever is at its goal value or unmeasured"}
