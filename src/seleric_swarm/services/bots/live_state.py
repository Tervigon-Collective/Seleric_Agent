"""What is actually running on Meta, and whether a recommendation still fits it (D-274).

A Meta campaign can say ACTIVE while every ad under it is paused: it then spends nothing, and a budget change on it
means nothing. An ad's effective_status is ACTIVE only when the ad, its ad set and its campaign are all on, so a
campaign *delivers* exactly when at least one of its ads can serve (ACTIVE, or WITH_ISSUES: live with a problem).
Recommendations are checked against this (and against the budget they were written for) before anyone is asked to
approve them, and again on a fresh read at approval, so a change already made, overtaken or pointless is never offered.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from seleric_swarm.services.bots.tracking import _rs, matched

CAMPAIGNS = "meta_campaigns_list"
ADS = "meta_ads_list"
TOLERANCE = 1.0  # rupees: Meta stores paise, briefs write whole rupees


def campaign_id(key: str) -> str | None:
    """The campaign a row key belongs to: 'id=…' for a campaign row, 'campaign_id=…' inside an ad or ad set row."""
    parts = dict(p.split("=", 1) for p in str(key).split(",") if "=" in p)
    return parts.get("campaign_id") or parts.get("id")


# An ad in either state can serve (WITH_ISSUES = live with a problem); when unsure, a campaign counts as running.
SERVING = ["ACTIVE", "WITH_ISSUES"]


def delivering(ad_rows: dict[str, dict[str, Any]]) -> set[str]:
    """Campaign ids with at least one ad that can serve (rows of meta_ads_list read with status SERVING)."""
    return {str(r.get("campaign_id") or campaign_id(k)) for k, r in ad_rows.items()
            if str(r.get("effective_status") or "ACTIVE").upper() in SERVING}


WATCH_SKEW_S = 15 * 60  # campaign + ads reads farther apart than this must not invent delivering


def annotate(snap: dict[str, Any]) -> dict[str, Any]:
    """Add ``delivering`` to each campaign row when the ads read is present and fresh enough to pair with it."""
    camp, ad = snap.get(CAMPAIGNS) or {}, snap.get(ADS) or {}
    camps, ads = camp.get("rows"), ad.get("rows")
    if camps is None or ads is None:
        return snap
    # Watch-store ages only: a single brief snapshot has no checked_at and always pairs. Mismatched watch ages
    # leave delivering unset rather than mix a fresh ACTIVE list with stale ads (or vice versa).
    c_at, a_at = camp.get("checked_at"), ad.get("checked_at")
    if c_at and a_at:
        try:
            from datetime import datetime
            t0 = datetime.fromisoformat(str(c_at).replace("Z", "+00:00"))
            t1 = datetime.fromisoformat(str(a_at).replace("Z", "+00:00"))
            if abs((t0 - t1).total_seconds()) > WATCH_SKEW_S:
                return snap
        except (TypeError, ValueError):
            return snap
    live = delivering(ads)
    for key, row in camps.items():
        row["delivering"] = campaign_id(key) in live
    return snap


def latest(conn: Connection, brand_id: int) -> dict[str, Any]:
    """The newest *good* watch reads of this brand's campaigns and ads: {tool: {rows, names, checked_at}}.

    Skips failed checks (error set): those keep stale rows but bump checked_at, which would look fresh and wrong.
    """
    out: dict[str, Any] = {}
    for r in conn.execute(text("""
            SELECT t.config->>'tool' AS tool, t.state FROM bots.triggers t JOIN bots.bots b ON b.bot_id = t.bot_id
            WHERE t.kind = 'watch' AND t.enabled AND b.brand_id = :b AND t.config->>'tool' IN (:c, :a)
              AND t.state ? 'rows'
              AND (t.state->>'error' IS NULL OR t.state->>'error' = '')
            ORDER BY t.state->>'checked_at'"""),
            {"b": brand_id, "c": CAMPAIGNS, "a": ADS}).mappings():
        out[r["tool"]] = {"rows": r["state"].get("rows") or {}, "names": r["state"].get("names") or {},
                          "checked_at": r["state"].get("checked_at")}
    return annotate(out)


def _num(v: Any) -> float | None:
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def _is_pause(p: dict[str, Any]) -> bool:
    field, proposed = " ".join(str(p.get("field") or "").casefold().split()), p.get("proposed")
    action = str(p.get("action") or "").casefold()
    return action == "pause" or (field == "status" and str(proposed or "").upper() == "PAUSED") \
        or ("budget" in field and _num(proposed) == 0)


def _is_resume(p: dict[str, Any]) -> bool:
    field = " ".join(str(p.get("field") or "").casefold().split())
    action = str(p.get("action") or "").casefold()
    return action == "resume" or (field == "status" and str(p.get("proposed") or "").upper() == "ACTIVE")


def verdict(p: dict[str, Any], live: dict[str, Any], names: dict[str, str] | None = None) -> dict[str, Any] | None:
    """Where one recommendation stands against the live state, or None when it names no campaign we can see.

    ``state``: open (still applies), done (live already shows it), changed (the value moved since it was written),
    not_running (the campaign delivers nothing now / delivery unknown). ``names`` = the campaign names known when it
    was written, so a campaign paused since (gone from the ACTIVE list) is still found.
    """
    camps = live.get(CAMPAIGNS) or {}
    rows = camps.get("rows")
    if rows is None:
        return None
    key = matched(str(p.get("entity") or ""), {**(names or {}), **(camps.get("names") or {})})
    if not key:
        return None
    row, at = rows.get(key), camps.get("checked_at")
    return {**_judge(p, row, at), "key": key}


def _judge(p: dict[str, Any], row: dict[str, Any] | None, at: Any) -> dict[str, Any]:
    # Absent from ACTIVE = fully off. Resume is open; pause is done; anything else is pointless.
    if row is None:
        if _is_pause(p):
            return {"state": "done", "note": "Already not running on Meta: the campaign is no longer active.",
                    "checked_at": at}
        if _is_resume(p):
            return {"state": "open", "checked_at": at}
        return {"state": "not_running",
                "note": "Not running now: the campaign is no longer active, so this change would do nothing.",
                "checked_at": at}
    # ACTIVE row without ``delivering`` (ads read missing / age skew): fail closed — never invent "on".
    if "delivering" not in row:
        return {"state": "not_running",
                "note": "Cannot tell if ads are delivering (campaign/ads reads out of sync); try again.",
                "checked_at": at}
    is_on = bool(row["delivering"])
    if not is_on:
        why = "none of its ads is active"
        if _is_pause(p):
            return {"state": "done", "note": f"Already not running on Meta: {why}.", "checked_at": at}
        if _is_resume(p):
            return {"state": "open", "checked_at": at}
        return {"state": "not_running", "note": f"Not running now: {why}, so this change would do nothing.",
                "checked_at": at}
    if _is_resume(p):
        return {"state": "done", "note": "Already delivering on Meta.", "checked_at": at}
    field = " ".join(str(p.get("field") or "").casefold().split())
    if "budget" in field:
        now = _num(row.get("lifetime_budget" if field.startswith("lifetime") else "daily_budget"))
        cur, prop = _num(p.get("current")), _num(p.get("proposed"))
        if now is not None and prop is not None and abs(now - prop) <= TOLERANCE:
            return {"state": "done", "note": f"Already at {_rs(now)} on Meta.", "checked_at": at, "live": now}
        if now is not None and cur is not None and abs(now - cur) > TOLERANCE:
            return {"state": "changed", "checked_at": at, "live": now,
                    "note": f"The budget is now {_rs(now)}, not the {_rs(cur)} this was written for; ask again."}
    return {"state": "open", "checked_at": at}


def check_runs(conn: Connection, runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each run's report proposals with a ``live`` verdict, from the brand's newest watch reads (no Meta call here)."""
    by_brand: dict[int, dict[str, Any]] = {}
    for run in runs:
        rep = run.get("report") or {}
        if not rep.get("proposals") or run.get("brand_id") is None:
            continue
        live = by_brand.get(run["brand_id"])
        if live is None:
            live = by_brand[run["brand_id"]] = latest(conn, run["brand_id"])
        names = ((rep.get("live_state") or {}).get(CAMPAIGNS) or {}).get("names") or {}
        read_at, written = str((live.get(CAMPAIGNS) or {}).get("checked_at") or ""), run.get("finished_at")
        if written and read_at < (written.isoformat() if hasattr(written, "isoformat") else str(written)):
            continue  # the last watch read is older than the brief: it cannot judge it yet
        rep["proposals"] = [{**p, "live": verdict(p, live, names)} for p in rep["proposals"]]
    return runs
