"""Repeated recommendations (owner 2026-12-18): only a new or changed recommendation is "action needed".

On 2026-12-16 Campaign Execution re-sent the same unapplied pause / reduce list every hour (97 of 106 runs action
needed), including pauses for three campaigns whose ads were all paused and spent nothing. Before the run, ``read``
collects today's earlier recommendations still standing, what each campaign spent and brought in since, and which
campaigns are not delivering. After the run, ``restate`` drops pause / cut proposals for campaigns not delivering,
marks unchanged repeats "still waiting since HH:MM" with spend and attributed contribution since, and turns an
action-needed verdict whose every recommendation is a repeat into no_action. The money since is last-click attribution,
not a causal effect (spend -> profit is not identified in the causal graph).
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

_log = logging.getLogger("seleric.bots")
IST = ZoneInfo("Asia/Kolkata")
ACTS = ("increase", "reduce", "pause", "resume", "other")  # keep / watch change nothing
MOOT = ("reduce", "pause")  # nothing to cut or stop on a campaign that is not delivering


def _num(v: Any) -> float | None:
    try:
        return round(float(v))
    except (TypeError, ValueError):
        return None


def key(p: dict[str, Any]) -> str:
    return "|".join([str(p.get("entity") or "").strip().casefold(), str(p.get("action") or ""),
                     str(p.get("field") or "").strip().casefold(), str(_num(p.get("proposed")))])


def standing(earlier: list[tuple[datetime, list[dict[str, Any]]]]) -> dict[str, tuple[datetime, dict[str, Any]]]:
    """Recommendations of the last brief (``earlier`` is newest first) with the time each was first made in the
    unbroken run of briefs that carried it."""
    if not earlier:
        return {}
    out: dict[str, tuple[datetime, dict[str, Any]]] = {}
    for p in earlier[0][1]:
        if p.get("action") not in ACTS:
            continue
        k, since = key(p), earlier[0][0]
        for at, props in earlier[1:]:
            if k not in {key(q) for q in props}:
                break
            since = at
        out[k] = (since, p)
    return out


def _rs(v: float) -> str:
    return f"₹{v:,.0f}"


def read(bot_id: str, run_id: str, margin: float | None, return_rate: float | None, brand_id: Any,
         now: datetime | None = None) -> dict[str, Any]:
    """Before the run: standing recommendations with spend / attributed contribution since, and idle campaigns."""
    from seleric_swarm.services.bots import store

    now = (now or datetime.now(IST)).astimezone(IST)
    with store.engine().connect() as conn:
        runs = store.list_runs(conn, bot_id, limit=30)
    earlier = []
    for r in runs:  # newest first
        at = r.get("started_at")
        rep = r.get("report") or {}
        rep = json.loads(rep) if isinstance(rep, str) else rep
        if r["run_id"] == run_id or r.get("status") != "completed" or not at or not isinstance(rep, dict):
            continue
        if at.astimezone(IST).date() != now.date():
            break
        earlier.append((at.astimezone(IST), list(rep.get("proposals") or [])))
    stand = standing(earlier)
    out: dict[str, Any] = {"standing": {}, "idle": []}
    try:
        spend, sales, idle = _live(brand_id, now)
    except Exception:  # no figures rather than wrong ones; repeats are still recognised
        _log.warning("bot_repeats_live_failed bot=%s", bot_id, exc_info=True)
        spend, sales, idle = {}, {}, []
    keep = (1 - (return_rate or 0.0)) * (margin or 0.0)
    for k, (since, p) in stand.items():
        name, h = str(p.get("entity") or "").strip().casefold(), since.hour
        row = {"since": since.strftime("%H:%M"), "entity": p.get("entity"), "action": p.get("action")}
        if (spend or sales) and name != "account":
            row["spent"] = sum(v for (c, hr), v in spend.items() if c == name and hr >= h)
            row["contribution"] = sum(v for (c, hr), v in sales.items() if c == name and hr >= h) * keep if keep else None
        out["standing"][k] = row
    out["idle"] = idle
    return out


def _live(brand_id: Any, now: datetime) -> tuple[dict, dict, list[str]]:
    """Today's spend and attributed sales by campaign and IST hour (hot path: Meta + Google hourly, live_orders with
    Cube's total_sales definition), and campaigns with no active ad and nothing spent today."""
    from seleric_swarm.services.bots.hot_attribution import ch_json_rows

    b, day = int(brand_id), now.date().isoformat()
    spend: dict[tuple[str, int], float] = {}
    for r in ch_json_rows(f"""SELECT lower(campaign_name) c, hour_of_day h, sum(meta_spend) s FROM serve.meta_ads_hourly
WHERE brand_id = {b} AND report_date = '{day}' GROUP BY c, h
UNION ALL SELECT lower(campaign_name) c, hour_of_day h, sum(google_spend) s FROM serve.google_ads_hourly
WHERE brand_id = {b} AND report_date = '{day}' GROUP BY c, h FORMAT JSONEachRow"""):
        k = (str(r["c"]).strip(), int(r["h"]))
        spend[k] = spend.get(k, 0.0) + float(r["s"] or 0)
    sales = {(str(r["c"]).strip(), int(r["h"])): float(r["g"] or 0) for r in ch_json_rows(f"""
SELECT lower(lt_campaign_name) c, toHour(toTimeZone(order_created_at, 'Asia/Kolkata')) h,
  sum(gross_revenue + total_discounts) g
FROM serve.live_orders WHERE brand_id = {b} AND toDate(toTimeZone(order_created_at, 'Asia/Kolkata')) = '{day}'
  AND ifNull(is_test, 0) = 0 AND ifNull(is_superseded_order, 0) = 0 AND is_exchange_replacement = 0
  AND lt_campaign_name != '' GROUP BY c, h FORMAT JSONEachRow""")}
    # latest status of each ad over two days: a campaign with no ACTIVE ad (or itself not ACTIVE) is not delivering
    idle = [str(r["c"]) for r in ch_json_rows(f"""
SELECT campaign_name c FROM (
  SELECT campaign_name, ad_id, argMax(ad_status, report_hour_ts) st, argMax(campaign_status, report_hour_ts) cst
  FROM serve.meta_ads_hourly WHERE brand_id = {b} AND report_date >= toDate('{day}') - 1 GROUP BY campaign_name, ad_id)
GROUP BY campaign_name HAVING countIf(st = 'ACTIVE' AND cst = 'ACTIVE') = 0 FORMAT JSONEachRow""")]
    idle = [c for c in idle if not any(v > 0 for (n, _), v in spend.items() if n == c.strip().casefold())]
    return spend, sales, idle


