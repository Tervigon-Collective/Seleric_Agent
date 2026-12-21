"""Today, live, and every past day hour by hour, on the Live data page's definitions.

One rule for where each number comes from:

* today from the live tables Live data reads: ``serve.live_orders`` (gross sales and orders, with the hot path's own
  filter and gross formula), ``serve.live_funnel_hourly`` (site visits, add-to-carts), ``serve.meta_ads_hourly`` and
  ``serve.google_ads_hourly`` (spend) topped up with the hot store's live Meta total;
* every earlier day from the tables those are built from, which keep the history: ``serve.commerce_orders`` (the same
  orders and the same gross: exchange orders at their charged total), ``serve.fct_web_session`` (one row a session,
  hour from its start in IST) and the same ad tables. For whole days the two agree to the rupee; ``check`` compares
  yesterday both ways on every read.

The server only assembles counts (gross sales, orders, visits, add-to-carts, spend) by day and hour; comparisons,
the usual-day range and the funnel split are worked out on the page. Net sales count an order only once it is paid,
so est. profit and ads share are today's figures only.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
COUNTS = ("sales", "orders", "visits", "carts", "spend")  # the order of each hour's numbers in the payload
# Visits and last-click orders by who paid for the click, and spend by platform: the paid-or-demand split.
SOURCES = ("v_meta", "v_google", "v_unpaid", "o_meta", "o_google", "o_unpaid", "meta", "google")
# The deeper funnel (product views, checkouts), the order mix (new customers, cash on delivery, discounts ex tax) and
# ad delivery from the hourly ad tables only (Meta spend there, impressions, link clicks; Google impressions, clicks).
DETAIL = ("views", "checkouts", "new", "cod", "disc", "m_spend", "m_imp", "m_clk", "g_imp", "g_clk")
DAILY = ("m_day", "g_day")  # each platform's spend from its daily table, to find days its hourly table missed
GAP = 0.8  # an hourly table holding under 80% of the daily total missed part of that day
_GROUP = ("multiIf(startsWith({c}, 'ig_') OR startsWith({c}, 'fb_') OR startsWith({c}, 'meta') OR {c} IN ('audience_network',"
          " 'messenger'), 'meta', startsWith({c}, 'google_') AND {c} != 'google_free_listing', 'google',"
          " {c} = 'exchange_replacement', 'exchange', 'unpaid')")  # exchanges are not new demand: in no group


def _by_group(kind: str, c: str, agg: str = "") -> str:
    """``countIf``/``sumIf`` columns ``<kind>_meta``, ``_google``, ``_unpaid`` over channel column ``c``."""
    g = _GROUP.format(c=c)
    return ", ".join(f"{'sumIf(' + agg + ', ' if agg else 'countIf('}{g} = '{x}') AS {kind}_{x}" for x in ("meta", "google", "unpaid"))
BASELINE_DAYS = 56  # the last eight same weekdays make the usual day
RANGES = (7, 28, 91, 365)
_EXCHANGE_GROSS = ("if(startsWith(order_name, 'Ex-'), coalesce(gross_revenue, 0), greatest(0, coalesce(gross_revenue, 0)"
                   " - coalesce(total_tax, 0) + coalesce(total_discounts, 0) / 1.18))")

Rows = Callable[[str], list[dict[str, Any]]]
Hourly = dict[str, dict[tuple[date, int], float]]  # metric -> {(day, hour): value}


def _rows(rows: Rows | None) -> Rows:
    from seleric_swarm.services.bots.hot_attribution import ch_json_rows

    return rows or (lambda s: ch_json_rows(s + "\nFORMAT JSONEachRow"))


def _run(queries: list[str], rows: Rows) -> list[dict[str, Any]]:
    with ThreadPoolExecutor(max_workers=len(queries)) as pool:
        return [r for rs in pool.map(rows, queries) for r in rs]


def _collect(found: list[dict[str, Any]]) -> Hourly:
    out: Hourly = {m: {} for m in (*COUNTS, *SOURCES, *DETAIL, *DAILY, "net")}
    for r in found:
        at = (date.fromisoformat(str(r["d"])[:10]), int(r["h"]))
        for m in out:
            if r.get(m) is not None:
                out[m][at] = out[m].get(at, 0.0) + float(r[m])
    return out


def _spend_sql(brand: int, where: str) -> list[str]:
    return [f"""SELECT report_date AS d, hour_of_day AS h, sum(meta_spend) AS spend, sum(meta_spend) AS meta,
  sum(meta_spend) AS m_spend, sum(meta_impressions) AS m_imp, sum(meta_link_clicks) AS m_clk
  FROM serve.meta_ads_hourly WHERE brand_id = {brand} AND {where} GROUP BY d, h""",
            f"""SELECT report_date AS d, hour_of_day AS h, sum(google_spend) AS spend, sum(google_spend) AS google,
  sum(google_impressions) AS g_imp, sum(google_clicks) AS g_clk
  FROM serve.google_ads_hourly WHERE brand_id = {brand} AND {where} GROUP BY d, h"""]


def fetch_today(brand: int, day: date, rows: Rows | None = None) -> Hourly:
    """Today from the live tables, with the hot path's own order filter and gross."""
    from seleric_swarm.services.bots import hot_attribution as ha

    d = day.isoformat()
    return _collect(_run([
        f"""SELECT '{d}' AS d, toHour(toTimeZone(order_created_at, 'Asia/Kolkata')) AS h, sum({ha._LIVE_GROSS.format(alias="")}) AS sales,
  sum(net_revenue) AS net, count() AS orders, {_by_group("o", "lt_channel")}, countIf(is_new_customer = 1) AS new,
  countIf(is_cod = 1) AS cod, sumIf(coalesce(total_discounts, 0), is_exchange_replacement = 0) / 1.18 AS disc FROM serve.live_orders WHERE {ha._BASE_FILTER.format(brand=brand, day=d)} GROUP BY h""",
        f"""SELECT '{d}' AS d, report_hour AS h, sum(sessions) AS visits, sum(atc_sessions) AS carts, {_by_group("v", "channel", "sessions")},
  sum(pdp_sessions) AS views, sum(checkout_sessions) AS checkouts FROM serve.live_funnel_hourly
  WHERE brand_id = {brand} AND report_date = toDate('{d}') GROUP BY h""",
        *_spend_sql(brand, f"report_date = toDate('{d}')"),
    ], _rows(rows)))


