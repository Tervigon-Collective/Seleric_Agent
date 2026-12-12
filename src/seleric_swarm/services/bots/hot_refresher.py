"""Hot-path refresher: pull live attribution + Meta + rates into per-brand SQLite.

Run::

    python -m seleric_swarm.services.bots.hot_refresher --once
    python -m seleric_swarm.services.bots.hot_refresher --loop

Request path (GET /v1/bots/hot) never calls MCP — only this writer does.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from seleric_swarm.services.bots import (
    day_forecast, hot_attribution, hot_bot_pack, hot_config, hot_store, peer_meter, store,
)

log = logging.getLogger("seleric.hot_refresher")
IST = ZoneInfo("Asia/Kolkata")

# Last successful bot-pack refresh per brand (monotonic); CE pack is slower than Today hot strip.
_bot_pack_last: dict[str, float] = {}


def _load_dotenv() -> None:
    """So ``python -m ...hot_refresher`` picks up SELERIC_MCP_* / DATABASE_URL from .env."""
    root = Path(__file__).resolve().parents[4]
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(root / ".env")
    load_dotenv(root / ".env.local", override=True)


def _f(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _unknown_tool(exc: BaseException) -> bool:
    msg = str(exc).casefold()
    return "unknown tool" in msg


async def _mcp_call(client: Any, tool: str, args: dict[str, Any]) -> dict[str, Any]:
    """Call MCP; tolerate both success envelopes and raw payloads."""
    out = await client.raw(tool, args)
    if isinstance(out, dict) and (out.get("success") is False or out.get("error")):
        err = out.get("error") or {}
        raise RuntimeError(f"{tool}: {err.get('code') or 'ERROR'}: {err.get('message') or out}")
    # unwrap {success, operation, ...payload}
    if isinstance(out, dict) and out.get("success") is True:
        return {k: v for k, v in out.items() if k not in ("success", "operation")}
    # Transport sometimes returns bare error text as non-JSON → already raised upstream.
    if isinstance(out, dict) and "Unknown tool" in str(out):
        raise RuntimeError(f"Unknown tool: {tool}")
    return out if isinstance(out, dict) else {"data": out}


async def _attr_today(client: Any | None, brand_id: str, day: str, *, allow_ch: bool = True) -> dict[str, Any]:
    """Prefer MCP when registered; fall back to direct serve.live_orders (Agent-only)."""
    if client is not None:
        try:
            return await _mcp_call(client, "live_attribution_today", {"brand_id": brand_id, "day": day})
        except Exception as exc:
            if not _unknown_tool(exc):
                log.warning("live_attribution_today MCP failed brand=%s: %s — trying CH", brand_id, exc)
            else:
                log.info("live_attribution_today not on MCP — using ClickHouse directly")
    if not allow_ch:
        raise RuntimeError("ClickHouse skipped (already unreachable this tick)")
    return await asyncio.to_thread(hot_attribution.query_today, brand_id, day)


async def _attr_breakdown(
    client: Any | None, brand_id: str, day: str, dimensions: list[str], *, allow_ch: bool = True,
) -> dict[str, Any]:
    if client is not None:
        try:
            return await _mcp_call(
                client, "live_attribution_breakdown",
                {"brand_id": brand_id, "day": day, "dimensions": dimensions},
            )
        except Exception as exc:
            if not _unknown_tool(exc):
                log.warning("live_attribution_breakdown MCP failed: %s — trying CH", exc)
    if not allow_ch:
        raise RuntimeError("ClickHouse skipped (already unreachable this tick)")
    return await asyncio.to_thread(hot_attribution.query_breakdown, brand_id, day, dimensions)


async def _attr_bars(
    client: Any | None, brand_id: str, days: int, end: str, *, allow_ch: bool = True,
) -> dict[str, Any]:
    if client is not None:
        try:
            return await _mcp_call(
                client, "live_attribution_bars",
                {"brand_id": brand_id, "days": days, "end": end},
            )
        except Exception as exc:
            if not _unknown_tool(exc):
                log.warning("live_attribution_bars MCP failed: %s — trying CH", exc)
    if not allow_ch:
        raise RuntimeError("ClickHouse skipped (already unreachable this tick)")
    return await asyncio.to_thread(hot_attribution.query_bars, brand_id, days, end)


def _grade_live(
    *,
    spend_by_campaign: dict[str, dict[str, Any]],
    sales_by_campaign: dict[str, dict[str, Any]],
    margin: float,
    rate: float,
    cfg: dict[str, Any],
) -> list[dict[str, Any]]:
    """Today's Meta campaigns: Meta live spend + live attributed sales; peer_meter band math."""
    keys = set(spend_by_campaign) | set(sales_by_campaign)
    rows: list[dict[str, Any]] = []
    for cid in keys:
        sp = spend_by_campaign.get(cid) or {}
        sa = sales_by_campaign.get(cid) or {}
        spend = _f(sp.get("spend"))
        sales_br = _f(sa.get("net_sales"))  # live net; treat as sales_br approx for open day
        if spend <= 0 and sales_br <= 0:
            continue
        name = str(sp.get("name") or sa.get("lt_campaign_name") or cid)
        profit = margin * sales_br * (1.0 - rate) - spend
        per = (profit / spend) if spend > 0 else 0.0
        band = None
        reason = None
        if spend < cfg["min_spend"]:
            reason = "low_spend"
        elif spend > 0:
            if per < cfg["bad_below"]:
                band = "bad"
            elif per >= cfg["good_at"]:
                band = "good"
            else:
                band = "average"
        rows.append({
            "id": cid,
            "name": name,
            "campaign": name,
            "spend": spend,
            "sales_br": sales_br,
            "profit": profit,
            "per_rupee": per,
            "band": band,
            "reason": reason,
        })
    rows.sort(key=lambda e: (e["band"] is None, -e["per_rupee"]))
    return rows


