"""D-276 / tool-backed forecast: the Campaign Execution day plan — every figure from tools, not the LLM.

The model used to fetch and add up these figures itself. On 2026-12-07 it summed sales over product-split rows
(₹67,796 / 23 orders for ₹44,036 / 17) and left most cells "No data". Here the data layer is read via the same
tools the agent uses (``metrics_query`` / ``build_dataset_query``, and ``forecast_metrics`` for today's net-sales
forecast); each page's tables are built as PDF-ready markdown; the model only writes the analysis and decisions.

Basis (owner, 2026-12-07 + 2026-12-08): the central net-sales forecast is ``forecast_metrics`` (Chronos) for today.
Settled order-date return rate and contribution margin still come from metrics queries; they drive the cap
(cap_pct × net forecast), the opening ceiling (opening_share × cap) and modelled campaign profit. Booking-date
return postings are a separate risk line. Placement sales incl. GST pace the day by hour; campaigns are ranked by
profit per rupee. Cap, cushion and windows come from the trigger's ``plan`` config, not from here.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any

from seleric_swarm.services.bots.tracking import IST, _rs, _squash

WINDOWS = ((0, 11), (11, 14), (14, 17), (17, 20), (20, 24))
DEFAULTS: dict[str, Any] = {
    "cap_pct": 0.40, "opening_share": 0.80, "cushion": 5000, "bulk_multiple": 3.0, "campaign_days": 10, "sku_count": 3,
    "settled_days": [31, 60], "weights": {"same_weekday_4": 0.5, "same_weekday_8": 0.25, "last_7": 0.25},
    "checkpoints": [11, 14, 17, 20], "release_hour": 17,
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
SCOPE = "shopify"  # sales platform the plan covers; Amazon is out of scope (owner 2026-12-07)
MARKERS = ("[[PLAN_EXECUTION]]", "[[PLAN_DEMAND]]", "[[PLAN_CAMPAIGNS]]", "[[PLAN_FORECAST]]")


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


def _k(v: float | None) -> str:
    return "—" if v is None else f"{v:.3f}"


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


async def _complete_hour(mcp: Any, brand: str, day: date) -> int | None:
    """The last hour of *day* every hourly source has fully delivered (D-271 coverage); None before the first.

    The returned value is the bucket hour (e.g. 16 = the 16:00–17:00 / 4–5 p.m. hour is complete). ``compute`` turns
    that into a report cut of bucket+1 (e.g. 17 → "to 17:00 IST"), which is what the 5 p.m. decision needs.
    """
    from seleric_swarm.agent.mcp_toolset import _execute

    payload, err = await _execute(mcp, "build_dataset_query", {
        "brand_id": brand, "name": "plan_coverage", "grain": "hour", "measures": ["total_sales", "ad_spend", "sessions"],
        "time_range": {"start": day.isoformat(), "end": day.isoformat()}})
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


async def fetch(mcp: Any, brand: str, day: date, cfg: dict[str, Any]) -> dict[str, Any]:
    """Every series the plan needs, keyed by IST date (and hour). *day* is the plan day; history ends the day before."""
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
    data: dict[str, Any] = {"daily": {}, "hourly": {}, "sessions_h": {}, "campaigns": [], "sku": [], "spend_h": {},
                            "settled": {"from": s_lo.isoformat(), "to": s_hi.isoformat()}}
    daily = data["daily"]
    pnl = [r for r in pnl if r.get("sales_platform") == SCOPE]  # owner 2026-12-07: Amazon is out of scope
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
    data["settled"] |= {"shopify": _sum_rows([r for r in settled_pnl if r.get("sales_platform") == SCOPE], keys),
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
    """(return rate, contribution margin) of settled Shopify orders (Amazon is out of scope).

    Return rate = returns + RTO of orders placed in the window (order date) ÷ their sales before returns
    (gross − discounts − cancels). Margin = contribution before ads ÷ net sales over the same days."""
    shop = settled.get("shopify") or {}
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


def sku_windows(sku: list[tuple[str, int, str, float]], recent: list[str], weekdays: list[str], top: int) -> list[dict[str, Any]]:
    """Orders containing each product by IST window, for the *top* products by orders over *recent* days."""
    totals: dict[str, float] = {}
    for d, _h, p, n in sku:
        if d in recent and p:
            totals[p] = totals.get(p, 0.0) + n
    out = []
    for p in sorted(totals, key=lambda k: -totals[k])[:top]:
        row: dict[str, Any] = {"product": p}
        for label, days in (("recent", recent), ("weekdays", weekdays)):
            row[label] = [sum(n for d, h, pp, n in sku if pp == p and d in days and lo <= h < hi) for lo, hi in WINDOWS]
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
        if r is None:  # the snapshot lists ACTIVE campaigns only
            a["budget"] = "not active"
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

    Production briefs pass ``tool_fc`` from ``tool_forecast_net_sales`` (forecast_metrics). Without it, the older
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
        # Owner: take the number from Chronos P50 (tool_fc["p50"] / ["net"]).
        net = float(tool_fc.get("p50", tool_fc["net"]))
        down = float(tool_fc.get("p10", tool_fc["downside"]))
        strong = float(tool_fc.get("p90", tool_fc["strong"]))
        mae = float(tool_fc.get("mae") or abs(net - down))
        S = net / keep if keep > 0 else net  # implied sales before returns for pacing / return line
        bt: list[dict[str, Any]] = []
        parts: dict[str, Any] = {"forecast_metrics_p50": net}
        source = "forecast_metrics"
        engine = tool_fc.get("engine") or tool_fc.get("model_id") or "forecast_metrics"
    else:
        fc = forecast(daily, day, cfg)
        if fc["value"] is None:
            raise ValueError("missing history: sales forecast, settled return rate or margin")
        bt = backtest(daily, day, cfg)
        mae = _mean([abs(b["error"]) for b in bt]) or 0.0
        S = fc["value"]
        net, down, strong = S * keep, max(0.0, S - mae) * keep, (S + mae) * keep
        parts = fc["parts"]
        source = "sunday_weights"
        engine = "sunday_weights"
    cap_pct, cushion = float(cfg["cap_pct"]), float(cfg["cushion"])
    cap = cap_pct * net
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
        "sku": sku_windows(data["sku"], w["last_10"], w["same_weekday_8"], int(cfg["sku_count"])),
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
        # 2026-12-07: gated on the data cut, the 5 p.m. release slipped to the ~7 p.m. run (data lags ~2 h)
        t["released"] = (end if now_hour is None else now_hour) >= int(cfg["release_hour"]) and t["release_ok"]
        t["allowed_now"] = t["allowance"] if t["released"] else max(0.0, opening - spent)
    return plan


# ---------- markdown blocks ----------

def _execution(p: dict[str, Any], day: date) -> str:
    """Page 1, as the D-279 reference brief: three tiles; hourly runs add today so far. Pace references and the rules
    behind the tiles are on page 4 (the model quotes them in its release table)."""
    lines = [_table(["Central net-sales forecast", "Opening spend ceiling", "Conditional maximum"],
                    [[_rs(p["forecast"]), _rs(p["opening"]), _rs(p["cap"])]])]
    if p.get("no_cut"):
        lines += ["", "Today so far: no complete hour of today's orders, spend and sessions has arrived yet (the data "
                      "lags the clock by about two hours); the plan stands until it does."]
    if need := p.get("settled_pending"):
        reached = _hhmm(p["today"]["cut"]) if p.get("today") and p["today"].get("cut") is not None else "no complete hour"
        lines += ["", f"!!critical!! The {_ampm(need)} decision needs settled data through {_hhmm(need)} IST "
                      f"(the hour just before it). That hour is not complete across sales, spend and sessions yet — "
                      f"this pack only reaches {reached} and is not the {_ampm(need)} review."]
    if "today" in p:
        t = p["today"]
        gap = (lambda a, b: _rs(a - b) if b else "—")  # noqa: E731
        lines += ["", f"### {_wd(day)} so far, to {_hhmm(t['cut'])} IST", _table(
            ["Measure", "So far", "Pace reference", "Gap"],
            [["Placement sales incl. GST", _rs(t["placement"]), _rs(t["pace_target"]) if t["pace_target"] else "—",
              gap(t["placement"], t["pace_target"])],
             ["Orders placed", f"{t['orders']:.0f}", "—", "—"],
             ["Sessions", f"{t['sessions']:,.0f}", f"{t['session_target']:,.0f}" if t["session_target"] else "—",
              f"{t['sessions'] - t['session_target']:+,.0f}" if t["session_target"] else "—"],
             ["Ad spend (Meta + Google)", _rs(t["spend"]),  # after release the cap is the limit, not the ceiling
              f"cap {_rs(p['cap'])}" if t["released"] else f"ceiling {_rs(p['opening'])}",
              f"{_rs((p['cap'] if t['released'] else p['opening']) - t['spend'])} left"],
             ["Reforecast net sales", _rs(t["reforecast"]) if t["reforecast"] is not None else "—", _rs(p["forecast"]),
              gap(t["reforecast"], p["forecast"]) if t["reforecast"] is not None else "—"]]),
            "",
            f"Reserve ({_rs(p['reserve'])}): {'released' if t['released'] else 'conditions met, opens at ' + _ampm(p['release_hour']) if t['release_ok'] else 'conditions not met'}; "
            f"further spend allowed now: {_rs(t['allowed_now'])}."]
    return "\n".join(lines)


def _demand(p: dict[str, Any], data: dict[str, Any], day: date) -> str:
    daily, w = data["daily"], windows(day)
    cols = [("Last 3 days", w["last_3"]), ("Last 7 days", w["last_7"]), (f"4 {_wd(day)}s", w["same_weekday_4"]),
            (f"8 {_wd(day)}s", w["same_weekday_8"])]

    def num(key: str, days: list[str], money: bool = False) -> str:
        v = avg(daily, days, key)
        return "—" if v is None else _rs(v) if money else f"{v:,.0f}"

    rows = [["Sessions"] + [num("sessions", d) for _, d in cols],
            ["Add-to-cart actions"] + [num("add_to_cart_events", d) for _, d in cols],
            ["Sessions adding to cart"] + [_pct(weighted_rate(daily, d, "add_to_cart_rate"), 2) for _, d in cols],
            ["Sessions reaching checkout"] + [_pct(weighted_rate(daily, d, "checkout_rate"), 2) for _, d in cols],
            ["Purchasing sessions"] + [_pct(weighted_rate(daily, d, "conversion_rate"), 2) for _, d in cols],
            ["Meta CTR"] + [_pct(ratio_sum(daily, d, "meta_clicks", "meta_impressions"), 2) for _, d in cols],
            ["Google CTR"] + [_pct(ratio_sum(daily, d, "google_clicks", "google_impressions"), 2) for _, d in cols],
            ["Placement basket, incl. GST"] + [_rs(v) if (v := ratio_sum(daily, d, "placement", "placement_orders")) else "—"
                                                for _, d in cols],
            ["Sales before returns"] + [num("sales_br", d, True) for _, d in cols],
            ["Closed returns posted"] + [num("returns_closed", d, True) for _, d in cols],
            ["Dashboard net sales"] + [num("net_sales", d, True) for _, d in cols]]
    s, r = p["sessions_plan"], p["rates"]
    lines = [_table(["Daily average"] + [c for c, _ in cols], rows), ""]
    if s and all(r.values()):
        lines.append(f"Planning case (4 {_wd(day)}s): {s:,.0f} sessions x {_pct(r['add_to_cart_rate'], 2)} cart / "
                     f"{_pct(r['checkout_rate'], 2)} checkout / {_pct(r['conversion_rate'], 2)} purchase = about "
                     f"{s * r['add_to_cart_rate']:,.0f} cart sessions, {s * r['checkout_rate']:,.0f} checkout sessions and "
                     f"{s * r['conversion_rate']:,.0f} purchasing sessions.")
    yd = daily.get((day - timedelta(days=1)).isoformat(), {})
    if yd:
        lines += ["", f"Yesterday ({(day - timedelta(days=1)).strftime('%A %d %b')}, full day): sales before returns "
                      f"{_rs(yd.get('sales_br', 0))}, closed returns posted {_rs(yd.get('returns_closed', 0))}, dashboard net "
                      f"sales {_rs(yd.get('net_sales', 0))}, ad spend {_rs(yd.get('ad_spend', 0))}, dashboard profit "
                      f"{_rs(yd.get('net_profit', 0))}; placement sales incl. GST {_rs(yd.get('placement', 0))} from "
                      f"{yd.get('placement_orders', 0):.0f} orders."]
    lines += ["", "Rates are weighted by sessions. Sales before returns = dashboard net sales + closed returns posted that "
                  "day. Dashboard orders and purchasing web sessions use different definitions."]
    return "\n".join(lines)


CAMPAIGN_ROWS = 9  # D-279: campaigns in the table (paired rows keep it to one page)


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


def _best_window(counts: list[float]) -> int:
    return max(range(len(WINDOWS)), key=lambda i: counts[i] / (WINDOWS[i][1] - WINDOWS[i][0]))  # orders per hour


def _sku_action(s: dict[str, Any], weekday: str) -> str:
    """Which window to push a product's ads in: the busiest per hour over 10 days, checked against the same weekdays."""
    if sum(s["recent"]) < 10:
        return "Too few orders to time"
    name = lambda i: f"{WINDOWS[i][0]:02d}–{WINDOWS[i][1]:02d}"  # noqa: E731
    r, w = _best_window(s["recent"]), _best_window(s["weekdays"])
    if r == w or sum(s["weekdays"]) < 10:  # a weekday sample under 10 orders cannot overrule the 10 days
        return f"Push {name(r)}"
    return f"Push {name(r)}; {weekday}s lean {name(w)}"


