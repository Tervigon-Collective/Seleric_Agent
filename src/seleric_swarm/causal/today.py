"""Today only (Marketing > Profit drivers): where today's sales stand against today's forecast, the exact chain behind
the gap, and where today's money, visits and orders came from.

Every figure shown is today's. Two inputs come from elsewhere, and the page names both:
* the day forecast: the shared ``bots.day_forecast`` row the Today page shows, read from the hot store;
* the shape of a day: how much of a usual day's sales and visits are in by this minute, and the add-to-cart and
  cart-to-order rates by this minute, from the last four same weekdays (the share the Campaign Pilot paces by,
  ``plan.hour_share``; its rupee target is on orders placed incl. GST). Expected sales by now = today's forecast, on
  this page's gross basis, x that share.
Profit is modelled the house way (``plan.campaign_rows``): margin x gross x (1 - return rate) - ad spend.

``drivers`` is today's causal graph in numbers. Gross sales = visits x product-view rate x add-to-cart rate x
cart-to-order rate x order value, so the gap to expected splits exactly over those five (a log-mean split),
and the visits share splits exactly over Meta, Google and unpaid visits, which add up to all visits. The graph's
baseline is a usual same weekday by now, unscaled; the forecast's pace sits beside it (gap to the forecast = gap to
a usual weekday + what the forecast took off or added). Ad delivery (spend, cost per 1,000 impressions, click rate) and the order mix
(new customers, cash on delivery, discounts) are compared with the usual weekday but get no rupee share: how much
they move sales is not measured. Checkout is no step: some orders arrive without a tracked
checkout session, so carts -> checkouts -> orders would show two large shares that cancel. Profit's gap splits exactly into the sales side (margin x keep) and the spend side.
"""

from __future__ import annotations

import asyncio
import math
from datetime import date
from typing import Any

from seleric_swarm.causal import live
from seleric_swarm.services.bots import plan

GROUPS = ("meta", "google", "unpaid")
FUNNEL = ("visits", "view_rate", "cart_rate", "order_rate", "order_value")
MIN_ORDERS = 5  # the fewest orders a side needs before a gap is split into steps


def _lm(a: float, b: float) -> float:
    """Logarithmic mean: the weight that makes a log split add up exactly."""
    return a if math.isclose(a, b) else (a - b) / (math.log(a) - math.log(b))


def split(base: list[float], now: list[float]) -> list[float]:
    """prod(now) - prod(base) as exact shares, one a factor; every factor > 0."""
    w = _lm(math.prod(now), math.prod(base))
    return [w * math.log(n / b) for b, n in zip(base, now)]


def group(channel: str | None) -> str | None:
    """``live._GROUP`` for the hot store's channel rows: who paid for the last click; exchanges are in no group."""
    c = channel or ""
    if c.startswith(("ig_", "fb_", "meta")) or c in ("audience_network", "messenger"):
        return "meta"
    if c.startswith("google_") and c != "google_free_listing":
        return "google"
    return None if c == "exchange_replacement" else "unpaid"


def _by_now(hours: list[list[float]], h: int, frac: float, i: int) -> float:
    return sum(r[i] for r in hours[:h]) + (hours[h][i] * frac if h < 24 else 0.0)


def _f(v: Any) -> float | None:
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _after_discounts(base: dict[str, Any]) -> dict[str, Any]:
    """Sales on the day forecast's own basis: gross after discounts (ex-tax), before returns. ``live`` counts gross before
    discounts (the Live data page's figure); its discounts are in the detail block. Over the 28 days to 20 Dec 2026 this
    came within 1.5% of the forecast's ``net_sales + returns_closed`` on the median day."""
    det = base.get("detail") or {}
    if "disc" not in (det.get("counts") or []):
        return base
    i = det["counts"].index("disc")
    off = {d["day"]: d["hours"] for d in [det["today"], *(det.get("history") or [])]}

    def less(day: str, hours: list[list[float]]) -> list[list[float]]:
        return [[r[0] - (off[day][x][i] if day in off else 0.0), *r[1:]] for x, r in enumerate(hours)]

    return {**base, "today": {**base["today"], "hours": less(base["today"]["day"], base["today"]["hours"])},
            "history": [{**d, "hours": less(d["day"], d["hours"])} for d in base["history"]]}