def note(data: dict[str, Any]) -> str:
    """The data block the model reads before writing."""
    lines = []
    if data.get("standing"):
        lines.append("STILL OPEN FROM TODAY'S EARLIER BRIEFS (not applied; repeating one unchanged is not a new action):")
        for row in data["standing"].values():
            money = (f"; {_rs(row['spent'])} spent since" + (f", {_rs(row['contribution'])} attributed contribution "
                     "(last click, not causal)" if row.get("contribution") is not None else "")) if "spent" in row else ""
            lines.append(f"- {row['entity']} — {row['action']} — since {row['since']}{money}")
    if data.get("idle"):
        lines.append("NOT DELIVERING (no active ad, nothing spent today; pausing or cutting them changes nothing): "
                     + ", ".join(data["idle"]))
    return "\n".join(lines)


def restate(data: dict[str, Any] | None, run_report: dict[str, Any], outcome: str | None,
            why: str) -> tuple[str | None, str]:
    """After the run: drop moot proposals, mark repeats, and keep action_needed only for something new."""
    if not data:
        return outcome, why
    idle = {c.strip().casefold() for c in data.get("idle") or []}
    props = list(run_report.get("proposals") or [])
    acts = [p for p in props if p.get("action") in ACTS]
    dropped = [p for p in acts if p.get("action") in MOOT and str(p.get("entity") or "").strip().casefold() in idle]
    kept = [p for p in props if p not in dropped]
    new, repeats = 0, []
    for p in kept:
        if p.get("action") not in ACTS:
            continue
        row = (data.get("standing") or {}).get(key(p))
        if row is None:
            new += 1
            continue
        repeats.append(row["since"])
        money = f" {_rs(row['spent'])} spent since" if "spent" in row else ""
        if row.get("contribution") is not None:
            money += f", {_rs(row['contribution'])} attributed contribution (last click)"
        p["pending_since"] = row["since"]
        p["reason"] = f"{p.get('reason') or ''} Still waiting for a person since {row['since']}.{money}".strip()
    run_report["proposals"] = kept
    if dropped:
        run_report["dropped_not_delivering"] = [p.get("entity") for p in dropped]
    if outcome == "action_needed" and acts and not new:
        parts = []
        if repeats:
            parts.append(f"{len(repeats)} earlier recommendation(s) still wait for a person (since {min(repeats)})")
        if dropped:
            parts.append(f"{len(dropped)} dropped: campaigns not delivering")
        return "no_action", "No new recommendation: " + "; ".join(parts) + "."
    return outcome, why
