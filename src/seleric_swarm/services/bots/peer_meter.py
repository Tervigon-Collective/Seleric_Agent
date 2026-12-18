"""D-281 campaign and ad meter: Bad / Average / Good from modelled profit per rupee spent by every Meta campaign (or ad)
that spent in the last N complete days, recomputed on each read. D-283: the bands are break-even lines, not thirds of
the campaigns: Good = makes money (≥ ``good_at``, default ₹0 per ₹), Bad = loses more than ``bad_below`` (default
−₹0.50 per ₹), Average in between.

Profit is the brand model (margin × sales before returns × (1 − return rate) − spend) with margin and return rate
from the shared ``bots.day_forecast`` store (forecast_metrics P50 + order-date settled basis) — the same row the
dashboard and Campaign Execution read. The days, the two lines and the spend below which nothing is graded are a
setting (owner, D-281/D-283) kept in ``bots.settings``.
"""

from __future__ import annotations

import json
import time
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.engine import Connection

IST = ZoneInfo("Asia/Kolkata")
KEY = "meter"
# Code fallback when hot_path.yaml has no meter:; prefer load_defaults().
DEFAULTS: dict[str, Any] = {"days": 14, "bad_below": -0.5, "good_at": 0.0, "min_spend": 1000.0}
LEVELS = {"campaign": ("campaign_name", "channel"), "ad": ("campaign_name", "channel", "ad_id", "ad_name")}
MEASURES = ["campaign_ad_spend", "campaign_net_sales", "campaign_returns_closed"]
CHANNEL = "meta"  # the Campaigns pages are Meta's; Google is campaign grain only and on another basis
CACHE_S = 900  # Today polls every minute; one read per level and settings version every 15 minutes is plenty
_cache: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}


class SettingsError(ValueError):
    pass


class Conflict(SettingsError):
    pass


def load_defaults() -> dict[str, Any]:
    """Operator defaults from hot_path.yaml ``meter:``; code DEFAULTS only if the file is absent."""
    try:
        from seleric_swarm.services.bots import hot_config

        raw = hot_config.load().get("meter")
        m = raw if isinstance(raw, dict) else {}
        out = dict(DEFAULTS)
        for k in DEFAULTS:
            if k in m and m[k] is not None:
                out[k] = m[k]
        return check(out)
    except Exception:
        return dict(DEFAULTS)


def check(value: dict[str, Any]) -> dict[str, Any]:
    """The setting as stored: whole days 7–60; profit per ₹ lines −1 ≤ bad_below < good_at ≤ 5 (−1 = nothing sold);
    minimum spend ≥ 0 (rupees)."""
    try:
        days, bad, good, floor = int(value["days"]), float(value["bad_below"]), float(value["good_at"]), float(value["min_spend"])
    except (KeyError, TypeError, ValueError) as exc:
        raise SettingsError("days, bad_below, good_at and min_spend are required numbers") from exc
    if not 7 <= days <= 60:
        raise SettingsError("days must be 7 to 60")
    if not -1 <= bad < good <= 5:
        raise SettingsError("the lines must satisfy -1 <= bad_below < good_at <= 5 (profit per rupee)")
    if floor < 0:
        raise SettingsError("min_spend cannot be negative")
    return {"days": days, "bad_below": bad, "good_at": good, "min_spend": floor}


def settings(conn: Connection) -> tuple[dict[str, Any], int]:
    defaults = load_defaults()
    row = conn.execute(text("SELECT value, version FROM bots.settings WHERE key = :k"), {"k": KEY}).first()
    if not row:
        return dict(defaults), 0
    return {k: row[0].get(k, v) for k, v in defaults.items()}, int(row[1])  # keys of an older shape are dropped


def save(conn: Connection, value: dict[str, Any], expected_version: int, by: str) -> tuple[dict[str, Any], int]:
    clean = check(value)
    current = conn.execute(text("SELECT version FROM bots.settings WHERE key = :k FOR UPDATE"), {"k": KEY}).scalar()
    if (current or 0) != expected_version:
        raise Conflict(f"the meter settings changed since you opened them (version {current or 0}, you had {expected_version})")
    conn.execute(text("""INSERT INTO bots.settings(key, value, version, updated_by, updated_at)
                         VALUES (:k, CAST(:v AS jsonb), 1, :by, NOW())
                         ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, version = bots.settings.version + 1,
                                                         updated_by = EXCLUDED.updated_by, updated_at = NOW()"""),
                 {"k": KEY, "v": json.dumps(clean), "by": by})
    return clean, (current or 0) + 1


def latest_plan(conn: Connection, brand_id: str | int) -> dict[str, Any] | None:
    """Meter basis from the shared day forecast (not a CE brief). Falls back to this brand's newest brief plan."""
    from seleric_swarm.services.bots import day_forecast

    day = day_forecast.today_ist()
    brand = str(brand_id)
    row = day_forecast.load(conn, brand, day)
    if row:
        basis = day_forecast.meter_basis(row)
        if basis:
            return basis
    # legacy fallback: newest CE brief plan for *this* brand that still has margin/rate
    legacy = conn.execute(text("""SELECT r.report->'plan', b.brand_id, r.created_at FROM bots.runs r JOIN bots.bots b USING (bot_id)
                                  WHERE b.brand_id = :b AND r.report ? 'plan'
                                    AND (r.report->'plan'->>'margin') IS NOT NULL
                                    AND (r.report->'plan'->>'return_rate') IS NOT NULL
                                  ORDER BY r.created_at DESC LIMIT 1"""), {"b": int(brand)}).first()
    return {**legacy[0], "brand_id": int(legacy[1]), "at": legacy[2].isoformat()} if legacy and legacy[0] else None