def build(base: dict[str, Any], hot: dict[str, Any]) -> dict[str, Any]:
    """``base`` is ``live.cached``'s payload (today and earlier days hour by hour), ``hot`` the hot store snapshot.
    Sales are on the forecast's basis throughout: gross after discounts, before returns; net = gross less expected returns."""
    base = _after_discounts(base)
    h, frac = int(base["hour"]), base["minute"] / 60
    day = date.fromisoformat(base["today"]["day"])
    th = base["today"]["hours"]
    hist = {d["day"]: d["hours"] for d in base["history"]}
    same4 = [d for d in plan.windows(day)["same_weekday_4"] if d in hist and sum(r[0] for r in hist[d]) > 0]

    fc = hot.get("forecast") or {}
    rr, margin = _f(fc.get("return_rate")), _f(fc.get("margin"))
    keep = 1 - rr if rr is not None and rr < 1 else None
    gross_fc = _f(fc.get("sales_before_returns"))
    forecast = None if gross_fc is None else {
        "gross": gross_fc, "net": _f(fc.get("p50")), "return_rate": rr, "margin": margin,
        # the Chronos band is net: Low/High gross up by the same keep rate, as the forecast meter does
        "low": _f(fc.get("p10")) / keep if keep and fc.get("p10") is not None else None,
        "high": _f(fc.get("p90")) / keep if keep and fc.get("p90") is not None else None,
        "engine": fc.get("engine"), "computed_at": fc.get("computed_at"),
    }

    sales, orders = sum(r[0] for r in th), sum(r[1] for r in th)
    visits, carts = sum(r[2] for r in th), sum(r[3] for r in th)
    meta = _f((hot.get("ad_spend") or {}).get("spend"))
    google = _f((hot.get("google_ad_spend") or {}).get("spend"))
    spend = _f(hot.get("total_ad_spend"))
    if spend is None:  # no hot store: the hourly ad tables
        spend = sum(r[4] for r in th)

    expected = None
    if len(same4) >= 2:
        ser = {i: {(d, x): hist[d][x][i] for d in same4 for x in range(24)} for i in (0, 2)}
        whole = {i: [plan.hour_share(ser[i], same4, x) for x in range(25)] for i in (0, 2)}
        share = {i: (None if None in (whole[i][h], whole[i][min(h + 1, 24)])
                     else whole[i][h] + (whole[i][min(h + 1, 24)] - whole[i][h]) * frac) for i in (0, 2)}
        now = {i: sum(_by_now(hist[d], h, frac, i) for d in same4) for i in (0, 1, 2, 3)}
        if share[0] and share[2] and gross_fc and all(now.values()):
            # the usual weekday's funnel by now, every count scaled by one factor to today's forecast level, so its
            # rates and order value stay the usual ones and only the volume (visits) carries the forecast
            e_sales = gross_fc * share[0]
            k = e_sales / now[0]
            expected = {
                "sales": e_sales, "visits": now[2] * k, "carts": now[3] * k, "orders": now[1] * k,
                "share_sales": share[0], "share_visits": share[2], "days": same4,
                "hours": [gross_fc * ((whole[0][x + 1] or 0) - (whole[0][x] or 0)) for x in range(24)],
            }

    src = base.get("sources") or {}
    names = src.get("counts") or []
    tot = {k: sum(r[i] for r in (src.get("today") or {}).get("hours", [])) for i, k in enumerate(names)}
    credited = {g: 0.0 for g in GROUPS}
    for row in hot.get("channels") or []:
        g = group(row.get("lt_channel"))
        if g:
            credited[g] += _f(row.get("net_sales")) or 0.0
    sources = {g: {"visits": tot.get(f"v_{g}"), "orders": tot.get(f"o_{g}"), "sales": credited[g],
                   "spend": meta if g == "meta" else google if g == "google" else None} for g in GROUPS}

    attr = {str(r.get("lt_campaign_id")): r for r in hot.get("attr_campaigns") or []}
    campaigns = []
    for c in hot.get("meta_campaigns") or []:
        a = attr.pop(str(c.get("campaign_id")), {})
        campaigns.append({"name": c.get("name"), "platform": "meta", "spend": _f(c.get("spend")) or 0.0,
                          "orders": int(a.get("orders") or 0), "sales": _f(a.get("net_sales")) or 0.0})
    for cid, a in attr.items():  # credited orders with no Meta spend row: Google campaigns and orders with no campaign
        campaigns.append({"name": a.get("lt_campaign_name") or "(no campaign)", "platform": None if cid == "__none__" else "other",
                          "spend": None, "orders": int(a.get("orders") or 0), "sales": _f(a.get("net_sales")) or 0.0})
    campaigns.sort(key=lambda c: (c["spend"] is None, -(c["spend"] or 0), -c["sales"]))

    graph = drivers(base, same4, {"meta": meta, "google": google, "total": _f(hot.get("total_ad_spend"))}, margin, keep)
    if graph:  # one unpaid figure page-wide: all visits less the two ad platforms'
        sources["unpaid"]["visits"] = graph["nodes"]["unpaid_visits"]["today"]
    est_net = sales * keep if keep is not None else None
    contribution = margin * est_net if margin is not None and est_net is not None else None
    return {
        "scope": "Shopify", "as_of": base["as_of"], "day": day.isoformat(), "hour": h, "minute": base["minute"],
        "today": {"sales": sales, "orders": orders, "visits": visits, "carts": carts, "spend": spend,
                  "meta_spend": meta, "google_spend": google},
        "hours": [[r[0], r[1], r[2]] for r in th],
        "forecast": forecast,
        "expected": expected,
        # the Campaign Pilot's reforecast (so far / share); before a quarter of a usual day is in, one big order swings it
        "day_end": sales / expected["share_sales"] if expected and expected["share_sales"] >= 0.25 else None,
        "profit": {"margin": margin, "return_rate": rr, "est_net": est_net, "contribution": contribution,
                   "spend": spend, "profit": contribution - spend if contribution is not None else None},
        "sources": sources,
        "drivers": graph,
        "campaigns": campaigns,
        "hot": {"refreshed_at": hot.get("refreshed_at"), "stale": bool(hot.get("stale")), "provisional": bool(hot.get("provisional"))},
    }