def fetch_history(brand: int, start: date, end: date, rows: Rows | None = None) -> Hourly:
    """``start``..``end`` (inclusive, IST) from the history tables, on the live tables' definitions."""
    a, b = start.isoformat(), (end + timedelta(days=1)).isoformat()
    when = f"order_created_at >= toDateTime('{a} 00:00:00', 'Asia/Kolkata') AND order_created_at < toDateTime('{b} 00:00:00', 'Asia/Kolkata')"
    return _collect(_run([
        f"""SELECT toDate(toTimeZone(order_created_at, 'Asia/Kolkata')) AS d, toHour(toTimeZone(order_created_at, 'Asia/Kolkata')) AS h,
  sum({_EXCHANGE_GROSS}) AS sales, count() AS orders, {_by_group("o", "lt_channel")}, countIf(is_new_customer = 1) AS new,
  countIf(is_cod = 1) AS cod, sumIf(coalesce(total_discounts, 0), NOT startsWith(order_name, 'Ex-')) / 1.18 AS disc FROM serve.commerce_orders
  WHERE brand_id = {brand} AND ifNull(is_test, 0) = 0 AND {when} GROUP BY d, h""",
        f"""SELECT toDate(toTimeZone(session_start, 'Asia/Kolkata')) AS d, toHour(toTimeZone(session_start, 'Asia/Kolkata')) AS h,
  count() AS visits, countIf(reached_add_to_cart = 1) AS carts, {_by_group("v", "channel")},
  countIf(reached_product_view = 1) AS views, countIf(reached_checkout = 1) AS checkouts FROM serve.fct_web_session
  WHERE brand_id = {brand} AND {when.replace("order_created_at", "session_start")} GROUP BY d, h""",
        *_spend_sql(brand, f"report_date >= toDate('{a}') AND report_date < toDate('{b}')"),
        *(f"""SELECT report_date AS d, 0 AS h, sum({col}) AS {name} FROM serve.{table}
  WHERE brand_id = {brand} AND report_date >= toDate('{a}') AND report_date < toDate('{b}') GROUP BY d"""
          for name, table, col in (("m_day", "meta_ads_daily", "meta_spend"), ("g_day", "google_ads_daily", "google_spend"))),
    ], _rows(rows)))


def live_gross(brand: int, day: date, rows: Rows | None = None) -> float:
    """One day's gross from the live tables: the other side of ``check``."""
    from seleric_swarm.services.bots import hot_attribution as ha

    r = _rows(rows)(f"""SELECT sum({ha._LIVE_GROSS.format(alias="")}) AS sales FROM serve.live_orders
  WHERE {ha._BASE_FILTER.format(brand=brand, day=day.isoformat())}""")
    return float((r[0] if r else {}).get("sales") or 0)


def _first(series: dict[tuple[date, int], float]) -> str | None:
    days = [d for (d, _), v in series.items() if v]
    return min(days).isoformat() if days else None


