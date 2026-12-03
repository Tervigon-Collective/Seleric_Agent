"""A06 Meta Ads: its metrics against their own history and the assigned goal, and whether Meta can meet its share.

Pure functions over daily catalogue values. Metric definitions live in ``config/planning.yaml``.
"""

from __future__ import annotations

from datetime import date, timedelta
from math import prod
from typing import Any

from seleric_swarm.services.live_monitor.core.stats import quantiles

Series = dict[date, dict[str, float]]
MONTH_DAYS = 30
MIN_HISTORY = 14  # comparable windows needed before "normal" means anything
BANDS = ((0.2, "Excellent"), (0.4, "Good"), (0.6, "Moderate"), (0.8, "Bad"), (1.0, "Critical"))


def _score(value: float | None, good: float | None, ugly: float | None) -> dict[str, Any]:
    """0 (best) to 1 (worst): ``good`` scores 0.4 and ``ugly`` 0.8, on a straight line."""
    if value is None or good is None or ugly is None or good == ugly:
        return {"score": None, "band": None}
    s = min(max(0.4 + 0.4 * (value - good) / (ugly - good), 0.0), 1.0)
    return {"score": round(s, 3), "band": next(name for top, name in BANDS if s <= top), "good": good, "ugly": ugly}


def _window(series: Series, m: dict[str, Any], end: date, days: int) -> tuple[float | None, str | None]:
    rows = [series.get(end - timedelta(days=i), {}) for i in range(days)]
    used = {name for part in ("top", "bottom") for names in m.get(part) or [] for name in names}

    def total(part: str) -> float:
        return sum(prod(r[name] for name in names) for r in rows for names in m[part])

    if any(name not in r for r in rows for name in used):
        return None, "incomplete"
    bottom = total("bottom") if m.get("bottom") else float(days)
    few = "too_few_orders" if bottom < m.get("min_bottom", 0) else None
    if not bottom:
        return None, few if few and total("top") else "no_spend"
    return total("top") * m.get("scale", 1) / bottom, few


def meters(series: Series, end: date, cfg: dict[str, Any], goals: dict[str, tuple[float | None, float | None]]) -> list[dict[str, Any]]:
    """``goals``: metric id -> (value that scores Good, value that scores Ugly). Too little data never scores."""
    days = int(cfg["window_days"])
    skip = {date.fromisoformat(str(a)) + timedelta(days=i) for a, b in cfg["exclude"]
            for i in range((date.fromisoformat(str(b)) - date.fromisoformat(str(a))).days + 1)}
    out = []
    for mid, m in cfg["metrics"].items():
        value, reason = _window(series, m, end, days)
        past = []
        for back in range(days, int(cfg["history_days"]) + 1 - days):
            last = end - timedelta(days=back)
            if any(last - timedelta(days=i) in skip for i in range(days)):
                continue
            v, why = _window(series, m, last, days)
            if v is not None and why is None:
                past.append(v)
        normal = quantiles(past) if len(past) >= MIN_HISTORY else None
        low, mid_, high = normal or (None, None, None)
        worse = {"lower": high, "higher": low}.get(m.get("better"))
        shown = None if reason else value
        out.append({"id": mid, "label": m["label"], "unit": m["unit"], "value": value, "reason": reason, "normal": mid_,
                    "vs_normal": _score(shown, mid_, worse), "vs_goal": _score(shown, *goals.get(mid, (None, None)))})
    return out


def closure(now: dict[str, float], budget: float | None, target: float | None) -> dict[str, Any]:
    """Whether Meta, at today's cost and contribution per order, meets its monthly budget and profit target.

    ``now``: totals of the economics window (spend, orders, contribution before ads, net sales)."""
    missing = [k for k, v in (("meta_monthly_budget", budget), ("meta_monthly_profit", target)) if v is None]
    if not now["orders"] or not now["spend"]:
        missing.append("recent Meta orders and spend")
    out: dict[str, Any] = {"missing": missing, "meets_share": None}
    if now["orders"]:
        out |= {"cpa": now["spend"] / now["orders"], "break_even_cpa": now["contribution"] / now["orders"]}
    if missing:
        return out
    assert budget is not None and target is not None
    expected = budget * now["contribution"] / now["spend"] - budget
    per_order = now["contribution"] / now["orders"]
    # A target loss as large as the budget would need no orders at all, so no CPA can be set from it.
    cpa_needed = budget * per_order / (target + budget) if target + budget > 0 and per_order > 0 else None
    orders = budget / cpa_needed if cpa_needed else None
    return out | {
        "expected_profit": round(expected, 2), "target_profit": target, "shortfall": round(max(target - expected, 0), 2),
        "meets_share": expected >= target, "cpa_needed": cpa_needed,
        "sales_per_day_if_met": orders * now["net_sales"] / now["orders"] / MONTH_DAYS if orders else None,
        "profit_per_day_if_met": target / MONTH_DAYS,
    }