async def refresh_brand(client: Any, brand: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    brand_id = str(brand["brand_id"])
    account_id = str(brand.get("meta_account_id") or "").strip()
    today = datetime.now(IST).date()
    day = today.isoformat()
    errors: dict[str, str] = {}
    meter_cfg = {**peer_meter.DEFAULTS, **(cfg.get("meter") or {})}
    bar_days = int(cfg.get("bar_days") or 28)
    retention = int(cfg.get("retention_days") or hot_store.RETENTION_DAYS)

    sales: dict[str, Any] | None = None
    channels: list[dict[str, Any]] = []
    attr_campaigns: list[dict[str, Any]] = []
    bars: list[dict[str, Any]] = []
    meta_spend: dict[str, Any] | None = None
    google_spend: dict[str, Any] | None = None
    meta_campaigns: list[dict[str, Any]] = []
    grades: list[dict[str, Any]] = []

    # --- live attribution (MCP if deployed; else ClickHouse; else Cube metrics_query) ---
    ch_ok = True
    try:
        sales = await _attr_today(client, brand_id, day, allow_ch=ch_ok)
        if sales.get("stale"):
            errors["live_attribution"] = "stale_as_of"
    except Exception as exc:
        ch_ok = "unreachable" not in str(exc).casefold() and "timeout" not in str(exc).casefold()
        errors["live_attribution"] = f"{type(exc).__name__}: {exc}"[:300]
        log.warning("live_attribution_today failed brand=%s: %s", brand_id, exc)
        # Batch Cube fallback so Today still has a sales number when CH is unreachable
        try:
            mq = await _mcp_call(
                client, "metrics_query",
                {
                    "brand_id": brand_id,
                    "measures": ["net_sales", "orders", "new_customers"],
                    "granularity": "none",
                    "time_range": {"start": day, "end": day},
                },
            )
            r0 = (mq.get("rows") or [{}])[0]
            sales = {
                "day": day,
                "net_sales": _f(r0.get("net_sales")),
                "gross": 0,
                "orders": int(_f(r0.get("orders"))),
                "new_customers": int(_f(r0.get("new_customers"))),
                "as_of": None,
                "data_source": "cube_ssot",
                "avg_confidence": None,
                "stale": False,
                "provisional": False,
                "source": "cube_ssot",
            }
            errors["live_attribution_fallback"] = "cube_ssot"
        except Exception as exc2:
            errors["sales_cube_fallback"] = f"{type(exc2).__name__}: {exc2}"[:200]

    try:
        ch = await _attr_breakdown(client, brand_id, day, ["lt_channel"], allow_ch=ch_ok)
        channels = list(ch.get("rows") or [])
    except Exception as exc:
        if "unreachable" in str(exc).casefold() or "timeout" in str(exc).casefold():
            ch_ok = False
        errors["attr_channel"] = f"{type(exc).__name__}: {exc}"[:300]

    try:
        camp = await _attr_breakdown(client, brand_id, day, ["lt_campaign_id"], allow_ch=ch_ok)
        attr_campaigns = list(camp.get("rows") or [])
    except Exception as exc:
        if "unreachable" in str(exc).casefold() or "timeout" in str(exc).casefold():
            ch_ok = False
        errors["attr_campaign"] = f"{type(exc).__name__}: {exc}"[:300]
        try:
            mq = await _mcp_call(
                client, "metrics_query",
                {
                    "brand_id": brand_id,
                    "measures": ["campaign_net_sales"],
                    "dimensions": ["campaign_name"],
                    "granularity": "none",
                    "time_range": {"start": day, "end": day},
                    "filters": [{"dimension": "channel", "operator": "equals", "values": ["meta"]}],
                    "limit": 200,
                },
            )
            attr_campaigns = [
                {
                    "lt_campaign_id": str(r.get("campaign_name") or ""),
                    "lt_campaign_name": str(r.get("campaign_name") or ""),
                    "net_sales": _f(r.get("campaign_net_sales")),
                    "orders": 0,
                    "as_of": None,
                }
                for r in (mq.get("rows") or [])
                if r.get("campaign_name")
            ]
            errors["attr_campaign_fallback"] = "cube_ssot"
        except Exception as exc2:
            errors["attr_campaign_cube"] = f"{type(exc2).__name__}: {exc2}"[:200]

    try:
        bar_payload = await _attr_bars(client, brand_id, bar_days, day, allow_ch=ch_ok)
        bars = list(bar_payload.get("rows") or [])
    except Exception as exc:
        errors["attr_bars"] = f"{type(exc).__name__}: {exc}"[:300]
        try:
            mq = await _mcp_call(
                client, "metrics_query",
                {
                    "brand_id": brand_id,
                    "measures": ["net_sales", "orders"],
                    "granularity": "day",
                    "time_range": {
                        "start": (today - timedelta(days=bar_days - 1)).isoformat(),
                        "end": day,
                    },
                    "limit": bar_days + 5,
                },
            )
            bars = [
                {
                    "day": str(r.get("order_date") or r.get("day") or "")[:10],
                    "net_sales": _f(r.get("net_sales")),
                    "orders": int(_f(r.get("orders"))),
                    "as_of": None,
                    "provisional": False,
                    "source": "cube_ssot",
                }
                for r in (mq.get("rows") or [])
                if str(r.get("order_date") or r.get("day") or "")
            ]
            errors["attr_bars_fallback"] = "cube_ssot"
        except Exception as exc2:
            errors["bars_cube_fallback"] = f"{type(exc2).__name__}: {exc2}"[:200]

    # --- Meta live ---
    if account_id:
        try:
            acct = await _mcp_call(
                client, "meta_insights_live",
                {
                    "object_id": account_id,
                    "brand_id": brand_id,
                    "account_id": account_id,
                    "date_preset": "today",
                    "fields": ["spend", "impressions", "clicks"],
                },
            )
            rows = acct.get("data") or []
            r0 = rows[0] if rows else {}
            meta_spend = {
                "day": day,
                "spend": _f(r0.get("spend")),
                "impressions": _f(r0.get("impressions")),
                "clicks": _f(r0.get("clicks")),
                "as_of": acct.get("as_of"),
                "source": "meta_live",
                "provisional": True,
            }
        except Exception as exc:
            errors["meta_spend"] = f"{type(exc).__name__}: {exc}"[:300]
            log.warning("meta_insights_live account failed brand=%s: %s", brand_id, exc)

        try:
            camp_live = await _mcp_call(
                client, "meta_insights_live",
                {
                    "object_id": account_id,
                    "brand_id": brand_id,
                    "account_id": account_id,
                    "level": "campaign",
                    "date_preset": "today",
                    "fields": ["campaign_id", "campaign_name", "spend", "impressions", "clicks"],
                    "limit": 200,
                },
            )
            as_of = camp_live.get("as_of")
            for r in camp_live.get("data") or []:
                cid = str(r.get("campaign_id") or "").strip()
                name = str(r.get("campaign_name") or r.get("name") or cid)
                if not cid:
                    continue
                meta_campaigns.append({
                    "campaign_id": cid,
                    "name": name,
                    "status": r.get("effective_status") or r.get("status"),
                    "spend": _f(r.get("spend")),
                    "as_of": as_of,
                })
        except Exception as exc:
            errors["meta_campaigns"] = f"{type(exc).__name__}: {exc}"[:300]
            log.warning("meta_insights_live campaigns failed brand=%s: %s", brand_id, exc)

    # --- Google Ads (near-live hourly serve table) ---
    try:
        google_spend = await asyncio.to_thread(hot_attribution.query_google_spend, brand_id, day)
    except Exception as exc:
        errors["google_spend"] = f"{type(exc).__name__}: {exc}"[:300]
        log.warning("google_spend failed brand=%s: %s", brand_id, exc)
    else:
        errors["meta"] = "no_meta_account_id"

    # --- rates + forecast from shared day_forecast (Postgres); Cube fallback for rates ---
    margin = None
    rate = None
    forecast_row: dict[str, Any] | None = None
    try:
        with store.engine().begin() as conn:
            fc = day_forecast.load(conn, brand_id, today)
        if fc:
            forecast_row = day_forecast.public(fc)
            margin = forecast_row.get("margin")
            rate = forecast_row.get("return_rate")
    except Exception as exc:
        errors["forecast"] = f"{type(exc).__name__}: {exc}"[:200]

    if margin is None or rate is None:
        try:
            s_lo = (today - timedelta(days=60)).isoformat()
            s_hi = (today - timedelta(days=1)).isoformat()
            # Keep measures on one Cube view — multi-view composed results have no top-level rows.
            settled = await _mcp_call(
                client, "metrics_query",
                {
                    "brand_id": brand_id,
                    "measures": ["net_sales", "contribution_before_ads"],
                    "granularity": "none",
                    "time_range": {"start": s_lo, "end": s_hi},
                },
            )
            r0 = (settled.get("rows") or [{}])[0]
            ns = _f(r0.get("net_sales"))
            cb = _f(r0.get("contribution_before_ads"))
            if margin is None and ns > 0:
                margin = cb / ns
            if rate is None:
                rate = 0.08  # provisional default when return_revenue is on another view
            if margin is not None:
                errors["rates_source"] = "metrics_query_fallback"
        except Exception as exc:
            errors["rates_fallback"] = f"{type(exc).__name__}: {exc}"[:200]

    # --- Live web funnel (sessions / ATC / checkout from serve.live_funnel_hourly ← atomic) ---
    funnel: dict[str, Any] | None = None
    try:
        funnel = await asyncio.to_thread(hot_attribution.query_funnel_today, brand_id, day)
        if not funnel or float(funnel.get("sessions") or 0) <= 0:
            # Soft signal only — empty morning windows are normal
            pass
    except Exception as exc:
        errors["live_funnel"] = f"{type(exc).__name__}: {exc}"[:300]
        log.warning("live_funnel failed brand=%s: %s", brand_id, exc)

    # --- Order list: serve.live_orders (Cube total_sales is 0 for exchange replacements by D-01) ---
    shopify_orders: list[dict[str, Any]] = []
    try:
        ol = await asyncio.to_thread(hot_attribution.query_order_list, brand_id, day, limit=200)
        shopify_orders = list(ol.get("rows") or [])
    except Exception as exc:
        errors["shopify_orders_live"] = f"{type(exc).__name__}: {exc}"[:300]
        try:
            mq = await _mcp_call(
                client, "metrics_query",
                {
                    "brand_id": brand_id,
                    "measures": ["total_sales"],
                    "dimensions": ["order_name", "platform", "campaign_name", "channel"],
                    "granularity": "none",
                    "time_range": {"start": day, "end": day},
                    "sort": [{"field": "total_sales", "direction": "desc"}],
                    "limit": 200,
                },
            )
            as_of = ((mq.get("provenance") or {}).get("freshness") or {}).get("cube_last_refresh")
            shopify_orders = [
                {
                    "order_name": r.get("order_name"),
                    "total_sales": _f(r.get("total_sales")),
                    "platform": r.get("platform"),
                    "channel": r.get("channel"),
                    "campaign_name": r.get("campaign_name"),
                    "source": "cube_commerce",
                    "as_of": as_of,
                }
                for r in (mq.get("rows") or [])
                if r.get("order_name")
            ]
            errors["shopify_orders"] = "cube_commerce_fallback"
        except Exception as exc2:
            errors["shopify_orders"] = f"{type(exc2).__name__}: {exc2}"[:300]

    # Certified campaign PnL (Cube) for reconcile vs Meta live spend
    cube_campaigns: list[dict[str, Any]] = []
    try:
        mq = await _mcp_call(
            client, "metrics_query",
            {
                "brand_id": brand_id,
                "measures": ["campaign_net_sales", "campaign_ad_spend", "campaign_orders"],
                "dimensions": ["campaign_name"],
                "granularity": "none",
                "time_range": {"start": day, "end": day},
                "filters": [{"dimension": "channel", "operator": "equals", "values": ["meta"]}],
                "sort": [{"field": "campaign_net_sales", "direction": "desc"}],
                "limit": 200,
            },
        )
        as_of = ((mq.get("provenance") or {}).get("freshness") or {}).get("cube_last_refresh")
        cube_campaigns = [
            {
                "campaign_name": r.get("campaign_name"),
                "channel": "meta",
                "net_sales": _f(r.get("campaign_net_sales")),
                "ad_spend": _f(r.get("campaign_ad_spend")),
                "orders": _f(r.get("campaign_orders")),
                "as_of": as_of,
                "source": "cube_ad_pnl",
            }
            for r in (mq.get("rows") or [])
            if r.get("campaign_name")
        ]
        # When live attr campaigns empty, seed grades from Cube names
        if not attr_campaigns and cube_campaigns:
            attr_campaigns = [
                {
                    "lt_campaign_id": str(c["campaign_name"]),
                    "lt_campaign_name": str(c["campaign_name"]),
                    "net_sales": c["net_sales"],
                    "orders": int(c["orders"]),
                    "as_of": c.get("as_of"),
                }
                for c in cube_campaigns
                if c["net_sales"] > 0 or c["ad_spend"] > 0
            ]
            errors["attr_campaign_fallback"] = "cube_ad_pnl"
    except Exception as exc:
        errors["cube_campaigns"] = f"{type(exc).__name__}: {exc}"[:300]

    # Cube settled context: 28d average net sales (complete days)
    avg_28d = None
    try:
        start = (today - timedelta(days=28)).isoformat()
        end = (today - timedelta(days=1)).isoformat()
        mq = await _mcp_call(
            client, "metrics_query",
            {
                "brand_id": brand_id,
                "measures": ["net_sales"],
                "granularity": "day",
                "time_range": {"start": start, "end": end},
                "limit": 50,
            },
        )
        rows = mq.get("rows") or []
        vals = [_f(r.get("net_sales")) for r in rows]
        if vals:
            avg_28d = {
                "avg_net_sales": sum(vals) / len(vals),
                "days": len(vals),
                "start": start,
                "end": end,
            }
    except Exception as exc:
        errors["cube_avg"] = f"{type(exc).__name__}: {exc}"[:300]

    # --- campaign grades (today live) ---
    if margin is not None and rate is not None:
        spend_map = {str(c["campaign_id"]): c for c in meta_campaigns}
        sales_map = {
            str(c.get("lt_campaign_id")): c
            for c in attr_campaigns
            if c.get("lt_campaign_id")
        }
        # Match Meta campaign names to attributed names when ids differ
        by_name_sales = {
            str(c.get("lt_campaign_name") or "").casefold(): c
            for c in attr_campaigns
            if c.get("lt_campaign_name")
        }
        for cid, sp in list(spend_map.items()):
            if cid not in sales_map:
                hit = by_name_sales.get(str(sp.get("name") or "").casefold())
                if hit:
                    sales_map[cid] = hit
        grades = _grade_live(
            spend_by_campaign=spend_map,
            sales_by_campaign=sales_map,
            margin=float(margin),
            rate=float(rate),
            cfg=meter_cfg,
        )
    else:
        errors.setdefault("grades", "missing_margin_or_return_rate")

    # --- write SQLite ---
    sources_ok = "live_attribution" not in errors or sales is not None
    with hot_store.open_brand(brand_id, write=True) as conn:
        if sales is not None:
            hot_store.upsert_sales_day(conn, {
                "day": day,
                "net_sales": sales.get("net_sales"),
                "gross": sales.get("gross"),
                "orders": sales.get("orders"),
                "new_customers": sales.get("new_customers"),
                "as_of": sales.get("as_of"),
                "data_source": sales.get("data_source"),
                "avg_confidence": sales.get("avg_confidence"),
                "source": sales.get("source") or "live_attribution",
                "provisional": bool(sales.get("provisional", True)),
            })
        for b in bars:
            if str(b.get("day"))[:10] == day and sales is not None:
                continue  # today already written from today/cube tool
            hot_store.upsert_sales_day(conn, {
                "day": str(b["day"])[:10],
                "net_sales": b.get("net_sales"),
                "gross": 0,
                "orders": b.get("orders"),
                "new_customers": 0,
                "as_of": b.get("as_of"),
                "data_source": b.get("source") or "live",
                "avg_confidence": None,
                "source": b.get("source") or "live_attribution",
                "provisional": bool(b.get("provisional", True)),
            })
        if channels:
            hot_store.replace_attr_channels(conn, day, channels)
        if attr_campaigns:
            hot_store.replace_attr_campaigns(conn, day, attr_campaigns)
        if shopify_orders:
            hot_store.replace_shopify_orders(conn, day, shopify_orders)
        if cube_campaigns:
            hot_store.replace_cube_campaigns(conn, day, cube_campaigns)
        if meta_spend is not None:
            hot_store.upsert_meta_spend(conn, meta_spend)
        if google_spend is not None:
            hot_store.upsert_google_spend(conn, google_spend)
        if meta_campaigns:
            hot_store.replace_meta_campaigns(conn, meta_campaigns)
        if grades:
            hot_store.replace_campaign_grades(conn, "campaign", grades, int(meter_cfg["days"]))
        if margin is not None or rate is not None:
            rate_src = (forecast_row or {}).get("forecast_source") if forecast_row else None
            if not rate_src and errors.get("rates_source"):
                rate_src = errors["rates_source"]
            hot_store.upsert_rates(
                conn, margin=margin, return_rate=rate,
                source=rate_src or "day_forecast",
                as_of=(forecast_row or {}).get("computed_at"),
            )
        if forecast_row is not None:
            hot_store.upsert_forecast(conn, forecast_row)
        if avg_28d is not None:
            hot_store.upsert_context(conn, "avg_28d", avg_28d, as_of=datetime.now(timezone.utc))
        if funnel is not None:
            hot_store.upsert_context(
                conn, "funnel_day", funnel, as_of=funnel.get("as_of") or datetime.now(timezone.utc),
            )
            try:
                hot_store.patch_live_funnel_into_bot_pack(conn, day, funnel)
            except Exception as exc:
                errors["bot_pack_funnel_patch"] = f"{type(exc).__name__}: {exc}"[:200]
        hot_store.retain(conn, keep_days=retention, today=today)
        hot_store.set_snapshot(conn, sources_ok=sources_ok and not (
            sales is None and "live_attribution" in errors
        ), errors=errors)
        hot_store.mark_stale_if_needed(conn, max_age_s=float(cfg.get("stale_after_s") or hot_store.STALE_AFTER_S))

    return {"brand_id": brand_id, "day": day, "sources_ok": sources_ok, "errors": errors}


async def _maybe_refresh_bot_pack(client: Any, brand_id: str, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """Campaign Execution working pack (sessions/campaigns/hourly) — not the main agent."""
    interval = float(cfg.get("bot_pack_interval_s") or 300)
    now = time.monotonic()
    last = _bot_pack_last.get(brand_id, 0.0)
    if last and (now - last) < interval:
        return None
    try:
        meta = await hot_bot_pack.refresh_bot_pack(client, brand_id)
        _bot_pack_last[brand_id] = now
        return meta
    except Exception as exc:
        log.warning("bot_pack refresh failed brand=%s: %s", brand_id, exc)
        return {"brand_id": brand_id, "error": f"{type(exc).__name__}: {exc}"[:300]}


async def refresh_all(client: Any | None = None) -> list[dict[str, Any]]:
    from seleric_swarm.services.live_monitor.mcp import McpClient

    _load_dotenv()
    cfg = hot_config.load()
    own = client is None
    client = client or McpClient()
    out: list[dict[str, Any]] = []
    try:
        for brand in hot_config.enabled_brands():
            brand_id = str(brand.get("brand_id") or "")
            try:
                result = await refresh_brand(client, brand, cfg)
            except Exception as exc:
                log.exception("refresh_brand failed brand=%s", brand.get("brand_id"))
                result = {"brand_id": brand.get("brand_id"), "errors": {"fatal": str(exc)[:300]}}
            if brand_id:
                pack = await _maybe_refresh_bot_pack(client, brand_id, cfg)
                if pack is not None:
                    result["bot_pack"] = pack
            out.append(result)
    finally:
        if own:
            await client.aclose()
    return out


async def loop(interval_s: float | None = None) -> None:
    _load_dotenv()
    cfg = hot_config.load()
    interval = float(interval_s if interval_s is not None else cfg.get("refresh_interval_s") or 60)
    log.info("hot_refresher loop interval_s=%s brands=%s", interval,
             [b["brand_id"] for b in hot_config.enabled_brands()])
    while True:
        t0 = time.monotonic()
        try:
            results = await refresh_all()
            log.info("hot_refresher tick results=%s", results)
        except Exception:
            log.exception("hot_refresher tick failed")
        await asyncio.sleep(max(5.0, interval - (time.monotonic() - t0)))


def main(argv: list[str] | None = None) -> None:
    _load_dotenv()
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    p = argparse.ArgumentParser(description="Agent hot-path SQLite refresher")
    p.add_argument("--once", action="store_true")
    p.add_argument("--loop", action="store_true")
    p.add_argument("--interval", type=float, default=None)
    args = p.parse_args(argv)
    if args.loop:
        asyncio.run(loop(args.interval))
    else:
        print(asyncio.run(refresh_all()))


if __name__ == "__main__":
    main()
