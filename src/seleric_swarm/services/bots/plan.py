"""D-276 / tool-backed forecast: the Campaign Execution day plan — every figure from tools, not the LLM.

The model used to fetch and add up these figures itself. On 2026-12-07 it summed sales over product-split rows
(₹67,796 / 23 orders for ₹44,036 / 17) and left most cells "No data". Here the data layer is read via the same
tools the agent uses (``metrics_query`` / ``build_dataset_query``, and ``forecast_metrics`` for today's sales
forecast); each page's tables are built as PDF-ready markdown; the model only writes the analysis and decisions.

Basis (owner, 2026-12-07 + 2026-12-10): marketing paces on forecasted gross (sales before returns); Campaign
Execution uses net = forecasted gross − forecasted returns. Chronos still trains on ``net_sales``; gross and
returns are implied at the settled order-date return rate. Cap = cap_pct × that net, opening = opening_share ×
cap; margin drives modelled campaign profit. Booking-date return postings are a separate risk line. Placement
sales incl. GST pace the day by hour; campaigns are ranked by profit per rupee. Cap, cushion and windows come
from the trigger's ``plan`` config, not from here.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any

from seleric_swarm.services.bots.tracking import IST, _rs, _squash

DEFAULTS: dict[str, Any] = {
    "cap_pct": 0.40, "opening_share": 0.80, "cushion": 5000, "bulk_multiple": 3.0, "campaign_days": 10, "sku_count": 3,
    "settled_days": [31, 60], "weights": {"same_weekday_4": 0.5, "same_weekday_8": 0.25, "last_7": 0.25},
    "checkpoints": [11, 14, 17, 20], "release_hour": 17,
    "sales_platform": "shopify",  # Amazon is out of scope by default (owner 2026-12-07)
    # D-279: the action each campaign row gets, by its signal (the reference brief's wording); a trigger may override
    "actions": {
        "first": "First priority. {orders}.",
        "fund": "Maintain. {orders}.",
        "watch": "New: small test. {orders}.",
        "control_slip": "Control budget. Recheck at {recheck}.",
        "control_recover": "Hold steady pending repeat profitable orders.",
        "reduce": "Reduce first; keep outside the priority budget.",
        "pause": "Pause: budget set but no active ad.",
    },
}
# Back-compat alias: callers that still import SCOPE get the default platform.
SCOPE = DEFAULTS["sales_platform"]
MARKERS = ("[[PLAN_EXECUTION]]", "[[PLAN_DEMAND]]", "[[PLAN_CAMPAIGNS]]", "[[PLAN_FORECAST]]")


def hour_windows(checkpoints: list[int] | None = None) -> tuple[tuple[int, int], ...]:
    """IST hour bands from checkpoints (0→first, …, last→24). Default matches DEFAULTS checkpoints."""
    cps = sorted(int(h) for h in (checkpoints if checkpoints is not None else DEFAULTS["checkpoints"]))
    edges = [0, *cps, 24]
    return tuple((edges[i], edges[i + 1]) for i in range(len(edges) - 1) if edges[i] < edges[i + 1])


# Module default for tests / callers that do not pass checkpoints.
WINDOWS = hour_windows()


def check_config(cfg: Any) -> dict[str, Any]:
    """A trigger's ``plan`` config: known keys only, numbers where numbers belong. Raises ValueError."""
    if not isinstance(cfg, dict):
        raise ValueError("plan must be a mapping")
    unknown = set(cfg) - set(DEFAULTS) - {"mode"}
    if unknown:
        raise ValueError(f"plan: unknown keys {sorted(unknown)}")
    if cfg.get("mode", "plan") not in ("plan", "track"):
        raise ValueError("plan.mode must be plan or track")
    out = dict(cfg)
    try:
        for k in ("cap_pct", "opening_share", "cushion", "bulk_multiple", "campaign_days", "sku_count", "release_hour"):
            if k in out:
                out[k] = float(out[k]) if k in ("cap_pct", "opening_share", "cushion", "bulk_multiple") else int(out[k])
        if "weights" in out:
            out["weights"] = {str(k): float(v) for k, v in dict(out["weights"]).items()}
        if "actions" in out:
            out["actions"] = {**DEFAULTS["actions"], **{str(k): str(v) for k, v in dict(out["actions"]).items()}}
            if set(out["actions"]) - set(DEFAULTS["actions"]):
                raise ValueError(f"actions are {sorted(DEFAULTS['actions'])}")
        for k in ("checkpoints", "settled_days"):
            if k in out:
                out[k] = [int(x) for x in out[k]]
        if "sales_platform" in out:
            out["sales_platform"] = str(out["sales_platform"]).strip().casefold()
            if not out["sales_platform"]:
                raise ValueError("sales_platform must be non-empty")
    except (TypeError, ValueError) as exc:
        raise ValueError(f"plan: {exc}") from exc
    if not 0 < out.get("cap_pct", 0.4) <= 1 or not 0 < out.get("opening_share", 0.8) <= 1:
        raise ValueError("plan: cap_pct and opening_share must be in (0, 1]")
    weights = out.get("weights", DEFAULTS["weights"])
    if set(weights) - {"same_weekday_4", "same_weekday_8", "last_7", "last_3", "last_10"}:
        raise ValueError("plan.weights: windows are same_weekday_4, same_weekday_8, last_7, last_3, last_10")
    if any(v < 0 for v in weights.values()) or not sum(weights.values()) > 0:
        raise ValueError("plan.weights: no negative weight, and at least one above zero")
    sd = out.get("settled_days", DEFAULTS["settled_days"])
    if len(sd) != 2 or not 0 < sd[0] < sd[1]:
        raise ValueError("plan.settled_days: [youngest, oldest] order age in days, e.g. [31, 60]")
    cps = out.get("checkpoints", DEFAULTS["checkpoints"])
    if not cps or any(h < 0 or h > 24 for h in cps) or cps != sorted(set(cps)) or len(cps) != len(set(cps)):
        raise ValueError("plan.checkpoints: unique ascending hours in 0..24")
    return out


# ---------- small helpers ----------

