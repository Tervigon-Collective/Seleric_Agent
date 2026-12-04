"""An agent's meters: each metric against its goal and against its own history, its composites, and whether it can meet
its share of the company goal. Pure functions; the metric definitions come from ``records``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from math import prod
from typing import Any

from seleric_swarm.services.live_monitor.core.stats import quantiles
from seleric_swarm.services.planning.records import Agent, Metric

Series = dict[date, dict[str, float]]  # day -> {"source.metric": value}
Anchors = dict[str, tuple[float | None, float | None]]  # metric -> (value that scores Good, value that scores Ugly)
BANDS = ((0.2, "Excellent"), (0.4, "Good"), (0.6, "Moderate"), (0.8, "Bad"), (1.0, "Critical"))
MONTH_DAYS = 30
MIN_HISTORY = 14  # comparable periods needed before "normal" means anything
MIN_SAME_WEEKDAY = 6


@dataclass(frozen=True)
class Period:
    name: str  # today | yesterday | last_7d | mtd | last_30d
    end: date
    days: int
    partial: bool = False  # today so far: past days hold the same hours only


@dataclass(frozen=True)
class Entity:
    """One account, campaign, ad set or ad, with its daily figures."""

    level: str
    id: str
    name: str
    series: Series
    extra: dict[str, float | None] = field(default_factory=dict)  # computed metrics for the period (reach, fatigue, ...)


def _band(s: float) -> dict[str, Any]:
    return {"score": round(s, 3), "band": next(name for top, name in BANDS if s <= top)}


def _score(value: float | None, good: float | None, ugly: float | None, better: str | None = None) -> dict[str, Any]:
    """0 (best) to 1 (worst): ``good`` scores 0.4 and ``ugly`` 0.8, on a straight line. With only ``ugly`` known, a value
    past it is at least 0.8 and any other value has no score: half a target never reads as healthy."""
    if value is None or ugly is None or good == ugly:
        return {"score": None, "band": None}
    if good is None:
        past = (value - ugly) * (1 if better == "lower" else -1)
        return _band(min(0.8 + 0.2 * past / abs(ugly or 1), 1.0)) | {"good": None, "ugly": ugly} if past > 0 else {"score": None, "band": None}
    return _band(min(max(0.4 + 0.4 * (value - good) / (ugly - good), 0.0), 1.0)) | {"good": good, "ugly": ugly}


def cpa_anchors(break_even: float | None, target: float | None) -> tuple[float | None, float | None]:
    """Good = the cost per order the target needs, Ugly = break-even. With a permitted loss the target is the limit."""
    if break_even is None or target is None:
        return None, break_even
    return min(break_even, target), max(break_even, target)


def _window(series: Series, m: Metric, end: date, days: int, zero_holes: bool) -> tuple[float | None, str | None]:
    rows = [series.get(end - timedelta(days=i), {}) for i in range(days)]
    used = {name for part in (m.top, m.bottom) for names in part for name in names}
    if not zero_holes and any(name not in r for r in rows for name in used):
        return None, "input_missing"

    def total(part: list[list[str]]) -> float:
        return sum(prod(r.get(name, 0.0) for name in names) for r in rows for names in part)

    bottom = total(m.bottom) if m.bottom else float(days)
    few = "too_few_orders" if m.bottom and bottom < m.min_sample else None
    if not bottom:
        return None, few or "no_data"
    return total(m.top) * m.scale / bottom, few


def meters(agent: Agent, entity: Entity, period: Period, goals: Anchors, *, fresh_to: dict[str, date], stamp: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per metric. ``stamp`` (scenario, versions, evidence) is copied onto each, so a row stands on its own.
    Too little, stale or missing data gives a reason and no score."""
    end, days = period.end, period.days
    zero_holes = entity.level != "account"  # an ad with no row that day simply did not run
    skip = {a + timedelta(days=i) for a, b in agent.exclude for i in range((b - a).days + 1)}
    step = 7 if period.partial else 1  # today so far is compared with the same hours of the same weekday
    need, span = (MIN_SAME_WEEKDAY if period.partial else MIN_HISTORY), min(days, 7)
    spend = sum(entity.series.get(end - timedelta(days=i), {}).get(agent.activity, 0.0) for i in range(days))
    known = any(agent.activity in r for r in entity.series.values())
    out = []
    for mid, m in agent.metrics.items():
        used = {name.split(".")[0] for part in (m.top, m.bottom) for names in part for name in names}
        value: float | None
        reason: str | None
        normal = None
        if m.missing:
            value, reason = None, "input_missing"
        elif m.compute:
            value = entity.extra.get(m.compute)
            reason = None if value is not None else "input_missing"
        elif any(entity.level not in agent.sources[s].levels or (period.partial and not agent.sources[s].hourly) for s in used):
            value, reason = None, "unsupported_scope"
        elif not period.partial and any(fresh_to.get(s, date.min) < end - timedelta(days=m.freshness_days - 1) for s in used):
            value, reason = None, "data_stale"
        else:
            value, reason = _window(entity.series, m, end, days, zero_holes)
            past = []
            for back in range(0, agent.history_days, step):
                last = end - timedelta(days=days + back if not period.partial else back + 7)
                if any(last - timedelta(days=i) in skip for i in range(span)):
                    continue
                v, why = _window(entity.series, m, last, span, zero_holes)
                if v is not None and why is None and last - timedelta(days=span - 1) >= min(entity.series, default=last):
                    past.append(v)
            normal = quantiles(past) if len(past) >= need else None
        if reason is None and known and not spend:
            reason = "no_spend"
        low, mid_, high = normal or (None, None, None)
        worse = {"lower": high, "higher": low}.get(m.better or "")
        shown = None if reason else value
        out.append({
            "id": mid, "label": m.label, "unit": m.unit, "value": value, "reason": reason, "detail": m.missing, "normal": mid_,
            "vs_normal": _score(shown, mid_, worse), "vs_goal": _score(shown, *goals.get(mid, (None, None)), better=m.better),
            "entity": {"level": entity.level, "id": entity.id, "name": entity.name},
            "period": {"name": period.name, "start": end - timedelta(days=days - 1), "end": end, "partial": period.partial},
            "owner": m.owner, "control": m.control, "lever": m.lever, "denominator": m.denominator, "date_basis": m.date_basis,
            "min_sample": m.min_sample, "freshness_days": m.freshness_days, "status": m.status, "version": m.version,
            "matures_on": end + timedelta(days=m.maturity_days) if m.maturity_days else None, **stamp})
    return out