def _campaigns(p: dict[str, Any], day: date, days: int) -> str:
    every = [a for a in p["campaigns"] if a["name"] != "Unattributed"]
    # all Fund-first rows, then the most spend yesterday; table keeps the signal order, the rest go in one line
    pick = sorted(every, key=lambda a: (a["signal"] != "Fund first", -a["y_spend"]))[:CAMPAIGN_ROWS]
    camps = [a for a in every if a in pick]
    rest = [a for a in every if a not in pick]
    cut = (p.get("today") or {}).get("cut")
    ahead = [c["hour"] for c in p["checkpoints"] if cut is None or c["hour"] > cut]
    recheck = _ampm(ahead[0]) if ahead else "the 10 p.m. close"
    words = p["actions"]
    acts = [_action(a, i == 0, recheck, words) for i, a in enumerate(camps)]
    rows: list[list[str]] = []
    i = 0
    while i < len(camps):  # two campaigns with the same action share a row, as in the reference
        pair = camps[i:i + 2] if i + 1 < len(camps) and acts[i] == acts[i + 1] else camps[i:i + 1]
        rows.append([" / ".join(a["name"] for a in pair), " / ".join(_rs(a["y_profit"]) for a in pair),
                     " / ".join(_rs(a["p_profit"]) for a in pair), acts[i]])
        i += len(pair)
    un = next((a for a in p["campaigns"] if a["name"] == "Unattributed"), None)
    prior_end = (day - timedelta(days=2)).strftime("%d %b")
    counts = ", ".join(f"{n} {sig}" for sig, n in Counter(a["signal"] for a in rest).items())
    return "\n".join([
        _table(["Campaign", "Yesterday profit", f"Prior {days}d profit", f"{_wd(day)} action"], rows), "",
        f"Profit = margin {_pct(p['margin'])} x sales before returns x (1 − {_pct(p['return_rate'])}) − ad spend; prior = "
        f"{days} days to {prior_end}. These campaigns spent yesterday; today's delivery depends on settings and budget at "
        "opening (live budgets: the email's decision list)."
        + (f" Also spent yesterday: {len(rest)} smaller campaigns ({counts}; {_rs(sum(a['y_spend'] for a in rest))} spend, "
           f"{_rs(sum(a['y_profit'] for a in rest))} modelled profit); each is in the email's decision list." if rest else "")
        + (f" Unattributed orders yesterday: {un['y_orders']:.0f} ({_rs(un['y_profit'])} modelled profit)." if un else "")])