def _f(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _pct(v: float | None, digits: int = 1) -> str:
    return "—" if v is None else f"{v * 100:.{digits}f}%"


def _div(a: float, b: float) -> float | None:
    return a / b if b else None


def _mean(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def _stamp(row: dict[str, Any]) -> str:
    """The row's time bucket ('2026-12-06T05:00:00.000'), whatever the view calls its time dimension."""
    stamp = next((str(v) for k, v in row.items() if k.endswith((".day", ".hour", ".month"))), None)
    if stamp is None:
        raise ValueError(f"row without a time column: {sorted(row)}")
    return stamp


def _hhmm(h: int) -> str:
    return f"{h % 24:02d}:00"


def _ampm(h: int) -> str:
    return "noon" if h == 12 else f"{h % 12 or 12} {'a.m.' if h < 12 else 'p.m.'}"


def _cell(v: Any) -> str:
    return str(v).replace("|", "/")  # campaign and product names carry '|', which would split a table cell


def _table(head: list[str], rows: list[list[Any]]) -> str:
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
                     + ["| " + " | ".join(_cell(c) for c in r) + " |" for r in rows])


def _wd(day: date) -> str:
    return day.strftime("%A")


def title_date(day: str, cut: int | None = None) -> str:
    """'Monday 7 December 2026' (', to 12:00 IST' on an hourly run): built here, not by the model."""
    d = date.fromisoformat(day)
    return f"{_wd(d)} {d.day} {d:%B %Y}" + (f", to {_hhmm(cut)} IST" if cut is not None else "")


# ---------- data ----------

async def _query(mcp: Any, brand: str, measures: list[str], start: date, end: date, gran: str = "day",
                 dims: list[str] | None = None, **extra: Any) -> list[dict[str, Any]]:
    from seleric_swarm.agent.mcp_toolset import _execute

    args: dict[str, Any] = {"brand_id": brand, "measures": measures, "granularity": gran, "limit": 50000,
                            "time_range": {"start": start.isoformat(), "end": end.isoformat()}, **extra}
    if dims:
        args["dimensions"] = dims
    payload, err = await _execute(mcp, "metrics_query", args)
    if err or not isinstance(payload, dict) or not isinstance(payload.get("rows"), list):
        raise RuntimeError(f"metrics_query {measures}: " + str(payload.get("error") if isinstance(payload, dict) else payload)[:200])
    return payload["rows"]


def coverage_args(brand: str, day: date) -> dict[str, Any]:
    """The per-source coverage probe (D-271): one hourly measure from each source the plan and auto-apply rely on."""
    return {"brand_id": brand, "name": "plan_coverage", "grain": "hour", "measures": ["total_sales", "ad_spend", "sessions"],
            "time_range": {"start": day.isoformat(), "end": day.isoformat()}}


def stale_sources(sources: list[dict[str, Any]], now: datetime, max_age_min: dict[str, int]) -> list[str]:
    """Why the hourly data is too old to act on without a person; empty when every configured source is fresh.
    A configured source missing from the probe counts as stale (fail closed)."""
    out = []
    for view, limit in max_age_min.items():
        reach = next((str((s.get("coverage") or {}).get("data_reaches") or "") for s in sources if s.get("view") == view), "")
        try:
            age = (now - datetime.strptime(reach[:16], "%Y-%m-%d %H:%M").replace(tzinfo=IST)).total_seconds() / 60
        except ValueError:
            out.append(f"{view}: no coverage reading")
            continue
        if age > limit:
            out.append(f"{view}: data reaches {reach[:16]} IST, {age:.0f} min old (limit {limit} min)")
    return out


async def _complete_hour(mcp: Any, brand: str, day: date) -> int | None:
    """The last hour of *day* every hourly source has fully delivered (D-271 coverage); None before the first.

    The returned value is the bucket hour (e.g. 16 = the 16:00–17:00 / 4–5 p.m. hour is complete). ``compute`` turns
    that into a report cut of bucket+1 (e.g. 17 → "to 17:00 IST"), which is what the 5 p.m. decision needs.
    """
    from seleric_swarm.agent.mcp_toolset import _execute

    payload, err = await _execute(mcp, "build_dataset_query", coverage_args(brand, day))
    if err or not isinstance(payload, dict):
        raise RuntimeError("coverage: " + str(payload)[:200])
    marks = [s.get("latest_complete_bucket") for s in payload.get("sources") or []]
    if not marks or any(not m for m in marks):
        return None
    last = min(str(m) for m in marks)
    return int(last[11:13]) if last[:10] == day.isoformat() else None


def pending_checkpoint(cut_label: int | None, *, now_hour: int, checkpoints: list[int]) -> int | None:
    """The decision hour the clock has reached whose settled data is not in yet, else None.

    A decision at hour H needs the settled (H−1)–H window → report cut (through H:00) ≥ H. Applies to every
    configured checkpoint (11 / 14 / 17 / 20…), not only the reserve-release hour. Before the first checkpoint,
    any complete cut is fine.
    """
    due = [int(h) for h in checkpoints if now_hour >= int(h)]
    if not due:
        return None
    need = max(due)
    if cut_label is not None and int(cut_label) >= need:
        return None
    return need


# Back-compat alias (D-287 named the 17:00 case only; use pending_checkpoint).
def five_pm_cut_ready(cut_label: int | None, *, now_hour: int, release_hour: int = 17) -> bool:
    return pending_checkpoint(cut_label, now_hour=now_hour, checkpoints=[release_hour]) is None


def _sum_rows(rows: list[dict[str, Any]], keys: list[str]) -> dict[str, float]:
    return {k: sum(_f(r.get(k)) for r in rows) for k in keys}


async def fetch(mcp: Any, brand: str, day: date, cfg: dict[str, Any], *,
                prefer_sqlite: bool = True) -> dict[str, Any]:
    """Every series the plan needs, keyed by IST date (and hour). *day* is the plan day; history ends the day before.

    Working bots (Campaign Execution) prefer the per-brand SQLite bot pack when fresh.
    The main agent never calls this — it keeps using metrics_query directly.
    """
    if prefer_sqlite:
        try:
            from seleric_swarm.services.bots import hot_store

            cached = hot_store.load_bot_pack(brand, day)
            if cached is not None:
                return cached
        except Exception:
            pass  # fall through to MCP
    return await fetch_mcp(mcp, brand, day, cfg)


async def fetch_mcp(mcp: Any, brand: str, day: date, cfg: dict[str, Any]) -> dict[str, Any]:
    """MCP/Cube path used to fill SQLite and as fallback when the bot pack is missing/stale."""
    start = day - timedelta(days=90)  # 8 same weekdays before each of the 4 back-tested weekdays, plus 28 days
    camp_start = day - timedelta(days=int(cfg["campaign_days"]) + 1)
    s_lo, s_hi = (day - timedelta(days=int(n)) for n in reversed(cfg["settled_days"]))  # oldest first
    sku_days = sorted({day - timedelta(days=i) for i in range(1, 11)} | {day - timedelta(days=7 * i) for i in range(2, 9)})
    (pnl, spend, web, atc, plat, hourly, sess_h, camps, settled_pnl, settled_ret, spend_h, *sku) = await asyncio.gather(
        _query(mcp, brand, ["net_sales", "contribution_before_ads", "net_profit", "returns_closed", "orders"], start, day,
               dims=["sales_platform"]),
        _query(mcp, brand, ["ad_spend"], start, day),
        _query(mcp, brand, ["sessions", "add_to_cart_rate", "checkout_rate", "conversion_rate"], start, day),
        _query(mcp, brand, ["add_to_cart_events"], start, day),
        _query(mcp, brand, ["clicks", "impressions", "ad_spend"], start, day, dims=["ad_platform"]),
        _query(mcp, brand, ["total_sales", "payment_orders"], start, day, "hour"),
        _query(mcp, brand, ["sessions"], day - timedelta(days=60), day, "hour"),
        _query(mcp, brand, ["campaign_net_profit", "campaign_ad_spend", "campaign_orders", "campaign_net_sales",
                            "campaign_returns_closed"], camp_start, day - timedelta(days=1),
               dims=["campaign_name", "channel"]),
        _query(mcp, brand, ["gross_sales", "discounts", "cancels", "net_sales", "contribution_before_ads"], s_lo, s_hi, "month",
               dims=["sales_platform"]),
        _query(mcp, brand, ["return_revenue", "rto_revenue"], s_lo, s_hi, "month", date_axis="order_date"),
        _query(mcp, brand, ["ad_spend"], day, day, "hour"),
        *(_query(mcp, brand, ["payment_orders"], d, d, "hour", dims=["basket_product_title"]) for d in sku_days),
    )
    scope = str(cfg.get("sales_platform") or SCOPE)
    data: dict[str, Any] = {"daily": {}, "hourly": {}, "sessions_h": {}, "campaigns": [], "sku": [], "spend_h": {},
                            "settled": {"from": s_lo.isoformat(), "to": s_hi.isoformat()}, "sales_platform": scope}
    daily = data["daily"]
    pnl = [r for r in pnl if r.get("sales_platform") == scope]
    for rows in (pnl, spend, web, atc):
        for r in rows:
            d = daily.setdefault(_stamp(r)[:10], {})
            for k, v in r.items():
                if not k.startswith(("report_date", "session_date", "event_date", "sales_platform")):
                    d[k] = _f(v)
    for d in daily.values():  # sales before returns = what net sales would be with no return booked that day
        if "net_sales" in d:
            d["sales_br"] = d["net_sales"] + d.get("returns_closed", 0.0)
    for r in plat:
        d = daily.setdefault(_stamp(r)[:10], {})
        p = str(r.get("ad_platform") or "other")
        for k in ("clicks", "impressions", "ad_spend"):
            d[f"{p}_{k}"] = d.get(f"{p}_{k}", 0.0) + _f(r.get(k))
    for r in hourly:
        s = _stamp(r)
        data["hourly"][(s[:10], int(s[11:13]))] = (_f(r.get("total_sales")), _f(r.get("payment_orders")))
    for r in sess_h:
        s = _stamp(r)
        data["sessions_h"][(s[:10], int(s[11:13]))] = _f(r.get("sessions"))
    for r in spend_h:
        data["spend_h"][int(_stamp(r)[11:13])] = _f(r.get("ad_spend"))
    data["campaigns"] = [{"day": _stamp(r)[:10], "name": str(r.get("campaign_name") or "Unattributed"),
                          "channel": str(r.get("finance_channel") or r.get("channel") or ""),
                          "profit": _f(r.get("campaign_net_profit")), "spend": _f(r.get("campaign_ad_spend")),
                          "orders": _f(r.get("campaign_orders")),
                          "sales_br": _f(r.get("campaign_net_sales")) + _f(r.get("campaign_returns_closed"))} for r in camps
                         if str(r.get("finance_channel") or r.get("channel") or "").casefold() != "amazon"]
    for rows in sku:
        for r in rows:
            s = _stamp(r)
            data["sku"].append((s[:10], int(s[11:13]), str(r.get("basket_product_title") or ""), _f(r.get("payment_orders"))))
    for (d, _h), (sales, orders) in data["hourly"].items():  # placement per day = sum of its hours (order date)
        row = daily.setdefault(d, {})
        row["placement"] = row.get("placement", 0.0) + sales
        row["placement_orders"] = row.get("placement_orders", 0.0) + orders
    keys = ["gross_sales", "discounts", "cancels", "net_sales", "contribution_before_ads"]
    data["settled"] |= {scope: _sum_rows([r for r in settled_pnl if r.get("sales_platform") == scope], keys),
                        **_sum_rows(settled_ret, ["return_revenue", "rto_revenue"])}
    return data


# ---------- math (pure; tested) ----------

def windows(day: date) -> dict[str, list[str]]:
    """Comparison windows for plan day *day*, all completed days before it."""
    def iso(n: int) -> str:
        return (day - timedelta(days=n)).isoformat()
    return {"last_3": [iso(i) for i in range(1, 4)], "last_7": [iso(i) for i in range(1, 8)],
            "last_10": [iso(i) for i in range(1, 11)], "last_28": [iso(i) for i in range(1, 29)],
            "same_weekday_4": [iso(7 * i) for i in range(1, 5)], "same_weekday_8": [iso(7 * i) for i in range(1, 9)],
            "same_weekday_12": [iso(7 * i) for i in range(1, 13)]}


def avg(daily: dict[str, dict[str, float]], days: list[str], key: str) -> float | None:
    return _mean([daily[d][key] for d in days if d in daily and key in daily[d]])


def forecast(daily: dict[str, dict[str, float]], day: date, cfg: dict[str, Any]) -> dict[str, Any]:
    """Weighted forecast of sales before returns for *day*, from data before it."""
    w = windows(day)
    parts = {k: avg(daily, w[k], "sales_br") for k in cfg["weights"]}
    used = {k: v for k, v in parts.items() if v is not None}
    total_w = sum(float(cfg["weights"][k]) for k in used)
    value = sum(float(cfg["weights"][k]) * v for k, v in used.items()) / total_w if total_w else None
    return {"value": value, "parts": parts}


def backtest(daily: dict[str, dict[str, float]], day: date, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """The same rule replayed for each of the last 4 same weekdays, using only data before each."""
    out = []
    for i in range(1, 5):
        d = day - timedelta(days=7 * i)
        actual = daily.get(d.isoformat(), {}).get("sales_br")
        f = forecast(daily, d, cfg)["value"]
        if actual is not None and f is not None:
            out.append({"day": d.isoformat(), "forecast": f, "actual": actual, "error": f - actual})
    return out


def settled_rates(settled: dict[str, Any]) -> tuple[float | None, float | None]:
    """(return rate, contribution margin) of settled orders on the plan's sales platform.

    Return rate = returns + RTO of orders placed in the window (order date) ÷ their sales before returns
    (gross − discounts − cancels). Margin = contribution before ads ÷ net sales over the same days."""
    skip = {"from", "to", "return_revenue", "rto_revenue"}
    shop = next((v for k, v in settled.items() if k not in skip and isinstance(v, dict) and "gross_sales" in v), {})
    base = shop.get("gross_sales", 0.0) - shop.get("discounts", 0.0) - shop.get("cancels", 0.0)
    rate = _div(settled.get("return_revenue", 0.0) + settled.get("rto_revenue", 0.0), base)
    return rate, _div(shop.get("contribution_before_ads", 0.0), shop.get("net_sales", 0.0))


def bulk_postings(daily: dict[str, dict[str, float]], day: date, multiple: float) -> dict[str, float]:
    """Days of the last 28 whose closed returns exceed multiple x the 28-day mean: backlog closures, not demand."""
    days = windows(day)["last_28"]
    mean = avg(daily, days, "returns_closed") or 0.0
    return {d: daily[d]["returns_closed"] for d in days if d in daily and daily[d].get("returns_closed", 0.0) > multiple * mean > 0}


def ratio_sum(daily: dict[str, dict[str, float]], days: list[str], num: str, den: str) -> float | None:
    keep = [daily[d] for d in days if d in daily]
    return _div(sum(r.get(num, 0.0) for r in keep), sum(r.get(den, 0.0) for r in keep))


def weighted_rate(daily: dict[str, dict[str, float]], days: list[str], rate: str) -> float | None:
    keep = [daily[d] for d in days if d in daily]
    return _div(sum(r.get(rate, 0.0) * r.get("sessions", 0.0) for r in keep), sum(r.get("sessions", 0.0) for r in keep))


def hour_share(series: dict[tuple[str, int], float], days: list[str], by_hour: int) -> float | None:
    """Average share of a day's total booked before *by_hour* (IST), over *days* with any activity."""
    shares = []
    for d in days:
        vals = {h: v for (dd, h), v in series.items() if dd == d}
        total = sum(vals.values())
        if total > 0:
            shares.append(sum(v for h, v in vals.items() if h < by_hour) / total)
    return _mean(shares)


def campaign_rows(rows: list[dict[str, Any]], day: date, days: int, margin: float, rate: float) -> list[dict[str, Any]]:
    """Campaigns that spent yesterday (plus Unattributed): yesterday vs the prior *days* ending the day before
    yesterday, ranked by prior profit per rupee within each signal.

    Modelled profit = margin x sales before returns x (1 − return rate) − spend: the brand model per campaign, so a
    bulk return posting on one day does not swing a campaign. Dashboard profit (returns on booking date) is shown too."""
    y = (day - timedelta(days=1)).isoformat()
    prior = {(day - timedelta(days=i)).isoformat() for i in range(2, days + 2)}
    agg: dict[str, dict[str, Any]] = {}
    for r in rows:
        a = agg.setdefault(r["name"], {"name": r["name"], "channel": r["channel"], "y_profit": 0.0, "y_spend": 0.0,
                                       "y_orders": 0.0, "p_profit": 0.0, "p_spend": 0.0, "p_dash": 0.0, "p_days": set()})
        model = margin * r.get("sales_br", 0.0) * (1.0 - rate) - r["spend"]
        if r["day"] == y:
            a["y_profit"] += model
            a["y_spend"] += r["spend"]
            a["y_orders"] += r["orders"]
        elif r["day"] in prior:
            a["p_profit"] += model
            a["p_dash"] += r["profit"]
            a["p_spend"] += r["spend"]
            if r["spend"] > 0:
                a["p_days"].add(r["day"])
    out = []
    for a in agg.values():
        unattributed = a["name"] == "Unattributed"
        if not (a["y_spend"] > 0 or unattributed):
            continue
        days_live = len(a["p_days"]) + 1
        if unattributed:
            signal, a["channel"] = "—", "—"
        elif days_live < 3:
            signal = "Watch (new)"
        elif a["p_profit"] > 0 and a["y_profit"] >= 0:
            signal = "Fund first"
        elif a["p_profit"] < 0 and a["y_profit"] < 0:
            signal = "Reduce"
        else:
            signal = "Control"
        a["per_rupee"] = _div(a["p_profit"], a["p_spend"])
        a["days_live"], a["signal"] = days_live, signal
        out.append(a)
    order = {"Fund first": 0, "Control": 1, "Watch (new)": 2, "Reduce": 3, "—": 4}
    return sorted(out, key=lambda a: (order[a["signal"]], -(a["per_rupee"] if a["per_rupee"] is not None else -9e9)))


def sku_windows(sku: list[tuple[str, int, str, float]], recent: list[str], weekdays: list[str], top: int,
                bands: tuple[tuple[int, int], ...] | None = None) -> list[dict[str, Any]]:
    """Orders containing each product by IST window, for the *top* products by orders over *recent* days."""
    bands = bands or WINDOWS
    totals: dict[str, float] = {}
    for d, _h, p, n in sku:
        if d in recent and p:
            totals[p] = totals.get(p, 0.0) + n
    out = []
    for p in sorted(totals, key=lambda k: -totals[k])[:top]:
        row: dict[str, Any] = {"product": p}
        for label, days in (("recent", recent), ("weekdays", weekdays)):
            row[label] = [sum(n for d, h, pp, n in sku if pp == p and d in days and lo <= h < hi) for lo, hi in bands]
        out.append(row)
    return out


def live_budgets(camps: list[dict[str, Any]], live: dict[str, Any] | None) -> None:
    """Each Meta campaign row gets its live daily budget from the run's snapshot (``budget``), so a decision can say
    "₹current → ₹proposed" and the next brief can track it (2026-12-07: every decision came back without budgets).
    Exact names only (letters and digits): a wrong budget is worse than none."""
    snap = (live or {}).get("meta_campaigns_list") or {}
    rows, names = snap.get("rows"), snap.get("names") or {}
    by_name = {_squash(n): k for k, n in names.items() if n}
    for a in camps:
        if a["name"] == "Unattributed" or "meta" not in str(a["channel"]).casefold():
            a["budget"] = "—"
            continue
        if rows is None:
            a["budget"] = "not read"
            continue
        r = rows.get(by_name.get(_squash(a["name"]), ""))
        if r is None:  # the snapshot lists ACTIVE campaigns only — absent means paused/removed, so no ad can serve
            a["budget"] = "not active"
            a["no_ad"] = True
            continue
        b, lb = _f(r.get("daily_budget")), _f(r.get("lifetime_budget"))
        a["budget"] = _rs(b) if b else f"{_rs(lb)} lifetime" if lb else "—"
        a["no_ad"] = r.get("delivering") is False  # listed under the table, so each row stays one line (D-279)


def release_allowance(cap: float, spent: float, closing_profit: float, cushion: float) -> float:
    """Reserve rule: the smaller of the cap left and the modelled closing profit at current spend less the cushion,
    never below zero."""
    return max(0.0, min(cap - spent, closing_profit - cushion))


# ---------- forecast_metrics (same tool the chat agent calls) ----------

async def deps_for_forecast(runtime: Any, brand_id: str, *, mission_id: str = "bot-plan") -> Any:
    """Minimal SelericDeps so plan.build can call the same forecast pipeline as ``forecast_metrics``."""
    from datetime import UTC

    from seleric_swarm.agent.dependencies import ExecutionLimits, SelericDeps
    from seleric_swarm.conversations.contracts import ContextBundle, Principal
    from seleric_swarm.services.catalogue_bootstrap import CatalogueSnapshot
    from seleric_swarm.state.artifacts import InMemoryArtifactStore

    catalogue = CatalogueSnapshot()
    bootstrap = getattr(runtime, "bootstrap", None)
    if bootstrap is not None:
        try:
            await bootstrap.refresh_if_stale()
            catalogue = bootstrap.snapshot()
        except Exception:
            pass
    return SelericDeps(
        mission_id=mission_id,
        as_of=datetime.now(UTC),
        principal=Principal(
            principal_id=f"bot-plan:{brand_id}",
            workspace_id=f"brand:{brand_id}",
            user_id=f"bot-plan:{brand_id}",
        ),
        thread_id=mission_id,
        run_id=mission_id,
        trace_id=mission_id,
        context=ContextBundle(workspace_config={"brand_id": str(brand_id)}),
        mcp_client=runtime.mcp,
        artifact_store=InMemoryArtifactStore(),
        limits=ExecutionLimits(max_runtime_seconds=180.0),
        catalogue=catalogue,
        brand_id=str(brand_id),
    )


async def tool_forecast_net_sales(
    deps: Any, day: date, *, chronos_url: str | None = None,
) -> dict[str, Any]:
    """Today's Shopify net-sales forecast via ``forecast_metrics`` / Chronos (horizon = 1 day from *day*)."""
    from seleric_swarm.agent.forecast_plan import compile_forecast_plan
    from seleric_swarm.forecasting.pipeline import run_forecast

    fplan = await compile_forecast_plan(
        ["net_sales"],
        catalogue=deps.catalogue,
        as_of=day,
        horizon_days=1,
        timezone="Asia/Kolkata",
        canonical=getattr(deps, "canonical_metric_id", None),
    )
    outcome = await run_forecast(deps, fplan, chronos_url=chronos_url or None)
    if outcome.refused or outcome.artifact is None:
        raise ValueError(f"forecast_metrics refused: {(outcome.skeleton or 'no artifact')[:240]}")
    day_s = day.isoformat()
    for target in outcome.artifact.targets:
        mid = str(target.get("metric_id") or "")
        if mid.removeprefix("metric.") != "net_sales":
            continue
        points = list(target.get("days") or [])
        point = next((d for d in points if str(d.get("date") or "")[:10] == day_s), None) or (points[0] if points else None)
        if point is None or point.get("p50") is None:
            continue
        # Central figure is always Chronos P50 for the day (not mean / total_mean).
        p50, p10, p90 = float(point["p50"]), float(point["p10"]), float(point["p90"])
        return {
            "net": p50,  # = p50
            "p50": p50,
            "p10": p10,
            "p90": p90,
            "downside": max(0.0, p10),
            "strong": max(p50, p90),
            "mae": abs(p50 - p10),
            "engine": outcome.artifact.engine,
            "model_id": outcome.artifact.model_id,
            "status": outcome.artifact.status,
            "source": "forecast_metrics",
            "skeleton": outcome.skeleton or "",
        }
    raise ValueError("forecast_metrics returned no net_sales day P50")


# ---------- the plan ----------

def compute(data: dict[str, Any], day: date, cfg: dict[str, Any], cut_hour: int | None = None,
            now_hour: int | None = None, tool_fc: dict[str, Any] | None = None) -> dict[str, Any]:
    """The plan for *day*. ``cut_hour`` = last complete data hour (hourly runs); ``now_hour`` = the run's IST clock
    hour, which gates the reserve release (the data lags the clock by about two hours).

    Production briefs pass ``tool_fc`` from the shared day forecast (gross + returns → net). Without it, the older
    Sunday weighted blend is used (unit tests only).
    """
    daily, w = data["daily"], windows(day)
    rate, margin = settled_rates(data["settled"])
    if rate is None or margin is None:
        raise ValueError("missing history: settled return rate or margin")
    if margin <= 0:
        raise ValueError(f"settled contribution margin is {margin:.1%}: no spend cap can be profitable")
    keep = 1.0 - rate
    if tool_fc:
        # Prefer gross − returns → net (marketing on gross; CE spend on net). Fall back to Chronos net P50.
        if tool_fc.get("sales_before_returns") is not None:
            S = float(tool_fc["sales_before_returns"])
            returns = float(tool_fc["estimated_returns"]) if tool_fc.get("estimated_returns") is not None else S * rate
            net = S - returns
        else:
            net = float(tool_fc.get("p50", tool_fc["net"]))
            S = net / keep if keep > 0 else net
        down = float(tool_fc.get("p10", tool_fc["downside"]))
        strong = float(tool_fc.get("p90", tool_fc["strong"]))
        mae = float(tool_fc.get("mae") or abs(net - down))
        bt: list[dict[str, Any]] = []
        parts: dict[str, Any] = {"forecast_metrics_p50": net, "gross": S, "expected_returns": S - net}
        source = "forecast_metrics"
        engine = tool_fc.get("engine") or tool_fc.get("model_id") or "forecast_metrics"
    else:
        fc = forecast(daily, day, cfg)
        if fc["value"] is None:
            raise ValueError("missing history: sales forecast, settled return rate or margin")
        bt = backtest(daily, day, cfg)
        mae = _mean([abs(b["error"]) for b in bt]) or 0.0
        S = fc["value"]
        net, down, strong = S * keep, max(0.0, S - mae) * keep, (S + mae) * keep  # net = gross − returns
        parts = fc["parts"]
        source = "sunday_weights"
        engine = "sunday_weights"
    cap_pct, cushion = float(cfg["cap_pct"]), float(cfg["cushion"])
    cap = cap_pct * net  # spend ceiling on forecasted net (= gross − returns)
    opening = float(cfg["opening_share"]) * cap
    k = ratio_sum(daily, w["same_weekday_4"], "sales_br", "placement")  # sales before returns per rupee of placement
    implied_placement = S / k if k else None
    hourly_sales = {key: v[0] for key, v in data["hourly"].items()}
    checkpoints = []
    for h in cfg["checkpoints"]:
        share = hour_share(hourly_sales, w["same_weekday_4"], h)
        checkpoints.append({"hour": h, "share": share, "session_share": hour_share(data["sessions_h"], w["same_weekday_4"], h),
                            "target": implied_placement * share if implied_placement and share else None})
    sessions_plan = avg(daily, w["same_weekday_4"], "sessions")
    plan: dict[str, Any] = {
        "day": day.isoformat(), "weekday": _wd(day), "sales_forecast": S, "parts": parts, "return_rate": rate,
        "margin": margin, "forecast": net, "backtest": bt, "mae": mae, "downside": down, "strong": strong,
        "cap": cap, "opening": opening, "reserve": cap - opening, "cap_pct": cap_pct, "cushion": cushion, "k": k,
        "implied_placement": implied_placement, "checkpoints": checkpoints, "sessions_plan": sessions_plan,
        "rates": {r: weighted_rate(daily, w["same_weekday_4"], r) for r in ("add_to_cart_rate", "checkout_rate", "conversion_rate")},
        "avg12": avg(daily, w["same_weekday_12"], "sales_br"), "bulk": bulk_postings(daily, day, float(cfg["bulk_multiple"])),
        "campaigns": campaign_rows(data["campaigns"], day, int(cfg["campaign_days"]), margin, rate),
        "sku": sku_windows(data["sku"], w["last_10"], w["same_weekday_8"], int(cfg["sku_count"]),
                           bands=hour_windows(list(cfg["checkpoints"]))),
        "settled": data["settled"],
        "forecast_source": source, "forecast_engine": engine,
    }
    if cut_hour is not None:  # hourly run: today so far, cut at the end of the last complete hour
        end, today_s = cut_hour + 1, day.isoformat()
        so_far = sum(v for (d, h), v in hourly_sales.items() if d == today_s and h < end)
        spent = sum(v for h, v in data["spend_h"].items() if h < end)
        share = hour_share(hourly_sales, w["same_weekday_4"], end)
        sess_share = hour_share(data["sessions_h"], w["same_weekday_4"], end)
        re_net = so_far / share * k * keep if share and k else None
        closing_profit = margin * re_net - cap if re_net is not None else None  # if the whole cap is spent
        posted = daily.get(today_s, {})
        plan["today"] = {
            "cut": end, "placement": so_far, "spend": spent, "share": share,
            "orders": sum(v[1] for (d, h), v in data["hourly"].items() if d == today_s and h < end),
            "sessions": sum(v for (d, h), v in data["sessions_h"].items() if d == today_s and h < end),
            "pace_target": implied_placement * share if implied_placement and share else None,
            "session_target": sessions_plan * sess_share if sessions_plan and sess_share else None,
            "reforecast": re_net, "net_posted": posted.get("net_sales"), "profit_posted": posted.get("net_profit"),
            "returns_posted": posted.get("returns_closed"),
            "release_ok": re_net is not None and re_net >= net and closing_profit is not None and closing_profit >= cushion,
            "allowance": release_allowance(cap, spent, margin * re_net - spent, cushion) if re_net is not None else 0.0,
        }
        t = plan["today"]  # before the release hour, or with the rule unmet, only the opening ceiling is open
        # Reserve opens only when the clock AND the settled cut have both reached release_hour (same H rule as
        # pending_checkpoint: decision at H needs cut through H:00). Clock alone used to mark released while cut lagged.
        need = int(cfg["release_hour"])
        clock_ok = True if now_hour is None else now_hour >= need
        t["released"] = clock_ok and end >= need and t["release_ok"]
        t["allowed_now"] = t["allowance"] if t["released"] else max(0.0, opening - spent)
    return plan


# ---------- markdown blocks ----------

def _execution(p: dict[str, Any], day: date) -> str:
    """Page 1, as the D-279 reference brief: three tiles; hourly runs add today so far. Pace references and the rules
    behind the tiles are on page 4 (the model quotes them in its release table)."""
    lines = [_table(["Expected net sales today", f"Ad spend limit until {_ampm(p['release_hour'])}",
                     "Maximum ad spend today"],
                    [[_rs(p["forecast"]), _rs(p["opening"]), _rs(p["cap"])]])]
    if p.get("no_cut"):
        lines += ["", "Today so far: no full hour of today's orders, ad spend and website visits has come in yet (the "
                      "data runs about two hours behind the clock). The plan stands until it does."]
    if need := p.get("settled_pending"):
        reached = _hhmm(p["today"]["cut"]) if p.get("today") and p["today"].get("cut") is not None else "no full hour"
        lines += ["", f"The {_ampm(need)} check is on the last complete hour: data to {reached}. The hour before "
                      f"{_hhmm(need)} settles about 75 minutes after it ends; the first update with data to {_hhmm(need)} "
                      f"confirms the {_ampm(need)} check."]
    if "today" in p:
        t = p["today"]
        gap = (lambda a, b: _rs(a - b) if b else "—")  # noqa: E731
        lines += ["", f"### {_wd(day)} so far, to {_hhmm(t['cut'])}", _table(
            ["Measure", "So far", "Where we should be", "Ahead / behind"],
            [["Value of orders placed (incl. GST)", _rs(t["placement"]),
              _rs(t["pace_target"]) if t["pace_target"] else "—", gap(t["placement"], t["pace_target"])],
             ["Orders placed", f"{t['orders']:.0f}", "—", "—"],
             ["Website visits", f"{t['sessions']:,.0f}", f"{t['session_target']:,.0f}" if t["session_target"] else "—",
              f"{t['sessions'] - t['session_target']:+,.0f}" if t["session_target"] else "—"],
             ["Ad spend (Meta + Google)", _rs(t["spend"]),  # after release the maximum is the limit, not the opening one
              f"max {_rs(p['cap'])}" if t["released"] else f"limit {_rs(p['opening'])}",
              f"{_rs((p['cap'] if t['released'] else p['opening']) - t['spend'])} left"],
             ["Net sales if today's pace holds", _rs(t["reforecast"]) if t["reforecast"] is not None else "—",
              _rs(p["forecast"]), gap(t["reforecast"], p["forecast"]) if t["reforecast"] is not None else "—"]]),
            "",
            f"Reserve budget, held back ({_rs(p['reserve'])}): {'released' if t['released'] else 'earned, can be released at ' + _ampm(p['release_hour']) if t['release_ok'] else 'not earned yet'}; "
            f"you may spend up to {_rs(t['allowed_now'])} more right now."]
    return "\n".join(lines)


def _demand(p: dict[str, Any], data: dict[str, Any], day: date) -> str:
    daily, w = data["daily"], windows(day)
    cols = [("Last 3 days", w["last_3"]), ("Last 7 days", w["last_7"]), (f"4 {_wd(day)}s", w["same_weekday_4"]),
            (f"8 {_wd(day)}s", w["same_weekday_8"])]

    def num(key: str, days: list[str], money: bool = False) -> str:
        v = avg(daily, days, key)
        return "—" if v is None else _rs(v) if money else f"{v:,.0f}"

    rows = [["Website visits"] + [num("sessions", d) for _, d in cols],
            ["Add-to-cart clicks"] + [num("add_to_cart_events", d) for _, d in cols],
            ["Visits that add to cart"] + [_pct(weighted_rate(daily, d, "add_to_cart_rate"), 2) for _, d in cols],
            ["Visits that reach checkout"] + [_pct(weighted_rate(daily, d, "checkout_rate"), 2) for _, d in cols],
            ["Visits that buy"] + [_pct(weighted_rate(daily, d, "conversion_rate"), 2) for _, d in cols],
            ["Meta ad click rate"] + [_pct(ratio_sum(daily, d, "meta_clicks", "meta_impressions"), 2) for _, d in cols],
            ["Google ad click rate"] + [_pct(ratio_sum(daily, d, "google_clicks", "google_impressions"), 2) for _, d in cols],
            ["Average order value (incl. GST)"] + [_rs(v) if (v := ratio_sum(daily, d, "placement", "placement_orders"))
                                                    else "—" for _, d in cols],
            ["Sales before returns"] + [num("sales_br", d, True) for _, d in cols],
            ["Returns booked"] + [num("returns_closed", d, True) for _, d in cols],
            ["Net sales (dashboard)"] + [num("net_sales", d, True) for _, d in cols]]
    s, r = p["sessions_plan"], p["rates"]
    lines = [_table(["Daily average"] + [c for c, _ in cols], rows), ""]
    if s and all(r.values()):
        lines.append(f"A typical {_wd(day)} (last 4): about {s:,.0f} website visits; about "
                     f"{s * r['add_to_cart_rate']:,.0f} of them add to cart, {s * r['checkout_rate']:,.0f} reach checkout "
                     f"and {s * r['conversion_rate']:,.0f} buy.")
    yd = daily.get((day - timedelta(days=1)).isoformat(), {})
    if yd:
        lines += ["", f"Yesterday ({(day - timedelta(days=1)).strftime('%A %d %b')}, full day): "
                      f"{yd.get('placement_orders', 0):.0f} orders worth {_rs(yd.get('placement', 0))} (incl. GST); sales "
                      f"before returns {_rs(yd.get('sales_br', 0))}, returns booked {_rs(yd.get('returns_closed', 0))}, net "
                      f"sales {_rs(yd.get('net_sales', 0))}; ad spend {_rs(yd.get('ad_spend', 0))}, profit on the "
                      f"dashboard {_rs(yd.get('net_profit', 0))}."]
    lines += ["", "Net sales = sales before returns minus returns booked that day. Order counts here and on the "
                  "dashboard are counted slightly differently, so they may not match exactly."]
    return "\n".join(lines)


def _action(a: dict[str, Any], first: bool, recheck: str, words: dict[str, str]) -> str:
    """The row's action in the reference brief's words, picked by the profit signal (wording in plan.actions)."""
    n = round(a["y_orders"])
    sig = a["signal"]
    key = ("first" if first else "fund") if sig == "Fund first" else "watch" if sig == "Watch (new)" else \
          ("control_slip" if a["y_profit"] < 0 else "control_recover") if sig == "Control" else \
          ("pause" if a.get("no_ad") else "reduce")
    text = words[key].format(orders=f"{n} order{'' if n == 1 else 's'} yesterday", recheck=recheck)
    text = text[:-1] if text.endswith("..") else text  # "Recheck at 2 p.m.." when a time ends the sentence
    return text + (" No active ad." if a.get("no_ad") and key != "pause" else "")


def _best_window(counts: list[float], bands: tuple[tuple[int, int], ...]) -> int:
    return max(range(len(bands)), key=lambda i: counts[i] / (bands[i][1] - bands[i][0]))  # orders per hour


def _sku_action(s: dict[str, Any], weekday: str, bands: tuple[tuple[int, int], ...] | None = None) -> str:
    """Which window to push a product's ads in: the busiest per hour over 10 days, checked against the same weekdays."""
    bands = bands or WINDOWS
    if sum(s["recent"]) < 10:
        return "Too few orders to time"
    name = lambda i: f"{bands[i][0]:02d}–{bands[i][1]:02d}"  # noqa: E731
    r, w = _best_window(s["recent"], bands), _best_window(s["weekdays"], bands)
    if r == w or sum(s["weekdays"]) < 10:  # a weekday sample under 10 orders cannot overrule the 10 days
        return f"Push {name(r)}"
    return f"Push {name(r)}; {weekday}s lean {name(w)}"


def _campaigns(p: dict[str, Any], day: date, days: int) -> str:
    """Every campaign that spent yesterday: one row each with profit and action (Fund-first first, then spend)."""
    every = [a for a in p["campaigns"] if a["name"] != "Unattributed"]
    camps = sorted(every, key=lambda a: (a["signal"] != "Fund first", -a["y_spend"]))
    cut = (p.get("today") or {}).get("cut")
    ahead = [c["hour"] for c in p["checkpoints"] if cut is None or c["hour"] > cut]
    # Last configured checkpoint (default 20 → 8 p.m.) is the close — never a hardcoded "10 p.m.".
    last_cp = max((c["hour"] for c in p["checkpoints"]), default=20)
    recheck = _ampm(ahead[0]) if ahead else f"the {_ampm(last_cp)} close"
    words = p["actions"]
    rows = [[a["name"], _rs(a["y_profit"]), _rs(a["p_profit"]), _action(a, i == 0, recheck, words)]
            for i, a in enumerate(camps)]
    un = next((a for a in p["campaigns"] if a["name"] == "Unattributed"), None)
    prior_end = (day - timedelta(days=2)).strftime("%d %b")
    counts = ", ".join(f"{n} {sig}" for sig, n in Counter(a["signal"] for a in camps).items())
    return "\n".join([
        _table(["Campaign", "Yesterday profit", f"Prior {days}d profit", f"{_wd(day)} action"], rows), "",
        f"Profit is an estimate: the campaign's sales, less expected returns ({_pct(p['return_rate'])}) and product costs "
        f"(we keep {_pct(p['margin'])} of net sales), minus its ad spend. \"Prior {days}d\" is the {days} days to "
        f"{prior_end}. All {len(camps)} campaigns that spent yesterday"
        + (f" ({counts})" if counts else "")
        + "; whether they run today depends on their settings and budget this morning "
        "(live budgets are in the email's decision list)."
        + (f" Orders not linked to any campaign yesterday: {un['y_orders']:.0f} ({_rs(un['y_profit'])} estimated profit)."
           if un else "")])


def campaign_list(p: dict[str, Any]) -> str:
    """Every campaign row for the model's decision list (prompt only); same set as the PDF table."""
    return "\n".join(f"- {a['name']} — {a['channel']} — live daily budget {a.get('budget', '—')}"
                     f"{' (no active ad)' if a.get('no_ad') else ''} — {a['signal']}"
                     for a in p["campaigns"] if a["name"] != "Unattributed")


def _forecast(p: dict[str, Any], data: dict[str, Any], day: date) -> str:
    wl = {"same_weekday_4": f"4 {_wd(day)}s", "same_weekday_8": f"8 {_wd(day)}s", "last_7": "7 recent days"}
    m, cap, opening = p["margin"], p["cap"], p["opening"]
    scen = [["Weak day", p["downside"], opening], ["Expected day, reserve kept", p["forecast"], opening],
            ["Expected day, reserve spent", p["forecast"], cap], ["Strong day", p["strong"], cap]]
    st = p["settled"]
    skip = {"from", "to", "return_revenue", "rto_revenue"}
    shop = next((v for k, v in st.items() if k not in skip and isinstance(v, dict) and "gross_sales" in v), {})
    base = shop.get("gross_sales", 0.0) - shop.get("discounts", 0.0) - shop.get("cancels", 0.0)
    daily, w = data["daily"], windows(day)
    pace = ", ".join(f"by {_ampm(c['hour'])} {_pct(c['share'], 0)} ({_rs(c['target']) if c['target'] else '—'})"
                     for c in p["checkpoints"])
    first = p["checkpoints"][0] if p["checkpoints"] else None
    sess = (f" By {_ampm(first['hour'])} we expect about {p['sessions_plan'] * first['session_share']:,.0f} website visits."
            if first and p["sessions_plan"] and first["session_share"] else "")
    bulk = "; ".join(f"{d} {_rs(v)}" for d, v in sorted(p["bulk"].items())) or "none"
    source = p.get("forecast_source") or "sunday_weights"
    expected_returns = p["sales_forecast"] - p["forecast"]
    if source == "forecast_metrics":
        how = [
            f"### What we expect today: {_rs(p['sales_forecast'])} gross sales",
            f"Our forecast for {_wd(day)} {day.strftime('%d %b')} is {_rs(p['sales_forecast'])} in gross sales "
            f"(before returns). Expected returns at {_pct(p['return_rate'])}: {_rs(expected_returns)}. "
            f"Net sales = gross − returns = {_rs(p['forecast'])}. The likely net range is {_rs(p['downside'])} on a "
            f"weak day to {_rs(p['strong'])} on a strong day. Ad spend limits use that net figure.",
        ]
    else:
        calc = " + ".join(
            f"{float(p['weights_cfg'][k]):.0%} x {_rs(v)} ({wl.get(k, k)})"
            for k, v in p["parts"].items() if v is not None and k in p.get("weights_cfg", {})
        )
        how = [
            f"### What we expect today: {_rs(p['sales_forecast'])} gross sales",
            f"Gross sales (before returns), from recent days: {calc} = {_rs(p['sales_forecast'])}."
            + (f" Over the last 12 {_wd(day)}s it averaged {_rs(p['avg12'])}." if p["avg12"] else ""),
            f"We expect {_pct(p['return_rate'])} of that to come back as returns "
            f"({_rs(expected_returns)}), leaving {_rs(p['forecast'])} in net sales (gross − returns).",
            "",
            (f"The last {len(p['backtest'])} {_wd(day)}s actually sold "
             f"{', '.join(_rs(b['actual']) for b in p['backtest'])} before returns; this method missed by "
             f"{_rs(p['mae'])} on average on those days." if p["backtest"] else "Too little history to check this method."),
            f"Allowing for that typical miss, a weak day would be about {_rs(p['downside'])} and a strong day about "
            f"{_rs(p['strong'])} in net sales.",
        ]
    return "\n".join([
        *how,
        "",
        _table(["If the day ends as a", "Net sales", "Total ad spend", "Estimated profit"],
               [[n, _rs(s), _rs(sp), _rs(m * s - sp)] for n, s, sp in scen]),
        "",
        f"Estimated profit = {_pct(m)} of net sales (what we keep after product and order costs, from orders placed "
        f"{st['from']} to {st['to']}) minus ad spend; fixed overheads and tax are not included. Spending the full "
        f"{_rs(cap)} only breaks even if net sales reach {_rs(cap / m)}; on a weak day ({_rs(p['downside'])}) it would "
        f"leave {_rs(m * p['downside'] - cap)}.",
        "",
        "### Returns",
        f"About {_pct(p['return_rate'])} of sales come back: {_rs(st.get('return_revenue', 0))} in customer returns and "
        f"{_rs(st.get('rto_revenue', 0))} in undelivered orders sent back (RTO), out of {_rs(base)} of sales on orders "
        f"placed {st['from']} to {st['to']}.",
        f"The dashboard books returns when they are processed, not when the order was placed: on average "
        f"{_rs(avg(daily, w['same_weekday_4'], 'returns_closed') or 0)} a day on the last 4 {_wd(day)}s, "
        f"{_rs(avg(daily, w['last_7'], 'returns_closed') or 0)} over the last 7 days and "
        f"{_rs(avg(daily, w['last_28'], 'returns_closed') or 0)} over the last 28 days. Unusually large batches in the "
        f"last 28 days (over {p['bulk_multiple']:g}x a normal day): {bulk}. A large batch can make a day look like a loss "
        f"on the dashboard even when sales were normal, so it is left out of the forecast and the reserve rule.",
        "",
        f"Reserve rule: at {_ampm(p['release_hour'])}, release the {_rs(p['reserve'])} reserve only if net sales at today's "
        f"pace still reach {_rs(p['forecast'])} and the day would still make at least {_rs(p['cushion'])} profit with the "
        f"full {_rs(cap)} spent. After that, keep total ad spend within {_rs(cap)}, and stop sooner if more spend would "
        f"take today's profit below {_rs(p['cushion'])}.",
        "",
        f"Pacing: to reach the forecast we need about {_rs(p['implied_placement'] or 0)} of orders placed today (incl. "
        f"GST). Where we should be at each check (share of the day's orders, from recent {_wd(day)}s): {pace}.{sess} Each hour the "
        f"day is re-estimated from orders so far, using these same shares."])


def blocks(plan: dict[str, Any], data: dict[str, Any], day: date, cfg: dict[str, Any]) -> dict[str, str]:
    plan = {**plan, "weights_cfg": cfg["weights"], "release_hour": int(cfg["release_hour"]),
            "actions": cfg["actions"], "bulk_multiple": float(cfg["bulk_multiple"])}
    return {"[[PLAN_EXECUTION]]": _execution(plan, day), "[[PLAN_DEMAND]]": _demand(plan, data, day),
            "[[PLAN_CAMPAIGNS]]": _campaigns(plan, day, int(cfg["campaign_days"])),
            "[[PLAN_FORECAST]]": _forecast(plan, data, day)}


def summary(p: dict[str, Any]) -> dict[str, Any]:
    """D-281: figures the app shows from a brief and the basis the campaign meter uses.

    ``forecast`` / ``p50`` are net (= forecasted gross − forecasted returns) when tool-backed; marketing
    paces on ``sales_forecast`` (gross).
    """
    t = p.get("today") or {}
    return {
        "day": p.get("day"),
        "forecast": p.get("forecast"),  # net = gross − returns
        "p50": p.get("forecast") if p.get("forecast_source") == "forecast_metrics" else None,
        "sales_before_returns": p.get("sales_forecast"),
        "estimated_returns": (p["sales_forecast"] - p["forecast"])
        if p.get("sales_forecast") is not None and p.get("forecast") is not None else None,
        "downside": p.get("downside"),
        "strong": p.get("strong"),
        "mae": p.get("mae"),
        "margin": p.get("margin"),
        "return_rate": p.get("return_rate"),
        "forecast_source": p.get("forecast_source"),
        "forecast_engine": p.get("forecast_engine"),
        "today": {k: t.get(k) for k in ("cut", "placement", "pace_target", "reforecast")} if t else None,
        # D-287: checkpoint whose settled hour is still incomplete (page-1 note; decided on the last complete hour)
        "settled_pending": p.get("settled_pending"),
        "no_cut": bool(p.get("no_cut")),
    }


async def build(mcp: Any, brand: str, cfg_in: dict[str, Any] | None, now: datetime | None = None,
                live: dict[str, Any] | None = None, deps: Any | None = None,
                chronos_url: str | None = None,
                tool_fc: dict[str, Any] | None = None) -> tuple[dict[str, str], dict[str, Any]]:
    """PDF blocks keyed by marker, plus the plan figures for the model. ``mode: track`` adds today so far; ``live`` is
    the run's Meta snapshot (live budgets).

    Prefer ``tool_fc`` from the shared ``day_forecast`` store (dashboard/meter/CE all use the same P50). If omitted
    and ``deps`` is set, calls ``forecast_metrics`` once; otherwise the Sunday blend is kept for unit tests.
    """
    cfg = {**DEFAULTS, **(cfg_in or {})}
    cfg["actions"] = {**DEFAULTS["actions"], **(cfg.get("actions") or {})}  # a trigger may override some wording only
    now = (now or datetime.now(IST)).astimezone(IST)
    day = now.date()
    data = await fetch(mcp, brand, day, cfg)
    if tool_fc is None and deps is not None:
        tool_fc = await tool_forecast_net_sales(deps, day, chronos_url=chronos_url)
    track = cfg.get("mode") == "track"
    cut = await _complete_hour(mcp, brand, day) if track else None
    plan = compute(data, day, cfg, cut, now.hour, tool_fc=tool_fc)
    plan["no_cut"] = track and cut is None
    # Decision at checkpoint H needs settled (H−1)–H data (cut through H:00). Same rule for every checkpoint.
    cut_label = (plan.get("today") or {}).get("cut")
    plan["settled_pending"] = (
        pending_checkpoint(cut_label, now_hour=now.hour, checkpoints=list(cfg["checkpoints"])) if track else None
    )
    live_budgets(plan["campaigns"], live)
    return blocks(plan, data, day, cfg), plan
