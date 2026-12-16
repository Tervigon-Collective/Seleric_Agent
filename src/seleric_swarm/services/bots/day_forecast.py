"""Shared day forecast: forecast_metrics Chronos P50 (+ P10/P90) and order-date return basis.

Written on refresh-on-read (1h TTL). Dashboard, campaign meter, Campaign Execution and other
agents all consume the same row — CE does not own the number.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.engine import Connection

from seleric_swarm.services.bots import plan, store

IST = ZoneInfo("Asia/Kolkata")
TTL_S = 3600
DEFAULT_BRAND = "20"  # last resort when the workspace names no brand (config/scope.yaml default_brand_id)
_log = logging.getLogger("seleric.bots.day_forecast")


def today_ist(now: datetime | None = None) -> date:
    return (now or datetime.now(IST)).astimezone(IST).date()


def load(conn: Connection, brand_id: str, day: date) -> dict[str, Any] | None:
    row = conn.execute(
        text("""SELECT brand_id, day, p50, p10, p90, return_rate, estimated_returns, sales_before_returns,
                        margin, engine, model_id, source, computed_at, payload
                 FROM bots.day_forecast WHERE brand_id = :b AND day = :d"""),
        {"b": str(brand_id), "d": day},
    ).mappings().first()
    return dict(row) if row else None


def save(conn: Connection, row: dict[str, Any]) -> dict[str, Any]:
    conn.execute(
        text("""INSERT INTO bots.day_forecast(
                    brand_id, day, p50, p10, p90, return_rate, estimated_returns, sales_before_returns,
                    margin, engine, model_id, source, computed_at, payload)
                 VALUES (:brand_id, :day, :p50, :p10, :p90, :return_rate, :estimated_returns,
                         :sales_before_returns, :margin, :engine, :model_id, :source, :computed_at,
                         CAST(:payload AS jsonb))
                 ON CONFLICT (brand_id, day) DO UPDATE SET
                    p50 = EXCLUDED.p50, p10 = EXCLUDED.p10, p90 = EXCLUDED.p90,
                    return_rate = EXCLUDED.return_rate, estimated_returns = EXCLUDED.estimated_returns,
                    sales_before_returns = EXCLUDED.sales_before_returns, margin = EXCLUDED.margin,
                    engine = EXCLUDED.engine, model_id = EXCLUDED.model_id, source = EXCLUDED.source,
                    computed_at = EXCLUDED.computed_at, payload = EXCLUDED.payload"""),
        {
            "brand_id": str(row["brand_id"]),
            "day": row["day"],
            "p50": float(row["p50"]),
            "p10": row.get("p10"),
            "p90": row.get("p90"),
            "return_rate": row.get("return_rate"),
            "estimated_returns": row.get("estimated_returns"),
            "sales_before_returns": row.get("sales_before_returns"),
            "margin": row.get("margin"),
            "engine": row.get("engine"),
            "model_id": row.get("model_id"),
            "source": row.get("source") or "forecast_metrics",
            "computed_at": row["computed_at"],
            "payload": json.dumps(row.get("payload") or {}, default=str),
        },
    )
    return row


def _age_s(computed_at: Any) -> float:
    if computed_at is None:
        return 1e9
    if isinstance(computed_at, str):
        computed_at = datetime.fromisoformat(computed_at.replace("Z", "+00:00"))
    if computed_at.tzinfo is None:
        computed_at = computed_at.replace(tzinfo=timezone.utc)
    return max(0.0, (datetime.now(timezone.utc) - computed_at.astimezone(timezone.utc)).total_seconds())


def is_fresh(row: dict[str, Any] | None, *, ttl_s: int = TTL_S) -> bool:
    return bool(row) and _age_s(row.get("computed_at")) < ttl_s


def public(row: dict[str, Any]) -> dict[str, Any]:
    """API / UI shape. Marketing leads on gross; ``p50`` stays Chronos net for CE (gross − returns)."""
    age = _age_s(row.get("computed_at"))
    computed = row.get("computed_at")
    if hasattr(computed, "isoformat"):
        computed = computed.isoformat()
    day = row["day"]
    net = float(row["p50"])
    sales_br = float(row["sales_before_returns"]) if row.get("sales_before_returns") is not None else None
    return {
        "brand_id": str(row["brand_id"]),
        "day": day.isoformat() if hasattr(day, "isoformat") else str(day),
        "p50": net,  # Chronos net = forecasted gross − forecasted returns (CE spend basis)
        "forecast": net,
        "net_sales": net,
        "p10": float(row["p10"]) if row.get("p10") is not None else None,
        "p90": float(row["p90"]) if row.get("p90") is not None else None,
        "downside": float(row["p10"]) if row.get("p10") is not None else None,
        "strong": float(row["p90"]) if row.get("p90") is not None else None,
        "return_rate": float(row["return_rate"]) if row.get("return_rate") is not None else None,
        "estimated_returns": float(row["estimated_returns"]) if row.get("estimated_returns") is not None else None,
        "sales_before_returns": sales_br,  # gross for performance marketing
        "gross_sales": sales_br,
        "margin": float(row["margin"]) if row.get("margin") is not None else None,
        "engine": row.get("engine"),
        "model_id": row.get("model_id"),
        "forecast_source": row.get("source") or "forecast_metrics",
        "forecast_engine": row.get("engine"),
        "computed_at": computed,
        "age_s": round(age),
        "ttl_s": TTL_S,
        "fresh": age < TTL_S,
    }


def as_tool_fc(row: dict[str, Any]) -> dict[str, Any]:
    """Shape plan.compute expects as ``tool_fc`` (gross + returns → net for the spend cap)."""
    p50 = float(row["p50"])
    p10 = float(row["p10"]) if row.get("p10") is not None else p50
    p90 = float(row["p90"]) if row.get("p90") is not None else p50
    out: dict[str, Any] = {
        "net": p50,
        "p50": p50,
        "p10": p10,
        "p90": p90,
        "downside": max(0.0, p10),
        "strong": max(p50, p90),
        "mae": abs(p50 - p10),
        "engine": row.get("engine") or "forecast_metrics",
        "model_id": row.get("model_id"),
        "source": "forecast_metrics",
    }
    if row.get("sales_before_returns") is not None:
        out["sales_before_returns"] = float(row["sales_before_returns"])
    if row.get("estimated_returns") is not None:
        out["estimated_returns"] = float(row["estimated_returns"])
    if row.get("return_rate") is not None:
        out["return_rate"] = float(row["return_rate"])
    return out


def meter_basis(row: dict[str, Any]) -> dict[str, Any] | None:
    """What peer_meter needs (margin + return_rate + brand)."""
    if row.get("margin") is None or row.get("return_rate") is None:
        return None
    computed = row.get("computed_at")
    if hasattr(computed, "isoformat"):
        computed = computed.isoformat()
    return {
        "brand_id": int(row["brand_id"]),
        "margin": float(row["margin"]),
        "return_rate": float(row["return_rate"]),
        "at": computed,
        "forecast": float(row["p50"]),
        "p50": float(row["p50"]),
        "day": row["day"].isoformat() if hasattr(row["day"], "isoformat") else str(row["day"]),
    }


async def _settled_basis(mcp: Any, brand_id: str, day: date,
                         settled_days: list[int] | None = None,
                         sales_platform: str | None = None) -> tuple[float | None, float | None, dict[str, Any]]:
    """Order-date return rate + contribution margin (same window / platform as the CE plan defaults)."""
    sd = list(settled_days or plan.DEFAULTS["settled_days"])
    scope = sales_platform or plan.DEFAULTS["sales_platform"]
    s_lo = day - timedelta(days=sd[1])
    s_hi = day - timedelta(days=sd[0])
    settled_pnl, settled_ret = await __import__("asyncio").gather(
        plan._query(mcp, brand_id, ["gross_sales", "discounts", "cancels", "net_sales", "contribution_before_ads"],
                    s_lo, s_hi, "month", dims=["sales_platform"]),
        plan._query(mcp, brand_id, ["return_revenue", "rto_revenue"], s_lo, s_hi, "month", date_axis="order_date"),
    )
    keys = ["gross_sales", "discounts", "cancels", "net_sales", "contribution_before_ads"]
    settled = {
        "from": s_lo.isoformat(),
        "to": s_hi.isoformat(),
        scope: plan._sum_rows([r for r in settled_pnl if r.get("sales_platform") == scope], keys),
        **plan._sum_rows(settled_ret, ["return_revenue", "rto_revenue"]),
    }
    rate, margin = plan.settled_rates(settled)
    return rate, margin, settled


async def compute(runtime: Any, brand_id: str, day: date) -> dict[str, Any]:
    """Chronos net_sales P50 + settled return rate → gross, expected returns, net (= gross − returns).

    Chronos is still trained on ``net_sales`` (validated bundle). Gross is implied at the settled
    order-date return rate so marketing can pace on gross and CE can cap on net = gross − returns.
    """
    chronos = (getattr(getattr(runtime, "settings", None), "chronos_base_url", "") or "").strip() or None
    deps = await plan.deps_for_forecast(runtime, str(brand_id), mission_id=f"day-forecast-{brand_id}-{day.isoformat()}")
    fc = await plan.tool_forecast_net_sales(deps, day, chronos_url=chronos)
    rate, margin, settled = await _settled_basis(runtime.mcp, str(brand_id), day)
    p50 = float(fc["p50"])  # net
    keep = (1.0 - rate) if rate is not None and rate < 1 else None
    sales_br = (p50 / keep) if keep and keep > 0 else None  # forecasted gross
    estimated_returns = (sales_br - p50) if sales_br is not None else None  # forecasted returns
    return {
        "brand_id": str(brand_id),
        "day": day,
        "p50": p50,
        "p10": float(fc["p10"]),
        "p90": float(fc["p90"]),
        "return_rate": rate,
        "estimated_returns": estimated_returns,
        "sales_before_returns": sales_br,
        "margin": margin,
        "engine": fc.get("engine"),
        "model_id": fc.get("model_id"),
        "source": "forecast_metrics",
        "computed_at": datetime.now(timezone.utc),
        "payload": {"settled": {k: settled.get(k) for k in ("from", "to")}, "skeleton": fc.get("skeleton") or ""},
    }


async def get_or_refresh(
    runtime: Any,
    brand_id: str | None = None,
    day: date | None = None,
    *,
    force: bool = False,
    ttl_s: int = TTL_S,
) -> dict[str, Any]:
    """Return today's public forecast; refresh via tools when missing or older than ``ttl_s``."""
    day = day or today_ist()
    if not brand_id:
        from seleric_swarm.exploration.space import default_brand_id

        brand_id = default_brand_id() or DEFAULT_BRAND
    brand_id = str(brand_id)
    with store.engine().begin() as conn:
        row = load(conn, brand_id, day)
        if not force and is_fresh(row, ttl_s=ttl_s):
            return public(row)  # type: ignore[arg-type]
    try:
        fresh = await compute(runtime, brand_id, day)
    except Exception:
        _log.warning("day_forecast_refresh_failed brand=%s day=%s", brand_id, day, exc_info=True)
        if row:
            out = public(row)
            out["fresh"] = False
            out["stale_error"] = "refresh_failed"
            return out
        raise
    with store.engine().begin() as conn:
        save(conn, fresh)
    return public(fresh)