def campaign_list(p: dict[str, Any]) -> str:
    """Every campaign row for the model's decision list (prompt only): the PDF table shows the top CAMPAIGN_ROWS."""
    return "\n".join(f"- {a['name']} — {a['channel']} — live daily budget {a.get('budget', '—')}"
                     f"{' (no active ad)' if a.get('no_ad') else ''} — {a['signal']}"
                     for a in p["campaigns"] if a["name"] != "Unattributed")


def _forecast(p: dict[str, Any], data: dict[str, Any], day: date) -> str:
    wl = {"same_weekday_4": f"4 {_wd(day)}s", "same_weekday_8": f"8 {_wd(day)}s", "last_7": "7 recent days"}
    m, cap, opening, keep = p["margin"], p["cap"], p["opening"], 1.0 - p["return_rate"]
    scen = [["Downside", p["downside"], opening], ["Central / reserve held", p["forecast"], opening],
            ["Central / reserve used", p["forecast"], cap], ["Strong", p["strong"], cap]]
    st = p["settled"]
    shop = st.get("shopify") or {}
    base = shop.get("gross_sales", 0.0) - shop.get("discounts", 0.0) - shop.get("cancels", 0.0)
    daily, w = data["daily"], windows(day)
    pace = ", ".join(f"{_ampm(c['hour'])} {_pct(c['share'], 0)} ({_rs(c['target']) if c['target'] else '—'})"
                     for c in p["checkpoints"])
    first = p["checkpoints"][0] if p["checkpoints"] else None
    sess = (f" Sessions by {_ampm(first['hour'])}: about {p['sessions_plan'] * first['session_share']:,.0f}."
            if first and p["sessions_plan"] and first["session_share"] else "")
    bulk = "; ".join(f"{d} {_rs(v)}" for d, v in sorted(p["bulk"].items())) or "none"
    source = p.get("forecast_source") or "sunday_weights"
    if source == "forecast_metrics":
        how = [
            f"### How the {_rs(p['forecast'])} net-sales forecast was produced",
            f"Tool call: forecast_metrics on net_sales for {_wd(day)} {day.isoformat()} "
            f"(engine {p.get('forecast_engine') or 'forecast_metrics'}). "
            f"The plan number is Chronos P50 = {_rs(p['forecast'])}; downside / strong = P10 / P90 "
            f"{_rs(p['downside'])} / {_rs(p['strong'])}.",
            f"Implied sales before returns at the settled return rate {_pct(p['return_rate'])}: "
            f"{_rs(p['sales_forecast'])} (used only for pacing and the expected-returns line).",
        ]
    else:
        calc = " + ".join(
            f"{float(p['weights_cfg'][k]):.0%} x {_rs(v)} ({wl.get(k, k)})"
            for k, v in p["parts"].items() if v is not None and k in p.get("weights_cfg", {})
        )
        how = [
            f"### How the {_rs(p['forecast'])} estimate was calculated",
            f"Sales before returns: {calc} = {_rs(p['sales_forecast'])}."
            + (f" Across 12 {_wd(day)}s it averaged {_rs(p['avg12'])}." if p["avg12"] else ""),
            f"Expected returns on these orders: {_pct(p['return_rate'])} x {_rs(p['sales_forecast'])} = "
            f"{_rs(p['sales_forecast'] - p['forecast'])}, so net sales {_rs(p['forecast'])}.",
            "",
            (f"Last {len(p['backtest'])} {_wd(day)} actuals (before returns) were "
             f"{', '.join(_rs(b['actual']) for b in p['backtest'])}. Replaying the same rule with only the data "
             f"available before each {_wd(day)} gave an average absolute error of {_rs(p['mae'])}."
             if p["backtest"] else "No back-test: too little history."),
            f"Downside / strong = (forecast ∓ error) x (1 − return rate) = {_rs(p['downside'])} / {_rs(p['strong'])} net sales.",
        ]
    return "\n".join([
        *how,
        "",
        _table(["Closing scenario", "Net sales", "Total spend", "Modelled profit"],
               [[n, _rs(s), _rs(sp), _rs(m * s - sp)] for n, s, sp in scen]),
        "",
        f"Modelled profit = margin {_pct(m)} x net sales − spend (contribution before ads ÷ net sales of settled orders, "
        f"{st['from']} to {st['to']}); excludes fixed overhead and tax. At {_rs(cap)} spend, break-even is "
        f"{_rs(cap / m)} net sales; at the downside {_rs(p['downside'])} that spend gives {_rs(m * p['downside'] - cap)}.",
        "",
        "### Returns, analysed separately",
        f"Return rate {_pct(p['return_rate'])} = Shopify returns {_rs(st.get('return_revenue', 0))} + RTO "
        f"{_rs(st.get('rto_revenue', 0))} on orders placed {st['from']} to {st['to']} (order date) ÷ their sales before "
        f"returns {_rs(base)} (gross − discounts − cancels).",
        f"Dashboard postings by booking date: closed returns averaged {_rs(avg(daily, w['same_weekday_4'], 'returns_closed') or 0)} "
        f"on the last 4 {_wd(day)}s, {_rs(avg(daily, w['last_7'], 'returns_closed') or 0)} over 7 days and "
        f"{_rs(avg(daily, w['last_28'], 'returns_closed') or 0)} over 28 days. Bulk postings in the last 28 days (over "
        f"{p['bulk_multiple']:g}x the 28-day mean): {bulk}. A bulk posting can turn the dashboard day negative without any "
        f"change in demand; it is kept out of the forecast and the reserve rule.",
        "",
        f"Reserve rule: at {_ampm(p['release_hour'])}, release the {_rs(p['reserve'])} reserve only if the reforecast reaches "
        f"{_rs(p['forecast'])} and margin x reforecast − cap ≥ {_rs(p['cushion'])}. Then limit further spend to the smaller "
        f"of {_rs(cap)} less spend to date and margin x reforecast − spend to date − {_rs(p['cushion'])}, floored at zero.",
        "",
        f"Pacing: 4 {_wd(day)}s gave {_k(p['k'])} sales before returns per rupee of placement sales (incl. GST), so "
        f"{_rs(p['sales_forecast'])} implies about {_rs(p['implied_placement'] or 0)} placement sales. Cumulative share and "
        f"pace reference by {pace}.{sess} Reforecast = observed placement ÷ elapsed share x {_k(p['k'])} x {keep:.3f}."])


