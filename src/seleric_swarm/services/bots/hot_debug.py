"""Realtime stream reconcile for the Live data page (bots only).

Joins Meta live spend, Cube/Shopify orders, and Tier A attribution so ops can
see campaign gaps and the true unattributed-to-campaign bucket.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from seleric_swarm.services.bots import hot_store

IST = ZoneInfo("Asia/Kolkata")
NONE_CAMPAIGN = "__none__"


def _f(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _key(name: str | None) -> str:
    return "".join(c for c in (name or "").casefold() if c.isalnum())


def _order_bucket(o: dict[str, Any]) -> tuple[str, str]:
    """Label for orders without a campaign_name — never lump Google into '(unattributed)'."""
    camp = str(o.get("campaign_name") or "").strip()
    if camp:
        return camp, _key(camp)
    platform = str(o.get("platform") or "").strip().casefold()
    channel = str(o.get("channel") or "").strip()
    if platform in ("unattributed", "") and channel in ("unattributed", ""):
        return "(unattributed — no traffic source)", "unattributed"
    if platform == "google" or channel.startswith("google"):
        label = f"Google · {channel or platform} (no campaign id)"
        return label, _key(label)
    if platform:
        label = f"{platform} · {channel or 'unknown'} (no campaign id)"
        return label, _key(label)
    return "(unattributed — no traffic source)", "unattributed"


def _funnel_stream(funnel: dict[str, Any] | None) -> dict[str, Any]:
    f = funnel or {}
    sessions = _f(f.get("sessions"))
    return {
        "ok": sessions > 0 or bool(f.get("as_of")),
        "sessions": sessions,
        "atc_sessions": _f(f.get("atc_sessions")),
        "checkout_sessions": _f(f.get("checkout_sessions")),
        "converted_sessions": _f(f.get("converted_sessions")),
        "purchases": _f(f.get("purchases")),
        "atc_rate": f.get("atc_rate"),
        "checkout_rate": f.get("checkout_rate"),
        "conversion_rate": f.get("conversion_rate"),
        "as_of": f.get("as_of"),
        "data_source": f.get("data_source"),
        "source": f.get("source") or "serve.live_funnel_hourly",
    }


def reconcile(
    brand_id: str | int = "20",
    *,
    today: date | None = None,
    window: str | None = None,
    since: str | None = None,
    until: str | None = None,
) -> dict[str, Any]:
    from seleric_swarm.services.bots import hot_attribution

    bounds = hot_attribution.parse_window(window=window, since=since, until=until)
    if bounds is not None:
        return _reconcile_window(brand_id, bounds[0], bounds[1], label=window or "custom")

    day = (today or datetime.now(IST).date()).isoformat()
    hot = hot_store.read_hot(brand_id, today=date.fromisoformat(day))

    try:
        with hot_store.open_brand(brand_id, write=True) as conn:
            hot_store._migrate(conn)  # noqa: SLF001
    except Exception:
        pass
    with hot_store.open_brand(brand_id, write=False) as conn:
        try:
            orders = [dict(r) for r in conn.execute(
                "SELECT * FROM shopify_orders WHERE day = ? ORDER BY total_sales DESC", (day,))]
        except Exception:
            orders = []
        try:
            cube_camps = [dict(r) for r in conn.execute(
                "SELECT * FROM cube_campaign_day WHERE day = ? ORDER BY net_sales DESC", (day,))]
        except Exception:
            cube_camps = []

    meta = list(hot.get("meta_campaigns") or [])
    attr = list(hot.get("attr_campaigns") or [])
    channels = list(hot.get("channels") or [])
    sales = hot.get("sales") or {}
    spend = hot.get("ad_spend") or {}
    google_spend = hot.get("google_ad_spend") or {}

    by: dict[str, dict[str, Any]] = {}

    def row_for(name: str, *, campaign_id: str | None = None, key: str | None = None) -> dict[str, Any]:
        k = key or _key(name) or _key(campaign_id) or "unknown"
        if k not in by:
            by[k] = {
                "key": k,
                "name": name or campaign_id or "unknown",
                "campaign_id": campaign_id,
                "meta_spend": 0.0,
                "cube_spend": 0.0,
                "attr_sales": 0.0,
                "cube_sales": 0.0,
                "order_sales": 0.0,
                "orders": 0,
                "order_names": [],
                "sources": set(),
            }
        r = by[k]
        if name and (not r["name"] or r["name"] == "unknown"):
            r["name"] = name
        if campaign_id and not r["campaign_id"]:
            r["campaign_id"] = campaign_id
        return r

    for c in meta:
        r = row_for(str(c.get("name") or ""), campaign_id=str(c.get("campaign_id") or "") or None)
        r["meta_spend"] += _f(c.get("spend"))
        r["sources"].add("meta_live")

    for c in cube_camps:
        r = row_for(str(c.get("campaign_name") or ""))
        r["cube_spend"] += _f(c.get("ad_spend"))
        r["cube_sales"] += _f(c.get("net_sales"))
        r["orders"] += int(_f(c.get("orders")))
        r["sources"].add(str(c.get("source") or "cube_ad_pnl"))

    no_campaign_attr = 0.0
    no_campaign_orders = 0
    for c in attr:
        cid = str(c.get("lt_campaign_id") or "")
        name = str(c.get("lt_campaign_name") or cid or "")
        if cid in ("", NONE_CAMPAIGN) or name in ("(no campaign)",):
            no_campaign_attr += _f(c.get("net_sales"))
            no_campaign_orders += int(_f(c.get("orders")))
            r = row_for("(no campaign — live Tier A)", campaign_id=NONE_CAMPAIGN, key="nocampaignlive")
        else:
            r = row_for(name, campaign_id=cid or None)
        r["attr_sales"] += _f(c.get("net_sales"))
        r["orders"] += int(_f(c.get("orders")))
        r["sources"].add("live_attribution")

    true_unattr_orders = 0.0
    channel_no_campaign_orders = 0.0
    for o in orders:
        label, key = _order_bucket(o)
        r = row_for(label, key=key)
        sales_o = _f(o.get("total_sales"))
        r["order_sales"] += sales_o
        r["order_names"].append(str(o.get("order_name")))
        r["sources"].add(str(o.get("source") or "cube_commerce"))
        if key == "unattributed":
            true_unattr_orders += sales_o
        elif not o.get("campaign_name"):
            channel_no_campaign_orders += sales_o

    campaigns: list[dict[str, Any]] = []
    for r in by.values():
        meta_s, cube_s = r["meta_spend"], r["cube_spend"]
        attr_s, cube_sales, order_s = r["attr_sales"], r["cube_sales"], r["order_sales"]
        sales_ref = attr_s or cube_sales or order_s
        flags: list[str] = []
        if meta_s > 0 and sales_ref <= 0:
            flags.append("meta_only")
        if sales_ref > 0 and meta_s <= 0 and cube_s <= 0 and r["key"] not in ("unattributed", "nocampaignlive") and not r["name"].startswith("Google"):
            flags.append("sales_no_spend")
        if meta_s > 0 and cube_s > 0 and abs(meta_s - cube_s) / max(meta_s, cube_s) > 0.15:
            flags.append("spend_mismatch")
        if r["key"] == "unattributed":
            flags.append("true_unattributed")
        if r["key"] == "nocampaignlive":
            flags.append("live_no_campaign_id")
        if "no campaign id" in r["name"]:
            flags.append("channel_only")
        campaigns.append({
            "key": r["key"],
            "name": r["name"],
            "campaign_id": r["campaign_id"],
            "meta_spend": meta_s,
            "cube_spend": cube_s,
            "spend_delta": meta_s - cube_s,
            "attr_sales": attr_s,
            "cube_sales": cube_sales,
            "order_sales": order_s,
            "sales_delta_attr_vs_orders": attr_s - order_s if (attr_s or order_s) else 0.0,
            "roas_meta": (sales_ref / meta_s) if meta_s > 0 and sales_ref else None,
            "orders": r["orders"] or len(r["order_names"]),
            "order_names": r["order_names"][:20],
            "sources": sorted(r["sources"]),
            "flags": flags,
        })
    campaigns.sort(key=lambda c: (-(c["meta_spend"] or 0), -(c["attr_sales"] or c["cube_sales"] or c["order_sales"] or 0)))

    order_total = sum(_f(o.get("total_sales")) for o in orders)
    attr_named = sum(_f(c.get("net_sales")) for c in attr if str(c.get("lt_campaign_id") or "") not in ("", NONE_CAMPAIGN))
    attr_total = attr_named + no_campaign_attr
    meta_total = _f(spend.get("spend")) or sum(_f(c.get("spend")) for c in meta)
    google_total = _f(google_spend.get("spend"))
    ad_spend_total = meta_total + google_total

    streams = {
        "meta_live": {
            "ok": bool(meta) or spend.get("spend") is not None,
            "as_of": spend.get("as_of"),
            "account_spend": spend.get("spend"),
            "campaigns": len(meta),
            "source": spend.get("source") or "meta_live",
        },
        "google_live": {
            "ok": google_spend.get("spend") is not None,
            "as_of": google_spend.get("as_of"),
            "account_spend": google_spend.get("spend"),
            "campaigns": int(google_spend.get("campaigns") or 0),
            "source": google_spend.get("source") or "serve.google_ads_hourly",
        },
        "shopify_orders": {
            "ok": bool(orders),
            "as_of": (orders[0].get("as_of") if orders else None),
            "orders": len(orders),
            "total_sales": order_total,
            "source": (orders[0].get("source") if orders else None) or "cube_commerce",
            "note": (
                "Gross Sales from Shopify webhook (live_orders: total_price − tax + discounts). "
                "Includes payment_pending and exchange replacements — no commerce_orders lag."
            ),
        },
        "attribution": {
            "ok": bool(attr) or bool(channels),
            "campaigns": len([c for c in attr if str(c.get("lt_campaign_id") or "") not in ("", NONE_CAMPAIGN)]),
            "net_sales": attr_named,
            "no_campaign_sales": no_campaign_attr,
            "no_campaign_orders": no_campaign_orders,
            "source": (sales.get("source") if sales else None) or "live_attribution",
            "engine": hot.get("attribution_engine"),
            "as_of": sales.get("as_of"),
        },
        "bot_pack": hot.get("bot_pack"),
        "live_funnel": _funnel_stream(hot.get("funnel")),
    }

    # Prefer dashboard Gross Sales for day headline (sales_day.gross after refresh).
    day_gross = _f(sales.get("gross")) or order_total
    day_net = _f(sales.get("net_sales"))
    funnel = hot.get("funnel") or {}

    return {
        "brand_id": str(brand_id),
        "day": day,
        "refreshed_at": hot.get("refreshed_at"),
        "stale": hot.get("stale"),
        "errors": hot.get("errors") or {},
        "funnel": {
            "sessions": _f(funnel.get("sessions")),
            "pdp_sessions": _f(funnel.get("pdp_sessions")),
            "atc_sessions": _f(funnel.get("atc_sessions")),
            "checkout_sessions": _f(funnel.get("checkout_sessions")),
            "converted_sessions": _f(funnel.get("converted_sessions")),
            "purchases": _f(funnel.get("purchases")),
            "sessionless_purchases": _f(funnel.get("sessionless_purchases")),
            "revenue": _f(funnel.get("revenue")),
            "atc_rate": funnel.get("atc_rate"),
            "checkout_rate": funnel.get("checkout_rate"),
            "conversion_rate": funnel.get("conversion_rate"),
            "purchase_cvr": funnel.get("purchase_cvr"),
            "as_of": funnel.get("as_of"),
            "data_source": funnel.get("data_source"),
            "source": funnel.get("source") or "serve.live_funnel_hourly",
            "hourly": funnel.get("hourly") or [],
        } if funnel else None,
        "streams": streams,
        "channels": [
            {
                "lt_channel": c.get("lt_channel"),
                "net_sales": _f(c.get("net_sales")),
                "gross_sales": _f(c.get("gross_sales")) if c.get("gross_sales") is not None else _f(c.get("net_sales")),
                "orders": int(_f(c.get("orders"))),
                "as_of": c.get("as_of"),
            }
            for c in channels
        ],
        "attribution_gaps": {
            "live_day_sales": day_gross,
            "live_named_campaign_sales": attr_named,
            "live_no_campaign_id": no_campaign_attr,
            "live_no_campaign_orders": no_campaign_orders,
            "commerce_true_unattributed": true_unattr_orders,
            "commerce_channel_without_campaign": channel_no_campaign_orders,
            "note": (
                "Live day sales = Shopify webhook gross (not commerce batch). "
                "live_no_campaign_id = Tier A last-touch has a channel but no campaign id "
                "(Google Search/organic/exchange often land here). "
                "commerce_true_unattributed = Shopify/Cube platform=unattributed."
            ),
        },
        "totals": {
            "meta_spend": meta_total,
            "google_spend": google_total,
            "ad_spend_total": ad_spend_total,
            "sales_day": day_gross,
            "sales_source": sales.get("source"),
            "order_sales": order_total,
            "attributed_sales": attr_named,
            "unattributed_to_campaign": no_campaign_attr,
            "sales_gap_day_vs_orders": day_gross - order_total,
            "sales_gap_day_vs_attr": day_gross - attr_total,
            "ads_share": (ad_spend_total / day_gross) if day_gross > 0 else None,
            "tier_a_net": day_net,
        },
        "campaigns": campaigns,
        "orders": [
            {
                "order_name": o.get("order_name"),
                "total_sales": _f(o.get("total_sales")),
                "platform": o.get("platform"),
                "channel": o.get("channel"),
                "campaign_name": o.get("campaign_name"),
                "bucket": _order_bucket(o)[0],
                "source": o.get("source"),
                "as_of": o.get("as_of"),
            }
            for o in orders
        ],
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


def _reconcile_window(
    brand_id: str | int,
    since: datetime,
    until: datetime,
    *,
    label: str,
) -> dict[str, Any]:
    """Live snapshot for a sliding/custom window — ClickHouse direct, same response shape as today."""
    from seleric_swarm.services.bots import hot_attribution

    brand = str(brand_id)
    errors: dict[str, str] = {}
    sales: dict[str, Any] = {}
    channels: list[dict[str, Any]] = []
    attr: list[dict[str, Any]] = []
    orders: list[dict[str, Any]] = []
    funnel: dict[str, Any] = {}
    meta_spend: dict[str, Any] = {}
    google_spend: dict[str, Any] = {}

    try:
        sales = hot_attribution.query_today_window(brand, since, until)
    except Exception as exc:
        errors["live_orders"] = f"{type(exc).__name__}: {exc}"[:300]
    try:
        channels = list((hot_attribution.query_breakdown_window(brand, since, until, ["lt_channel"]).get("rows") or []))
    except Exception as exc:
        errors["channels"] = f"{type(exc).__name__}: {exc}"[:300]
    try:
        attr = list((hot_attribution.query_breakdown_window(brand, since, until, ["lt_campaign_id"]).get("rows") or []))
    except Exception as exc:
        errors["attr"] = f"{type(exc).__name__}: {exc}"[:300]
    try:
        orders = list((hot_attribution.query_order_list_window(brand, since, until).get("rows") or []))
    except Exception as exc:
        errors["orders"] = f"{type(exc).__name__}: {exc}"[:300]
    try:
        funnel = hot_attribution.query_funnel_window(brand, since, until)
    except Exception as exc:
        errors["live_funnel"] = f"{type(exc).__name__}: {exc}"[:300]
    try:
        meta_spend = hot_attribution.query_meta_spend_window(brand, since, until)
    except Exception as exc:
        errors["meta_spend"] = f"{type(exc).__name__}: {exc}"[:300]
    try:
        google_spend = hot_attribution.query_google_spend_window(brand, since, until)
    except Exception as exc:
        errors["google_spend"] = f"{type(exc).__name__}: {exc}"[:300]
    meta_camps: list[dict[str, Any]] = []
    try:
        meta_camps = list(
            (hot_attribution.query_meta_campaign_spend_window(brand, since, until).get("rows") or [])
        )
    except Exception as exc:
        errors["meta_campaigns"] = f"{type(exc).__name__}: {exc}"[:300]

    def _attr_gross(c: dict[str, Any]) -> float:
        # Live data page is Gross-first; Tier A net_sales alone looked like a fake attribution gap.
        if c.get("gross_sales") is not None:
            return _f(c.get("gross_sales"))
        return _f(c.get("net_sales"))

    no_campaign_attr = 0.0
    no_campaign_orders = 0
    by: dict[str, dict[str, Any]] = {}

    def row_for(name: str, *, campaign_id: str | None = None, key: str | None = None) -> dict[str, Any]:
        k = key or _key(name) or _key(campaign_id) or "unknown"
        if k not in by:
            by[k] = {
                "key": k, "name": name or campaign_id or "unknown", "campaign_id": campaign_id,
                "meta_spend": 0.0, "cube_spend": 0.0, "attr_sales": 0.0, "cube_sales": 0.0,
                "order_sales": 0.0, "orders": 0, "order_names": [], "sources": set(),
            }
        return by[k]

    for c in meta_camps:
        r = row_for(str(c.get("name") or ""), campaign_id=str(c.get("campaign_id") or "") or None)
        r["meta_spend"] += _f(c.get("spend"))
        r["sources"].add("meta_ads_hourly")

    for c in attr:
        cid = str(c.get("lt_campaign_id") or "")
        name = str(c.get("lt_campaign_name") or cid or "")
        sales_c = _attr_gross(c)
        if cid in ("", NONE_CAMPAIGN) or name in ("(no campaign)",):
            no_campaign_attr += sales_c
            no_campaign_orders += int(_f(c.get("orders")))
            r = row_for("(no campaign — live Tier A)", campaign_id=NONE_CAMPAIGN, key="nocampaignlive")
        else:
            r = row_for(name, campaign_id=cid or None)
        r["attr_sales"] += sales_c
        r["orders"] += int(_f(c.get("orders")))
        r["sources"].add("live_attribution")

    true_unattr = 0.0
    channel_no_camp = 0.0
    for o in orders:
        label_o, key = _order_bucket(o)
        r = row_for(label_o, key=key)
        sales_o = _f(o.get("total_sales"))
        r["order_sales"] += sales_o
        r["order_names"].append(str(o.get("order_name")))
        r["sources"].add("live_orders")
        if key == "unattributed":
            true_unattr += sales_o
        elif not o.get("campaign_name"):
            channel_no_camp += sales_o

    campaigns = []
    for r in by.values():
        meta_s = r["meta_spend"]
        sales_ref = r["attr_sales"] or r["order_sales"]
        campaigns.append({
            "key": r["key"], "name": r["name"], "campaign_id": r["campaign_id"],
            "meta_spend": meta_s, "cube_spend": 0.0, "spend_delta": meta_s,
            "attr_sales": r["attr_sales"], "cube_sales": 0.0, "order_sales": r["order_sales"],
            "sales_delta_attr_vs_orders": r["attr_sales"] - r["order_sales"] if (r["attr_sales"] or r["order_sales"]) else 0.0,
            "roas_meta": (sales_ref / meta_s) if meta_s > 0 and sales_ref else None,
            "orders": r["orders"] or len(r["order_names"]),
            "order_names": r["order_names"][:20],
            "sources": sorted(r["sources"]),
            "flags": (["true_unattributed"] if r["key"] == "unattributed" else [])
            + (["live_no_campaign_id"] if r["key"] == "nocampaignlive" else [])
            + (["meta_only"] if meta_s > 0 and sales_ref <= 0 else []),
        })
    campaigns.sort(key=lambda c: (-(c["meta_spend"] or 0), -(c["attr_sales"] or c["order_sales"] or 0)))

    order_total = sum(_f(o.get("total_sales")) for o in orders)
    attr_named = sum(
        _attr_gross(c) for c in attr if str(c.get("lt_campaign_id") or "") not in ("", NONE_CAMPAIGN)
    )
    day_gross = _f(sales.get("gross")) or order_total
    meta_total = _f(meta_spend.get("spend"))
    google_total = _f(google_spend.get("spend"))
    ad_spend_total = meta_total + google_total
    since_iso = since.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    until_iso = until.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    day = until.astimezone(IST).date().isoformat()
    orders_ok = "orders" not in errors
    attr_ok = "attr" not in errors and "channels" not in errors

    return {
        "brand_id": brand,
        "day": day,
        "window": label,
        "since": since_iso,
        "until": until_iso,
        "refreshed_at": until_iso,
        "stale": False,
        "errors": errors,
        "funnel": {
            "sessions": _f(funnel.get("sessions")),
            "pdp_sessions": _f(funnel.get("pdp_sessions")),
            "atc_sessions": _f(funnel.get("atc_sessions")),
            "checkout_sessions": _f(funnel.get("checkout_sessions")),
            "converted_sessions": _f(funnel.get("converted_sessions")),
            "purchases": _f(funnel.get("purchases")),
            "sessionless_purchases": _f(funnel.get("sessionless_purchases")),
            "revenue": _f(funnel.get("revenue")),
            "atc_rate": funnel.get("atc_rate"),
            "checkout_rate": funnel.get("checkout_rate"),
            "conversion_rate": funnel.get("conversion_rate"),
            "purchase_cvr": funnel.get("purchase_cvr"),
            "as_of": funnel.get("as_of"),
            "data_source": funnel.get("data_source"),
            "source": funnel.get("source") or "serve.live_funnel_hourly",
            "hourly": [],
            "grain": funnel.get("grain"),
        } if funnel else None,
        "streams": {
            "meta_live": {
                "ok": "meta_spend" not in errors,
                "as_of": meta_spend.get("as_of"),
                "account_spend": meta_spend.get("spend"),
                "campaigns": int(meta_spend.get("campaigns") or 0),
                "source": meta_spend.get("source") or "serve.meta_ads_hourly",
            },
            "google_live": {
                "ok": "google_spend" not in errors,
                "as_of": google_spend.get("as_of"),
                "account_spend": google_spend.get("spend"),
                "campaigns": int(google_spend.get("campaigns") or 0),
                "source": google_spend.get("source") or "serve.google_ads_hourly",
            },
            "shopify_orders": {
                "ok": orders_ok,
                "as_of": (orders[0].get("as_of") if orders else sales.get("as_of")),
                "orders": len(orders),
                "total_sales": order_total,
                "source": "live_orders",
            },
            "attribution": {
                "ok": attr_ok,
                "campaigns": len([c for c in attr if str(c.get("lt_campaign_id") or "") not in ("", NONE_CAMPAIGN)]),
                "net_sales": attr_named,
                "no_campaign_sales": no_campaign_attr,
                "no_campaign_orders": no_campaign_orders,
                "source": "live_attribution",
                "engine": "live_tier_a",
                "as_of": sales.get("as_of"),
            },
            "live_funnel": _funnel_stream(funnel),
        },
        "channels": [
            {
                "lt_channel": c.get("lt_channel"),
                "net_sales": _f(c.get("net_sales")),
                "gross_sales": _f(c.get("gross_sales")) if c.get("gross_sales") is not None else _f(c.get("net_sales")),
                "orders": int(_f(c.get("orders"))),
                "as_of": c.get("as_of"),
            }
            for c in channels
        ],
        "attribution_gaps": {
            "live_day_sales": day_gross,
            "live_named_campaign_sales": attr_named,
            "live_no_campaign_id": no_campaign_attr,
            "live_no_campaign_orders": no_campaign_orders,
            "commerce_true_unattributed": true_unattr,
            "commerce_channel_without_campaign": channel_no_camp,
            "note": "Named campaign uses Shopify webhook Gross (same basis as live day sales).",
        },
        "totals": {
            "meta_spend": meta_total,
            "google_spend": google_total,
            "ad_spend_total": ad_spend_total,
            "sales_day": day_gross,
            "sales_source": sales.get("source"),
            "order_sales": order_total,
            "attributed_sales": attr_named,
            "unattributed_to_campaign": no_campaign_attr,
            "sales_gap_day_vs_orders": day_gross - order_total,
            "sales_gap_day_vs_attr": day_gross - (attr_named + no_campaign_attr),
            "ads_share": (ad_spend_total / day_gross) if day_gross > 0 else None,
            "tier_a_net": _f(sales.get("net_sales")),
        },
        "campaigns": campaigns,
        "orders": [
            {
                "order_name": o.get("order_name"),
                "total_sales": _f(o.get("total_sales")),
                "platform": o.get("platform"),
                "channel": o.get("channel"),
                "campaign_name": o.get("campaign_name"),
                "bucket": _order_bucket(o)[0],
                "source": o.get("source"),
                "as_of": o.get("as_of"),
            }
            for o in orders
        ],
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