def assemble(today: Hourly, history: Hourly, *, now: datetime, start: date, margin: float | None,
             meta_live: float | None, yesterday_live: float | None) -> dict[str, Any]:
    """The payload: per day, 24 hours of [gross sales, orders, visits, add-to-carts, spend], newest day first."""
    day, h = now.date(), now.hour
    if meta_live is not None:  # Meta's latest spend reaches its hourly table later; what is missing is this hour's
        seen = sum(v for (d, _), v in today["meta"].items() if d == day)
        extra = max(0.0, meta_live - seen)
        today["spend"][(day, h)] = today["spend"].get((day, h), 0.0) + extra
        today["meta"][(day, h)] = today["meta"].get((day, h), 0.0) + extra

    def hours(src: Hourly, d: date, names: tuple[str, ...] = COUNTS) -> list[list[float]]:
        return [[round(src.get(m, {}).get((d, x), 0.0), 2) for m in names] for x in range(24)]

    past = [day - timedelta(days=k) for k in range(1, (day - start).days + 1)]
    if not any(v for (d, _), v in history["orders"].items() if d in past):
        raise LookupError("no earlier day in the history tables yet")
    net = sum(v for (d, _), v in today["net"].items() if d == day)
    spend = sum(v for (d, _), v in today["spend"].items() if d == day)
    once = [{"id": "ads_share", "label": "Ads share of sales", "unit": "percent", "value": spend / net if net else None},
            {"id": "profit", "label": "Est. profit after ads", "unit": "money",
             "value": margin * net - spend if margin is not None else None}]
    y = day - timedelta(days=1)
    y_hist = sum(v for (d, _), v in history["sales"].items() if d == y)
    return {
        "scope": "Shopify",
        "as_of": now.isoformat(timespec="minutes"),
        "hour": h, "minute": now.minute,
        "counts": list(COUNTS),
        "today": {"day": day.isoformat(), "hours": hours(today, day)},
        "history": [{"day": d.isoformat(), "hours": hours(history, d)} for d in past],
        # where each source's history begins: a step is drawn only from here on
        "starts": {"sales": _first(history["orders"]), "visits": _first(history["visits"]), "spend": _first(history["spend"])},
        # the paid-or-demand split for today and the baseline weeks only (the same weekdays, yesterday, last week)
        "sources": {"counts": list(SOURCES), "today": {"day": day.isoformat(), "hours": hours(today, day, SOURCES)},
                    "history": [{"day": d.isoformat(), "hours": hours(history, d, SOURCES)} for d in past[:BASELINE_DAYS]]},
        "detail": {"counts": list(DETAIL), "today": {"day": day.isoformat(), "hours": hours(today, day, DETAIL)},
                   "history": [{"day": d.isoformat(), "hours": hours(history, d, DETAIL)} for d in past[:BASELINE_DAYS]]},
        # days a platform's hourly table missed (against its daily table): their ad figures set no usual or range
        "ad_gaps": {plat: [d.isoformat() for d in past[:BASELINE_DAYS] if (whole := history[daily].get((d, 0), 0.0)) > 0
                           and sum(history[hourly].get((d, x), 0.0) for x in range(24)) < GAP * whole]
                    for plat, hourly, daily in (("meta", "meta", "m_day"), ("google", "google", "g_day"))},
        "margin": margin,
        "today_only": [t for t in once if t["value"] is not None],
        "check": None if yesterday_live is None else {
            "day": y.isoformat(), "history": round(y_hist, 2), "live": round(yesterday_live, 2),
            "agrees": abs(y_hist - yesterday_live) < 1},
    }


def hot_inputs(brand: int, today: date) -> tuple[float | None, float | None]:
    """The hot store's margin rate and today's Meta live spend (the Live data page's own figures)."""
    from seleric_swarm.services.bots.hot_store import read_hot

    try:
        hot = read_hot(str(brand), today=today)
    except Exception:  # only est. profit, ads share and Meta's top-up need it; the comparisons stand
        return None, None
    margin = (hot.get("rates") or {}).get("margin")
    spend = hot.get("ad_spend") or {}
    live = spend.get("spend") if hot.get("day") == today.isoformat() else None
    return (float(margin) if margin is not None else None, float(live) if live is not None else None)


_TODAY_S, _HISTORY_S = 60.0, 600.0  # live tables refresh about every 30 s; past days barely move
_cache: dict[Any, tuple[float, Any]] = {}
_lock = asyncio.Lock()


async def cached(days: int = BASELINE_DAYS) -> dict[str, Any]:
    from seleric_swarm.exploration.space import default_brand_id

    span = max(days if days in RANGES else BASELINE_DAYS, BASELINE_DAYS)
    async with _lock:
        hit = _cache.get(("live", span))
        if hit and time.monotonic() - hit[0] < _TODAY_S:
            return hit[1]
        brand, now = int(default_brand_id()), datetime.now(IST)
        start, y = now.date() - timedelta(days=span), now.date() - timedelta(days=1)
        key = ("history", start)
        if not (_cache.get(key) and time.monotonic() - _cache[key][0] < _HISTORY_S):
            _cache[key] = (time.monotonic(), await asyncio.to_thread(fetch_history, brand, start, y))
        history = _cache[key][1]
        today = await asyncio.to_thread(fetch_today, brand, now.date())
        margin, meta_live = await asyncio.to_thread(hot_inputs, brand, now.date())
        try:
            y_live = await asyncio.to_thread(live_gross, brand, y)
        except RuntimeError:
            y_live = None
        result = assemble(today, {m: dict(s) for m, s in history.items()}, now=now, start=start, margin=margin,
                          meta_live=meta_live, yesterday_live=y_live)
        _cache[("live", span)] = (time.monotonic(), result)
        return result