def _f(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def grade(rows: list[dict[str, Any]], level: str, *, margin: float, rate: float, cfg: dict[str, Any]) -> dict[str, Any]:
    """Each Meta campaign (or ad) with its spend, modelled profit and profit per rupee, and its band against the two
    lines of the setting. Below ``min_spend`` an entity is listed without a band (too little to judge)."""
    ads = level == "ad"
    found: dict[str, dict[str, Any]] = {}
    for r in rows:
        name = str(r.get("campaign_name") or "")
        key = str(r.get("ad_id") or "") if ads else name
        if str(r.get("finance_channel") or r.get("channel") or "").casefold() != CHANNEL or not key or name == "Unattributed":
            continue
        e = found.setdefault(key, {"id": key, "name": str(r.get("ad_name") or key) if ads else name, "campaign": name,
                                   "spend": 0.0, "sales_br": 0.0})
        e["spend"] += _f(r.get("campaign_ad_spend"))
        e["sales_br"] += _f(r.get("campaign_net_sales")) + _f(r.get("campaign_returns_closed"))
    out = []
    for e in found.values():
        if e["spend"] <= 0:
            continue
        e["profit"] = margin * e["sales_br"] * (1.0 - rate) - e["spend"]
        e["per_rupee"] = e["profit"] / e["spend"]
        out.append(e)
    judged = [e for e in out if e["spend"] >= cfg["min_spend"]]
    cuts = {"low": float(cfg["bad_below"]), "high": float(cfg["good_at"])}  # the dial's band edges
    for e in out:
        if e["spend"] < cfg["min_spend"]:
            e["band"], e["reason"] = None, "low_spend"
        else:
            e["band"] = "bad" if e["per_rupee"] < cuts["low"] else "good" if e["per_rupee"] >= cuts["high"] else "average"
            e["reason"] = None
    out.sort(key=lambda e: (e["band"] is None, -e["per_rupee"]))
    return {"cuts": cuts, "graded": len(judged), "entities": out}


def window(days: int, today: date | None = None) -> tuple[date, date]:
    end = (today or datetime.now(IST).date()) - timedelta(days=1)  # complete days only; today lags and is partial
    return end - timedelta(days=days - 1), end


def _from_hot_sqlite(level: str, cfg: dict[str, Any], version: int, plan: dict[str, Any]) -> dict[str, Any] | None:
    """Prefer Today hot-store campaign grades when the refresher has written them (bots path only)."""
    if level != "campaign":
        return None
    try:
        from seleric_swarm.services.bots import hot_store

        hot = hot_store.read_hot(str(plan["brand_id"]))
    except Exception:
        return None
    g = hot.get("campaign_grades") or {}
    entities = g.get("entities") or []
    if not entities:
        return None
    rates = hot.get("rates") or {}
    return {
        "level": level,
        "settings": cfg,
        "version": version,
        "window": {
            "start": hot.get("day"),
            "end": hot.get("day"),
            "source": "hot_sqlite",
            "days": g.get("window_days") or cfg.get("days"),
        },
        "basis": {
            "margin": rates.get("margin", plan["margin"]),
            "return_rate": rates.get("return_rate", plan["return_rate"]),
            "plan_at": rates.get("as_of") or plan.get("at"),
        },
        "cuts": {"low": cfg["bad_below"], "high": cfg["good_at"]},
        "graded": len([e for e in entities if e.get("band")]),
        "entities": entities,
        "source": "hot_sqlite",
    }


async def read(level: str, cfg: dict[str, Any], version: int, plan: dict[str, Any], reader: Any = None) -> dict[str, Any]:
    start, end = window(cfg["days"])
    key = (level, version, start, plan["brand_id"], plan["margin"], plan["return_rate"])
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_S:
        return hit[1]

    cached_hot = _from_hot_sqlite(level, cfg, version, plan)
    if cached_hot is not None:
        _cache[key] = (time.monotonic(), cached_hot)
        return cached_hot

    from seleric_swarm.services.planning import records

    own = reader is None
    reader = reader or records.Reader()
    try:
        rows = await reader.rows(plan["brand_id"], MEASURES, start, end, by=LEVELS[level])
    finally:
        if own:
            await reader.aclose()
    body = {"level": level, "settings": cfg, "version": version, "window": {"start": start.isoformat(), "end": end.isoformat()},
            "basis": {"margin": plan["margin"], "return_rate": plan["return_rate"], "plan_at": plan["at"]},
            **grade(rows, level, margin=float(plan["margin"]), rate=float(plan["return_rate"]), cfg=cfg)}
    _cache[key] = (time.monotonic(), body)
    return body