def _tables(base: dict[str, Any]) -> dict[str, tuple[int, list[list[float]], dict[str, list[list[float]]]]]:
    """metric -> (its column, today's hours, each earlier day's hours) over the counts, sources and detail blocks."""
    out = {}
    blocks = [{"counts": base.get("counts") or list(live.COUNTS), "today": base["today"], "history": base["history"]},
              base.get("sources") or {}, base.get("detail") or {}]
    for b in blocks:
        hist = {d["day"]: d["hours"] for d in b.get("history") or []}
        for i, m in enumerate(b.get("counts") or []):
            out[m] = (i, b["today"]["hours"], hist)
    return out


def drivers(base: dict[str, Any], same4: list[str], hot_spend: dict[str, float | None],
            margin: float | None, keep: float | None) -> dict[str, Any] | None:
    """Every node of today's graph: today, a usual same weekday by now, the range of earlier days, the exact ₹ share.

    Usual = the mean of the four same weekdays (the same weekdays the Campaign Pilot paces by), unscaled: the forecast's own view of today
    is set beside it, not folded in, so a source below its usual stays below. Ranges: volumes and spend over the last
    eight same weekdays (a weekday has its own level); rates over the middle 90% of every earlier day in the payload. Ad delivery is
    compared over the complete hours before the latest one each ad table has today, as the latest hour is still arriving.
    """
    t = _tables(base)
    need = ("sales", "orders", "visits", "carts", "spend", "v_meta", "v_google", "meta", "google", *live.DETAIL)
    if len(same4) < 2 or any(m not in t for m in need) or any(d not in t[m][2] for m in need for d in same4):
        return None
    h, frac = int(base["hour"]), base["minute"] / 60
    day = date.fromisoformat(base["today"]["day"])
    earlier = sorted((d for d in t["m_imp"][2] if all(d in t[m][2] for m in need)), reverse=True)
    same8 = [d for d in earlier if date.fromisoformat(d).weekday() == day.weekday()][:8]
    today_rows = {m: t[m][1] for m in need}

    def at(m: str, d: str | None, upto: int | None = None) -> float:
        i, today, hist = t[m]
        rows = today if d is None else hist[d]
        if upto is not None:  # whole hours only
            return sum(r[i] for r in rows[:upto])
        return sum(r[i] for r in rows) if d is None else _by_now(rows, h, frac, i)

    def last_hour(*ms: str) -> int:  # hours before the latest one an ad table has today
        seen = [x for x in range(24) if any(today_rows[m][x][t[m][0]] for m in ms)]
        return max(seen) if seen else h

    hm, hg = last_hour("m_imp", "m_spend"), last_hour("g_imp", "google")
    gaps = {g: frozenset((base.get("ad_gaps") or {}).get(g, ())) for g in ("meta", "google")}
    nodes: dict[str, dict[str, Any]] = {}

    def node(id_: str, today: float | None, usual: float | None, rng: list[float], scope: str, **more: Any) -> None:
        r = sorted(rng)
        if scope == "day" and len(r) >= 20:  # the middle 90% of earlier days: a day the ad tables missed can't set the range
            r = r[math.floor(0.05 * (len(r) - 1)):math.ceil(0.95 * (len(r) - 1)) + 1]
        nodes[id_] = {"today": today, "usual": usual, "lo": r[0] if r else None, "hi": r[-1] if r else None,
                      "scope": scope, "effect": None, **more}

    def count(id_: str, m: str, today: float | None = None, upto: int | None = None, skip: frozenset[str] = frozenset()) -> None:
        s4 = [d for d in same4 if d not in skip] or same4
        node(id_, at(m, None, upto) if today is None else today, sum(at(m, d, upto) for d in s4) / len(s4),
             [at(m, d, upto) for d in same8 if d not in skip], "weekday", **({"through": upto} if upto is not None else {}))

    def rate(id_: str, num: str, den: str, scale: float = 1.0, upto: int | None = None, skip: frozenset[str] = frozenset()) -> None:
        s4 = [d for d in same4 if d not in skip] or same4
        tn, td = at(num, None, upto), at(den, None, upto)
        un, ud = sum(at(num, d, upto) for d in s4), sum(at(den, d, upto) for d in s4)
        rng = [at(num, d, upto) / at(den, d, upto) * scale for d in earlier if d not in skip and at(den, d, upto)]
        node(id_, tn / td * scale if td else None, un / ud * scale if ud else None, rng, "day",
             **({"through": upto} if upto is not None else {}))

    count("meta_spend", "meta", today=hot_spend["meta"], skip=gaps["meta"])  # Meta's live figure, topped up past its hourly table
    count("google_spend", "google", upto=hg, skip=gaps["google"])
    rate("meta_cpm", "m_spend", "m_imp", 1000, upto=hm, skip=gaps["meta"]); rate("meta_ctr", "m_clk", "m_imp", upto=hm, skip=gaps["meta"])
    rate("google_cpm", "google", "g_imp", 1000, upto=hg, skip=gaps["google"]); rate("google_ctr", "g_clk", "g_imp", upto=hg, skip=gaps["google"])
    nodes["meta_cpm"]["imps"] = at("m_imp", None, hm); nodes["meta_ctr"]["clicks"] = at("m_clk", None, hm)
    nodes["google_cpm"]["imps"] = at("g_imp", None, hg); nodes["google_ctr"]["clicks"] = at("g_clk", None, hg)
    for g in ("meta", "google"):
        count(f"{g}_visits", f"v_{g}")
    count("visits", "visits"); count("sales", "sales"); count("orders", "orders")
    unpaid = lambda d: at("visits", d) - at("v_meta", d) - at("v_google", d)  # noqa: E731 - all visits less ad clicks
    node("unpaid_visits", unpaid(None), sum(unpaid(d) for d in same4) / len(same4), [unpaid(d) for d in same8], "weekday")
    rate("view_rate", "views", "visits"); rate("cart_rate", "carts", "views")
    rate("order_rate", "orders", "carts"); rate("order_value", "sales", "orders")
    rate("new_share", "new", "orders"); rate("cod_share", "cod", "orders"); rate("discount_rate", "disc", "sales")

    note, steps = None, None
    now_f = [nodes[f]["today"] for f in FUNNEL]
    base_f = [nodes[f]["usual"] for f in FUNNEL]
    if min(nodes["orders"]["today"], nodes["orders"]["usual"]) < MIN_ORDERS:
        note = f"Too few orders yet today (a side needs {MIN_ORDERS}) to split the gap fairly."
    elif any(v is None or v <= 0 for v in (*now_f, *base_f)):
        note = "Part of today's funnel hasn't arrived yet (no product views or add-to-carts), so the gap isn't split."
    else:
        eff = split(base_f, now_f)
        steps = [{"id": f, "effect": e} for f, e in zip(FUNNEL, eff)]
        for f, e in zip(FUNNEL, eff):
            nodes[f]["effect"] = e
        # visits add up, so their share splits by each source's change, on the same log-mean weight
        w = _lm(nodes["sales"]["today"], nodes["sales"]["usual"]) / _lm(nodes["visits"]["today"], nodes["visits"]["usual"])
        for g in GROUPS:
            x = nodes[f"{g}_visits"]
            x["effect"] = w * (x["today"] - x["usual"])
        nodes["sales"]["effect"] = nodes["sales"]["today"] - nodes["sales"]["usual"]
    # all of today's spend against the usual: Meta by now, Google over the hours its table has, plus its latest hour as is
    g_late = at("google", None) - at("google", None, hg)
    spend_today = hot_spend["total"] if hot_spend["total"] is not None else at("spend", None)
    spend_usual = nodes["meta_spend"]["usual"] + nodes["google_spend"]["usual"] + g_late
    node("spend", spend_today, spend_usual, [], "weekday")
    if margin is not None and keep is not None:
        mk, s0, s1 = margin * keep, nodes["sales"]["usual"], nodes["sales"]["today"]
        node("contribution", mk * s1, mk * s0, [], "weekday", effect=mk * (s1 - s0))
        nodes["spend"]["effect"] = -(spend_today - spend_usual)
        node("profit", mk * s1 - spend_today, mk * s0 - spend_usual, [], "weekday",
             effect=mk * (s1 - s0) - (spend_today - spend_usual))
    return {"note": note, "steps": steps, "nodes": nodes, "weekdays": len(same8), "days": len(earlier),
            "ad_hours": {"meta": hm, "google": hg}}


async def snapshot() -> dict[str, Any]:
    from seleric_swarm.exploration.space import default_brand_id
    from seleric_swarm.services.bots.hot_store import read_hot

    base = await live.cached(live.BASELINE_DAYS)
    try:
        hot = await asyncio.to_thread(read_hot, str(int(default_brand_id())), today=date.fromisoformat(base["today"]["day"]))
    except Exception:  # no hot store: today's sales still stand; forecast, spend split and campaigns go blank
        hot = {}
    return build(base, hot)
