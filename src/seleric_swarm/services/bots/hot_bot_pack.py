"""Fill SQLite bot working pack for Campaign Execution (not the main agent).

Uses the same ``plan.fetch`` queries the CE bot needs (sessions, funnel, campaigns,
hourly sales/spend) and stores them in the per-brand SQLite file.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from seleric_swarm.services.bots import hot_config, hot_store, plan

log = logging.getLogger("seleric.hot_bot_pack")
IST = ZoneInfo("Asia/Kolkata")


class _GatewayAdapter:
    """Make live_monitor ``McpClient`` look like the agent MCP gateway for ``plan._query``."""

    def __init__(self, client: Any) -> None:
        self._client = client

    async def call(self, agent_id: str = "", capability: str = "", arguments: dict[str, Any] | None = None) -> Any:
        tool = capability.split(".", 1)[-1] if capability else ""
        out = await self._client.raw(tool, dict(arguments or {}))
        if isinstance(out, dict) and out.get("success") is False:
            err = out.get("error") or {}
            return {"error": f"{err.get('code') or 'ERROR'}: {err.get('message') or out}"}
        if isinstance(out, dict) and "error" in out and "rows" not in out:
            return out
        return out


def _plan_cfg() -> dict[str, Any]:
    cfg = hot_config.load()
    bot = dict(cfg.get("bot_plan") or {})
    # Align with campaign_execution.yaml defaults when not overridden
    return {
        "cap_pct": 0.40,
        "opening_share": 0.80,
        "cushion": 5000,
        "weights": {"same_weekday_4": 0.5, "same_weekday_8": 0.25, "last_7": 0.25},
        "settled_days": [31, 60],
        "bulk_multiple": 3.0,
        "campaign_days": 10,
        "checkpoints": [11, 14, 17, 20],
        "release_hour": 17,
        "sales_platform": "shopify",
        **bot,
    }


def _overlay_live_funnel(data: dict[str, Any], brand_id: str, day: date) -> dict[str, Any]:
    """Replace today's sessions / ATC / checkout rates with serve.live_funnel_hourly (atomic → live).

    Cube sessions lag; Campaign Execution needs realtime website visits for the current IST day.
    Historical days stay on Cube. Soft-fails if ClickHouse is unreachable.
    """
    from seleric_swarm.services.bots import hot_attribution

    try:
        funnel = hot_attribution.query_funnel_today(brand_id, day.isoformat())
    except Exception as exc:
        log.warning("live_funnel overlay skipped brand=%s: %s", brand_id, exc)
        return data

    day_s = day.isoformat()
    sessions = float(funnel.get("sessions") or 0)
    for h in funnel.get("hourly") or []:
        data.setdefault("sessions_h", {})[(day_s, int(h.get("hour") or 0))] = float(h.get("sessions") or 0)

    row = data.setdefault("daily", {}).setdefault(day_s, {})
    if sessions > 0:
        row["sessions"] = sessions
        if funnel.get("atc_rate") is not None:
            row["add_to_cart_rate"] = float(funnel["atc_rate"])
        if funnel.get("checkout_rate") is not None:
            row["checkout_rate"] = float(funnel["checkout_rate"])
        if funnel.get("conversion_rate") is not None:
            row["conversion_rate"] = float(funnel["conversion_rate"])
        row["add_to_cart_events"] = float(funnel.get("atc_sessions") or 0)

    data["live_funnel"] = {
        "sessions": sessions,
        "atc_sessions": float(funnel.get("atc_sessions") or 0),
        "checkout_sessions": float(funnel.get("checkout_sessions") or 0),
        "converted_sessions": float(funnel.get("converted_sessions") or 0),
        "purchases": float(funnel.get("purchases") or 0),
        "atc_rate": funnel.get("atc_rate"),
        "checkout_rate": funnel.get("checkout_rate"),
        "conversion_rate": funnel.get("conversion_rate"),
        "as_of": funnel.get("as_of"),
        "source": funnel.get("source") or "serve.live_funnel_hourly",
    }
    return data


async def refresh_bot_pack(client: Any, brand_id: str, *, day: date | None = None) -> dict[str, Any]:
    """Pull CE working series via MCP and write SQLite bot_* tables."""
    day = day or datetime.now(IST).date()
    cfg = _plan_cfg()
    gateway = _GatewayAdapter(client)
    # Always hit MCP here — never prefer_sqlite (would short-circuit on a stale pack).
    data = await plan.fetch_mcp(gateway, str(brand_id), day, cfg)
    data = await asyncio.to_thread(_overlay_live_funnel, data, str(brand_id), day)
    source = "metrics_query+live_funnel" if data.get("live_funnel") else "metrics_query"
    with hot_store.open_brand(brand_id, write=True) as conn:
        hot_store.save_bot_pack(conn, day.isoformat(), data, source=source)
    lf = data.get("live_funnel") or {}
    meta = {
        "brand_id": str(brand_id),
        "plan_day": day.isoformat(),
        "daily_days": len(data.get("daily") or {}),
        "hourly_slots": len(data.get("hourly") or {}),
        "session_slots": len(data.get("sessions_h") or {}),
        "campaigns": len(data.get("campaigns") or []),
        "sku_rows": len(data.get("sku") or []),
        "live_sessions": lf.get("sessions"),
        "live_funnel_as_of": lf.get("as_of"),
    }
    log.info("bot_pack_refreshed %s", meta)
    return meta