def composites(agent: Agent, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Weighted risk scores. All are proposed: shown, never acted on alone, never read by the planner."""
    by_id, out = {r["id"]: r for r in rows}, []
    for cid, c in agent.composites.items():
        got, missing = [], []
        for i in c.inputs:
            row = by_id.get(i.get("metric", ""))
            score = None
            if row is not None and row["reason"] is None:
                score = {"goal": row["vs_goal"]["score"], "normal": row["vs_normal"]["score"], "value": row["value"],
                         "shortfall": None if row["value"] is None else 1 - row["value"]}[i["from"]]
            if score is None:
                missing.append(row["label"] if row else i["missing"])
            else:
                got.append((min(max(score, 0.0), 1.0), i["weight"]))
        weight = sum(w for _, w in got)
        ok = bool(got) and (not missing or (c.on_missing == "reweight" and weight >= 0.5))  # a minority of inputs never reads as healthy
        score = sum(s * w for s, w in got) / weight if ok else None
        out.append({"id": cid, "label": c.label, "status": "proposed", "partial": bool(missing), "missing": missing,
                    **({"score": None, "band": None} if score is None else _band(score))})
    return out


def coverage(agent: Agent) -> dict[str, Any]:
    """How complete the agent's records are, with the gaps named (requirement 02, section 8, test 9)."""
    gaps = {k: m.missing for k, m in agent.metrics.items() if m.missing}
    return {"objective": bool(agent.objective), "parent": agent.parent_chain, "dependencies": len(agent.dependencies),
            "metrics": len(agent.metrics), "metrics_with_data": len(agent.metrics) - len(gaps), "gaps": gaps,
            "reviewed": agent.reviewer is not None, "later_phases": ["financial impact", "decision rules"]}


def fatigue(rows: list[dict[str, Any]]) -> float | None:
    """0-1 over ads, weighted by spend: how far click rate and orders per rupee fell in the last 3 days. Proposed formula."""
    total = weight = 0.0
    for r in rows:
        falls = [min(max(1 - now / before, 0.0), 1.0) for now, before in
                 ((r["ctr_last_3d"], r["ctr_before"]), (r["orders_per_1k_last_3d"], r["orders_per_1k_before"])) if now is not None and before]
        if falls and r["spend_14d"]:
            total, weight = total + r["spend_14d"] * sum(falls) / len(falls), weight + r["spend_14d"]
    return total / weight if weight else None


def closure(now: dict[str, float], days: int, budget: float | None, target: float | None) -> dict[str, Any]:
    """Whether Meta meets its monthly profit target within its spend ceiling, at the cost and contribution of one cohort.

    ``now``: totals over ``days`` (spend, orders, contribution before ads, net sales). The ceiling is a limit, not a plan:
    planned spend is the current pace, held to the ceiling. This is arithmetic on past orders, not the return on extra spend."""
    missing = [k for k, v in (("meta_monthly_budget", budget), ("meta_monthly_profit", target)) if v is None]
    if not now["orders"] or not now["spend"]:
        missing.append("recent Meta orders and spend")
    out: dict[str, Any] = {"verdict": "needs_evidence", "missing": missing, "orders": now["orders"], "spend": now["spend"],
                           "contribution_before_ads": now["contribution"], "contribution_after_ads": now["contribution"] - now["spend"]}
    if now["orders"]:
        out |= {"cpa": now["spend"] / now["orders"], "break_even_cpa": now["contribution"] / now["orders"]}
    if missing:
        return out
    assert budget is not None and target is not None
    pace = now["spend"] / days * MONTH_DAYS
    spend, per_order = min(pace, budget), out["break_even_cpa"]
    expected = spend * (now["contribution"] / now["spend"] - 1)
    if per_order <= 0:
        ceiling, why = None, "an order contributes nothing before ads, so no cost per order is low enough"
    elif spend + target <= 0:
        ceiling, why = None, "the permitted loss is at least the whole spend, so the target sets no limit on cost per order"
    else:
        ceiling, why = spend * per_order / (spend + target), None
    return out | {
        "verdict": "met" if expected >= target else "short", "planned_spend": round(spend, 2), "over_ceiling": round(max(pace - budget, 0), 2),
        "expected_profit": round(expected, 2), "target_profit": target, "shortfall": round(max(target - expected, 0), 2),
        "cpa_ceiling": ceiling, "cpa_ceiling_reason": why}