def blocks(plan: dict[str, Any], data: dict[str, Any], day: date, cfg: dict[str, Any]) -> dict[str, str]:
    plan = {**plan, "weights_cfg": cfg["weights"], "release_hour": int(cfg["release_hour"]),
            "actions": cfg["actions"], "bulk_multiple": float(cfg["bulk_multiple"])}
    return {"[[PLAN_EXECUTION]]": _execution(plan, day), "[[PLAN_DEMAND]]": _demand(plan, data, day),
            "[[PLAN_CAMPAIGNS]]": _campaigns(plan, day, int(cfg["campaign_days"])),
            "[[PLAN_FORECAST]]": _forecast(plan, data, day)}


def summary(p: dict[str, Any]) -> dict[str, Any]:
    """D-281: figures the app shows from a brief (Today › On track) and the basis the campaign meter uses.

    ``forecast`` is Chronos P50 when ``forecast_source`` is forecast_metrics.
    """
    t = p.get("today") or {}
    return {
        "day": p.get("day"),
        "forecast": p.get("forecast"),  # P50 when tool-backed
        "p50": p.get("forecast") if p.get("forecast_source") == "forecast_metrics" else None,
        "downside": p.get("downside"),
        "strong": p.get("strong"),
        "mae": p.get("mae"),
        "margin": p.get("margin"),
        "return_rate": p.get("return_rate"),
        "forecast_source": p.get("forecast_source"),
        "forecast_engine": p.get("forecast_engine"),
        "today": {k: t.get(k) for k in ("cut", "placement", "pace_target", "reforecast")} if t else None,
        # D-287: checkpoint whose settled hour is still incomplete (worker requeue + page-1 banner)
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
