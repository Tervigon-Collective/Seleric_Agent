"""D-274 Decision ledger: one record, and one conversation thread, per change to a Meta campaign.

A decision is opened when a brief recommends a change, and is *taken* when an approval applies it or a watch sees it
on Meta (a person in Ads Manager, or a new campaign going live). Taken decisions are measured in code at 3, 24 and 72
hours (spend, clicks, orders and sales against the same hours of the 7 days before) and each reading is posted to the
decision's thread, so the impact of every decision can be read later. A recommendation the live account has overtaken
is dropped with the reason. Nothing here calls the model; the worker posts the notes and runs the follow-ups outside
any bot's run cap.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.engine import Connection

from seleric_swarm.services.bots import live_state, tracking
from seleric_swarm.services.bots.tracking import _rs, matched

_log = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
CHECKPOINTS_H = (3, 24, 72)
STALE_AFTER = timedelta(hours=24)  # a recommendation no brief has repeated for this long is dropped
SAME_CHANGE = timedelta(minutes=45)  # an approval and the watch seeing its result are one decision
ORDERS_LAG = timedelta(minutes=90)  # D-280: orders reach the data 40–95 min after their hour; read no sooner
ORDERS_WAIT = timedelta(hours=3)  # ...and wait this long past its hours for their orders before saying pending
VERB = {"cut": "Cut", "raise": "Raise", "pause": "Pause", "resume": "Restart", "launch": "Launch"}


def _num(v: Any) -> float | None:
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def kind_of(p: dict[str, Any]) -> str | None:
    """The kind of change a report proposal asks for, or None when it changes nothing on one campaign."""
    field = " ".join(str(p.get("field") or "").casefold().split())
    action = str(p.get("action") or "").casefold().strip()
    cur, new = _num(p.get("current")), _num(p.get("proposed"))
    if field == "status" or action in ("pause", "resume"):
        if action in ("pause", "resume"):
            return action
        status = str(p.get("proposed") or "").upper()
        return "pause" if status == "PAUSED" else "resume" if status == "ACTIVE" else None
    if "budget" in field and new is not None:
        if new <= 0:
            return "pause"
        if cur is not None and new != cur:
            return "cut" if new < cur else "raise"
    return None


def title(d: dict[str, Any]) -> str:
    what = f"{VERB[d['change']]} {d['campaign_name'] or d['campaign_key']}"
    if d.get("before_value") is not None and d.get("after_value") is not None:
        what += f" · {_rs(float(d['before_value']))} → {_rs(float(d['after_value']))} a day"
    return f"Decision · {what}"


def _event(conn: Connection, decision_id: str, line: str, now: datetime, extra: dict[str, Any] | None = None,
           **sets: Any) -> None:
    cols = "".join(f", {k} = :{k}" for k in sets)
    conn.execute(text(f"""UPDATE bots.decisions SET events = events || CAST(:e AS jsonb), updated_at = :now{cols}
                          WHERE decision_id = :d"""),
                 {"e": json.dumps([{"at": now.isoformat(), "text": line, "posted": False, **(extra or {})}]), "now": now,
                  "d": decision_id, **sets})


def _new(conn: Connection, *, brand_id: int, key: str, name: str, change: str, state: str, now: datetime,
         before: float | None = None, after: float | None = None, taken_by: str | None = None,
         recommended: list[dict[str, Any]] | None = None, line: str, extra: dict[str, Any] | None = None) -> str:
    did = f"dec_{uuid.uuid4().hex[:12]}"
    conn.execute(text("""INSERT INTO bots.decisions(decision_id, brand_id, campaign_key, campaign_name, change, state,
                                                    before_value, after_value, recommended_by, taken_by, taken_at, events,
                                                    created_at, updated_at)
                         VALUES (:d, :b, :k, :n, :c, :s, :bv, :av, CAST(:r AS jsonb), :tb, :ta, CAST(:e AS jsonb), :now, :now)"""),
                 {"d": did, "b": brand_id, "k": key, "n": name, "c": change, "s": state, "bv": before, "av": after,
                  "r": json.dumps(recommended or []), "tb": taken_by, "ta": now if state == "taken" else None,
                  "e": json.dumps([{"at": now.isoformat(), "text": line, "posted": False, **(extra or {})}]), "now": now})
    return did


def _hm(at: datetime) -> str:
    return at.astimezone(IST).strftime("%H:%M")


# ---------------------------------------------------------------- recommended (a brief's proposals)

def recommend(conn: Connection, *, brand_id: int, bot_name: str, run_id: str, report: dict[str, Any] | None,
              now: datetime | None = None) -> int:
    """Open (or add to) a decision for each proposal that names one live campaign. Returns how many were new."""
    now = now or datetime.now(UTC)
    rep = report or {}
    names = {**(live_state.latest(conn, brand_id).get(live_state.CAMPAIGNS) or {}).get("names", {}),
             **((rep.get("live_state") or {}).get(live_state.CAMPAIGNS) or {}).get("names", {})}
    opened = 0
    for p in rep.get("proposals") or []:
        change, key = kind_of(p), matched(str(p.get("entity") or ""), names)
        if not change or not key:
            continue
        cur, new = _num(p.get("current")), _num(p.get("proposed"))
        said = {"run_id": run_id, "bot": bot_name, "at": now.isoformat(), "current": cur, "proposed": new,
                "reason": str(p.get("reason") or "")[:500], "condition": str(p.get("condition") or "")[:300]}
        row = conn.execute(text("""SELECT decision_id, after_value, recommended_by FROM bots.decisions
                                   WHERE brand_id = :b AND campaign_key = :k AND change = :c AND state = 'recommended'"""),
                           {"b": brand_id, "k": key, "c": change}).mappings().first()
        if row is None and rejected_today(conn, brand_id, key, change, now):
            continue
        value = f" {_rs(cur)} → {_rs(new)} a day" if cur is not None and new is not None and change != "pause" else ""
        why = f" Why: {said['reason']}" if said["reason"] else ""
        _replace_others(conn, brand_id, key, change, f"**Replaced** by the {bot_name} bot at {_hm(now)} IST: it now "
                                                     f"recommends {change}{value}.", now)
        if row is None:
            _new(conn, brand_id=brand_id, key=key, name=names.get(key, ""), change=change, state="recommended", now=now,
                 before=cur, after=new if change != "pause" else None, recommended=[said],
                 line=f"**Recommended** by the {bot_name} bot at {_hm(now)} IST: {change}{value}.{why}"
                      + (f" Condition: {said['condition']}." if said["condition"] else ""))
            opened += 1
            continue
        if any(r.get("run_id") == run_id for r in row["recommended_by"]):
            continue
        conn.execute(text("""UPDATE bots.decisions SET recommended_by = recommended_by || CAST(:r AS jsonb),
                                    before_value = :bv, after_value = :av, updated_at = :now WHERE decision_id = :d"""),
                     {"r": json.dumps([said]), "bv": cur, "av": new if change != "pause" else None, "now": now,
                      "d": row["decision_id"]})
        if new is not None and row["after_value"] is not None and abs(float(row["after_value"]) - new) > 1:
            _event(conn, row["decision_id"], f"**Revised** by the {bot_name} bot at {_hm(now)} IST:{value}.{why}", now)
    return opened


def _replace_others(conn: Connection, brand_id: int, key: str, change: str, line: str, now: datetime) -> None:
    """One open recommendation per campaign: the newest brief's change drops any other kind still open on it."""
    for (did,) in conn.execute(text("""SELECT decision_id FROM bots.decisions WHERE brand_id = :b AND campaign_key = :k
                                       AND change <> :c AND state = 'recommended'"""),
                               {"b": brand_id, "k": key, "c": change}).all():
        _event(conn, did, line, now, state="dropped")


def rejected_today(conn: Connection, brand_id: int, key: str, change: str, now: datetime) -> bool:
    """A person rejected this kind of change to this campaign today (IST): briefs do not reopen it until tomorrow."""
    day = now.astimezone(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    return conn.execute(text("""SELECT 1 FROM bots.decisions WHERE brand_id = :b AND campaign_key = :k AND change = :c
                                  AND state = 'dropped' AND updated_at >= :day
                                  AND EXISTS (SELECT 1 FROM jsonb_array_elements(events) e
                                              WHERE e ? 'rejected_by' AND (e->>'at')::timestamptz >= :day) LIMIT 1"""),
                        {"b": brand_id, "k": key, "c": change, "day": day}).first() is not None


def reject(conn: Connection, decision_id: str, approver: str, now: datetime | None = None) -> dict[str, Any]:
    """D-278: a named person turns an open recommendation down; it is dropped and stays down for the rest of the day."""
    now = now or datetime.now(UTC)
    row = conn.execute(text("SELECT state FROM bots.decisions WHERE decision_id = :d FOR UPDATE"), {"d": decision_id}).first()
    if row is None:
        raise LookupError(decision_id)
    if row[0] != "recommended":
        return {"decision_id": decision_id, "state": row[0], "already": True}
    line = f"**Rejected** by {approver} at {_hm(now)} IST. Briefs will not reopen it today."
    conn.execute(text("""UPDATE bots.decisions SET events = events || CAST(:e AS jsonb), state = 'dropped', updated_at = :now
                         WHERE decision_id = :d"""),
                 {"e": json.dumps([{"at": now.isoformat(), "text": line, "posted": False, "rejected_by": approver}]),
                  "now": now, "d": decision_id})
    return {"decision_id": decision_id, "state": "dropped"}


# ---------------------------------------------------------------- taken (approval, or seen on Meta)

def taken(conn: Connection, *, brand_id: int, key: str, name: str, change: str, by: str, line: str,
          before: float | None = None, after: float | None = None, now: datetime | None = None,
          extra: dict[str, Any] | None = None) -> str:
    """Mark the open recommendation for this change as taken, or open a taken decision; one change is recorded once.
    ``extra`` goes on the event that records it (D-280: ``delivery`` marks ads switching off/on, not a decision)."""
    now = now or datetime.now(UTC)
    recent = conn.execute(text("""SELECT decision_id FROM bots.decisions WHERE brand_id = :b AND campaign_key = :k
                                   AND change = :c AND state = 'taken' AND taken_at > :since LIMIT 1"""),
                          {"b": brand_id, "k": key, "c": change, "since": now - SAME_CHANGE}).scalar()
    if recent:
        return recent
    open_ = conn.execute(text("""SELECT decision_id FROM bots.decisions WHERE brand_id = :b AND campaign_key = :k
                                  AND change = :c AND state = 'recommended'"""),
                         {"b": brand_id, "k": key, "c": change}).scalar()
    if open_:
        _event(conn, open_, line, now, extra, state="taken", taken_by=by, taken_at=now, after_value=after)
        return open_
    return _new(conn, brand_id=brand_id, key=key, name=name, change=change, state="taken", now=now, before=before,
                after=after, taken_by=by, line=line, extra=extra)


def observe(conn: Connection, *, brand_id: int, tool: str, before: dict[str, Any], after: dict[str, Any],
            names: dict[str, str], now: datetime | None = None,
            known: dict[str, str] | None = None) -> int:
    """A watch saw the account change: record each budget move, launch, pause or restart as a taken decision.

    ``known`` = names remembered before this check (paused campaigns stay listed). A key that returns to ACTIVE
    after being known is a resume; a brand-new key is a launch.
    """
    now = now or datetime.now(UTC)
    seen = f"seen on Meta by the {_hm(now)} IST check"
    prior = known if known is not None else {}
    if tool == live_state.ADS:  # the ads read names ads; the decision names the campaign
        names = (live_state.latest(conn, brand_id).get(live_state.CAMPAIGNS) or {}).get("names") or {}
    found: list[tuple[str, str, float | None, float | None, str]] = []  # key, change, before, after, line
    delivery = tool == live_state.ADS  # ads switching off/on: shown on the campaign, not followed as a decision
    if tool == live_state.CAMPAIGNS:
        for key in set(before) | set(after):
            b, a = before.get(key), after.get(key)
            if b is None:
                change = "resume" if key in prior else "launch"
                how = "switched back on" if change == "resume" else "new"
                found.append((key, change, None, _num((a or {}).get("daily_budget")),
                              f"**Live**: now active with {_rs(_num(a.get('daily_budget')) or 0)} a day, {how} ({seen})."))
            elif a is None:
                found.append((key, "pause", _num(b.get("daily_budget")), None,
                              f"**Paused** or switched off on Meta ({seen})."))
            else:
                old, new = _num(b.get("daily_budget")), _num(a.get("daily_budget"))
                if old is not None and new is not None and abs(old - new) > 1:
                    found.append((key, "cut" if new < old else "raise", old, new,
                                  f"**Budget changed** on Meta: {_rs(old)} → {_rs(new)} a day ({seen})."))
    elif tool == live_state.ADS:
        then, now_on = live_state.delivering(before), live_state.delivering(after)
        for cid in then - now_on:
            found.append((f"id={cid}", "pause", None, None,
                          f"**Stopped delivering**: its last active ad was paused ({seen})."))
        for cid in now_on - then:
            found.append((f"id={cid}", "resume", None, None, f"**Delivering again**: an ad was switched on ({seen})."))
    for key, change, old, new, line in found:
        taken(conn, brand_id=brand_id, key=key, name=names.get(key, ""), change=change, by="Meta (Ads Manager or API)",
              line=line, before=old, after=new, now=now, extra={"delivery": True} if delivery else None)
    return len(found)


# ---------------------------------------------------------------- upkeep: drop overtaken advice, due follow-ups

def _no_ad_reason(last: dict[str, Any]) -> bool:
    """True when the brief paused because nothing was delivering (premise is stale once an ad is on)."""
    blob = f"{last.get('reason') or ''} {last.get('condition') or ''}".casefold()
    return "no active ad" in blob or "no_ad" in blob


def drop_overtaken(conn: Connection, now: datetime | None = None) -> int:
    """Recommendations the live account has overtaken, or no brief has repeated for a day, are dropped with why.

    ``done`` (already true on Meta — e.g. pause while no ad delivers) must clear Waiting for you the same way
    ``not_running`` / ``changed`` do. A pause filed for \"no active ad\" is also dropped once delivery resumes,
    because that reason no longer matches the live account.
    """
    now = now or datetime.now(UTC)
    dropped = 0
    rows = [dict(r) for r in conn.execute(text("SELECT * FROM bots.decisions WHERE state = 'recommended'")).mappings()]
    lives: dict[int, dict[str, Any]] = {}
    for d in rows:
        last = d["recommended_by"][-1] if d["recommended_by"] else {}
        live = lives.setdefault(d["brand_id"], live_state.latest(conn, d["brand_id"]))
        p = {"entity": d["campaign_name"] or d["campaign_key"], "field": "status" if d["change"] in ("pause", "resume")
             else "daily budget", "current": last.get("current"), "proposed": "PAUSED" if d["change"] == "pause"
             else "ACTIVE" if d["change"] == "resume" else last.get("proposed"),
             "action": d["change"] if d["change"] in ("pause", "resume") else None}
        v = live_state.verdict(p, live, {d["campaign_key"]: d["campaign_name"]})
        read_at = str((live.get(live_state.CAMPAIGNS) or {}).get("checked_at") or "")
        stale_read = bool(v) and read_at > str(last.get("at") or "")
        # already on Meta (pause with no delivering ad, budget already moved, resume already on)
        if stale_read and v["state"] in ("not_running", "changed", "done"):
            _event(conn, d["decision_id"], f"**No longer applies**: {v['note']}", now, state="dropped")
            dropped += 1
            continue
        # pause was for no active ad, but an ad is delivering again — reason is false
        if (stale_read and d["change"] == "pause" and v and v["state"] == "open"
                and _no_ad_reason(last)):
            _event(conn, d["decision_id"],
                   "**No longer applies**: an ad is delivering again; the pause was for no active ad.",
                   now, state="dropped")
            dropped += 1
            continue
        if d["updated_at"] < now - STALE_AFTER:
            _event(conn, d["decision_id"], "**Dropped**: no brief has repeated it for a day and it was not made.", now,
                   state="dropped")
            dropped += 1
    return dropped


def due(conn: Connection, now: datetime | None = None) -> list[dict[str, Any]]:
    """Taken decisions with a follow-up reading due, oldest first. Ads switching off/on are not followed (D-280)."""
    now = now or datetime.now(UTC)
    rows = [dict(r) for r in conn.execute(text("""SELECT * FROM bots.decisions WHERE state = 'taken'
                                                   AND taken_at > :since AND NOT events @> '[{"delivery": true}]'
                                                   ORDER BY taken_at"""),
                                          {"since": now - timedelta(hours=max(CHECKPOINTS_H) + 24)}).mappings()]
    out = []
    for d in rows:
        hours = next((h for h in CHECKPOINTS_H if h not in d["checkpoints"]
                      and d["taken_at"] + timedelta(hours=h) + ORDERS_LAG <= now),
                     None)
        if hours is not None:
            out.append({**d, "hours": hours})
    return out


def hour_slots(start: datetime, end: datetime) -> list[tuple[str, int]]:
    """IST (date, hour) slots from the hour after ``start`` through the last complete hour before ``end``."""
    s = (start.astimezone(IST) + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
    e = end.astimezone(IST).replace(minute=0, second=0, microsecond=0)
    out = []
    while s < e:
        out.append((s.date().isoformat(), s.hour))
        s += timedelta(hours=1)
    return out


# D-280: what orders against the usual mean for each change. A raise or restart should bring more; a cut works when
# orders hold; a pause (the campaign's own orders go to zero) and a launch (no usual) get no verdict.
VERDICT = {"raise": {"above": "working", "below": "not_working", "in line": "no_change"},
           "resume": {"above": "working", "below": "not_working", "in line": "no_change"},
           "cut": {"above": "working", "below": "not_working", "in line": "working"}}


def reading(d: dict[str, Any], series: dict[tuple[str, int], dict[str, float]], slots: list[tuple[str, int]],
            orders_through: tuple[str, int] | None) -> tuple[str, str | None, bool]:
    """One follow-up: (line, verdict, orders complete). The hours since the decision against the same hours of the 7
    days before it; the verdict (working / not_working / no_change, or None) reads orders only once they are in."""
    def total(shift: int) -> dict[str, float]:
        out = {k: 0.0 for k in ("spend", "clicks", "impressions", "orders", "sales")}
        for day, hour in slots:
            slot = series.get(((datetime.fromisoformat(day) - timedelta(days=shift)).date().isoformat(), hour)) or {}
            for k in out:
                out[k] += slot.get(k, 0.0)
        return out

    now, usual = total(0), {k: sum(total(i)[k] for i in range(1, 8)) / 7 for k in ("spend", "clicks", "impressions", "orders", "sales")}
    span = f"{slots[0][1]:02d}:00 {slots[0][0][5:]} – {slots[-1][1]:02d}:59 {slots[-1][0][5:]} IST"
    pending = orders_through is None or slots[-1] > orders_through
    roas = f"{now['sales'] / now['spend']:.2f}×" if now["spend"] and not pending else "—"
    parts = [f"spend {_rs(now['spend'])}" + ("" if d["change"] == "launch" else f" (usual {_rs(usual['spend'])})"),
             f"{int(now['impressions']):,} impressions, {int(now['clicks'])} clicks",
             ("orders pending (order data has not reached these hours yet)" if pending else
              f"{int(now['orders'])} orders, {_rs(now['sales'])} sales, ROAS {roas}"
              + ("" if d["change"] == "launch" else f"; orders {tracking.poisson_read(now['orders'], usual['orders'])}"))]
    if now["impressions"] == 0:
        parts.append("**it delivered nothing in these hours**")
    side = None if pending else tracking.poisson_side(now["orders"], usual["orders"])[0]
    verdict = VERDICT.get(d["change"], {}).get(side) if side else None
    return f"**{d['hours']} h follow-up** ({span}): " + "; ".join(parts) + ".", verdict, not pending


async def measure(mcp: Any, d: dict[str, Any], account: str, now: datetime | None = None) -> tuple[str, str | None, bool]:
    """Read Meta (spend, clicks) and Shopify (orders, sales credited to the campaign) and write the follow-up line."""
    now = now or datetime.now(UTC)
    # the h whole hours after the change's own hour, even when this reading runs late
    slots = hour_slots(d["taken_at"], min(now, d["taken_at"] + timedelta(hours=d["hours"] + 1)))
    if not slots:
        return f"**{d['hours']} h follow-up**: no complete hour since the change yet.", None, True
    since = (datetime.fromisoformat(slots[0][0]) - timedelta(days=7)).date().isoformat()
    until = slots[-1][0]
    cid = live_state.campaign_id(d["campaign_key"]) or ""
    series: dict[tuple[str, int], dict[str, float]] = {}

    def add(when: tuple[str, int], **vals: float) -> None:
        slot = series.setdefault(when, {})
        for k, v in vals.items():
            slot[k] = slot.get(k, 0.0) + v

    for r in await tracking._meta_hourly(mcp, account, since, until, [cid]):
        add((r["date_start"], int(str(r["hourly_stats_aggregated_by_advertiser_time_zone"])[:2])),
            spend=tracking._f(r.get("spend")), impressions=tracking._f(r.get("impressions")), clicks=tracking._f(r.get("clicks")))
    newest: tuple[str, int] | None = None
    try:
        want = tracking._norm(d["campaign_name"])
        for r in await tracking._cube_hourly(mcp, ["total_sales", "payment_orders"], since, until,
                                             ["campaign_name", "ad_platform"], brand_id=d["brand_id"]):
            when = tracking._hour_key(r["order_created_at.hour"])
            # Watermark: any platform (Meta-only would mark hours done while organic is still landing).
            if tracking._f(r.get("payment_orders")) > 0:
                newest = max(newest or when, when)
            if str(r.get("ad_platform") or "").casefold() != "meta":
                continue
            if want and tracking._norm(r.get("campaign_name") or "") == want:
                add(when, sales=tracking._f(r.get("total_sales")), orders=tracking._f(r.get("payment_orders")))
    except Exception as exc:  # orders unread: say pending rather than zero
        _log.warning("decision_orders_failed decision=%s: %s", d["decision_id"], exc)
        newest = None
    # Orders land in late batches: only hours before the newest order seen are complete.
    through = (newest[0], newest[1] - 1) if newest else None
    return reading(d, series, slots, through)


def record_checkpoint(conn: Connection, decision_id: str, hours: int, line: str, now: datetime | None = None,
                      verdict: str | None = None) -> None:
    now = now or datetime.now(UTC)
    _event(conn, decision_id, line, now, {"checkpoint": hours, "verdict": verdict})
    conn.execute(text("UPDATE bots.decisions SET checkpoints = checkpoints || CAST(:h AS jsonb) WHERE decision_id = :d"),
                 {"h": json.dumps([hours]), "d": decision_id})


def unposted(conn: Connection) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(text("""SELECT * FROM bots.decisions
                                                   WHERE events @> '[{"posted": false}]'::jsonb ORDER BY updated_at""")).mappings()]


def mark_posted(conn: Connection, decision_id: str, thread_id: str, count: int) -> None:
    """The first ``count`` unposted events went to the thread."""
    row = conn.execute(text("SELECT events FROM bots.decisions WHERE decision_id = :d FOR UPDATE"), {"d": decision_id}).scalar()
    left = count
    for e in row:
        if not e.get("posted") and left > 0:
            e["posted"], left = True, left - 1
    conn.execute(text("UPDATE bots.decisions SET events = CAST(:e AS jsonb), thread_id = :t WHERE decision_id = :d"),
                 {"e": json.dumps(row), "t": thread_id, "d": decision_id})


def for_runs(conn: Connection, runs: list[dict[str, Any]]) -> dict[str, str]:
    """run_id:campaign_key:change -> thread id, so a run's recommendations can link to their decision threads."""
    ids = [r["run_id"] for r in runs]
    if not ids:
        return {}
    out: dict[str, str] = {}
    for r in conn.execute(text("""SELECT d.campaign_key, d.change, d.thread_id, x->>'run_id' AS run_id
                                  FROM bots.decisions d, jsonb_array_elements(d.recommended_by) x
                                  WHERE d.thread_id IS NOT NULL AND x->>'run_id' = ANY(:ids)"""), {"ids": ids}).mappings():
        out[f"{r['run_id']}:{r['campaign_key']}:{r['change']}"] = r["thread_id"]
    return out


# ---------------------------------------------------------------- read side (Marketing pages, D-278)

def _resolve(conn: Connection, d: dict[str, Any], names: dict[str, str]) -> dict[str, Any] | None:
    """The run and proposal index behind an open recommendation, so Approve can run it from the newest brief."""
    for said in reversed(d["recommended_by"] or []):
        run = conn.execute(text("SELECT bot_id, report FROM bots.runs WHERE run_id = :r"),
                           {"r": said.get("run_id")}).mappings().first()
        if not run:
            continue
        rep = run["report"] or {}
        known = {**names, **((rep.get("live_state") or {}).get(live_state.CAMPAIGNS) or {}).get("names", {})}
        for i, p in enumerate(rep.get("proposals") or []):
            if kind_of(p) == d["change"] and matched(str(p.get("entity") or ""), known) == d["campaign_key"]:
                return {"run_id": said["run_id"], "bot_id": run["bot_id"], "index": i, "proposal": p}
    return None


def ledger(conn: Connection, days: int = 3, now: datetime | None = None) -> dict[str, Any]:
    """Every open recommendation, and what was taken or dropped in the last ``days``, with live campaign budgets."""
    now = now or datetime.now(UTC)
    since = now - timedelta(days=days)
    rows = [dict(r) for r in conn.execute(text("""SELECT * FROM bots.decisions
                                                   WHERE state = 'recommended' OR updated_at > :since
                                                   ORDER BY updated_at DESC"""), {"since": since}).mappings()]
    lives: dict[int, dict[str, Any]] = {}
    campaigns: dict[str, dict[str, Any]] = {}
    out = []
    for d in rows:
        live = lives.get(d["brand_id"])
        if live is None:
            live = lives[d["brand_id"]] = live_state.latest(conn, d["brand_id"])
            read = live.get(live_state.CAMPAIGNS) or {}
            for key, row in (read.get("rows") or {}).items():
                campaigns[key] = {"key": key, "name": (read.get("names") or {}).get(key, ""), "brand_id": d["brand_id"],
                                  "daily_budget": _num(row.get("daily_budget")), "status": row.get("effective_status"),
                                  "delivering": row.get("delivering"), "checked_at": read.get("checked_at")}
        names = (live.get(live_state.CAMPAIGNS) or {}).get("names") or {}
        item = {k: d[k] for k in ("decision_id", "brand_id", "campaign_key", "campaign_name", "change", "state",
                                  "taken_by", "thread_id", "events", "recommended_by")}
        item.update(before_value=_num(d["before_value"]), after_value=_num(d["after_value"]),
                    checkpoints=sorted(d["checkpoints"] or []), taken_at=d["taken_at"].isoformat() if d["taken_at"] else None,
                    created_at=d["created_at"].isoformat(), updated_at=d["updated_at"].isoformat())
        if not item["campaign_name"]:
            item["campaign_name"] = names.get(d["campaign_key"], "")
        if d["state"] == "recommended":
            src = _resolve(conn, d, names)
            item["source"] = src
            item["live"] = live_state.verdict(src["proposal"], live, {d["campaign_key"]: item["campaign_name"]}) if src else None
        out.append(item)
    if not lives:  # no decisions in the window: still show the budgets of every brand a bot watches
        for (bid,) in conn.execute(text("SELECT DISTINCT brand_id FROM bots.bots")):
            read = live_state.latest(conn, bid).get(live_state.CAMPAIGNS) or {}
            for key, row in (read.get("rows") or {}).items():
                campaigns[key] = {"key": key, "name": (read.get("names") or {}).get(key, ""), "brand_id": bid,
                                  "daily_budget": _num(row.get("daily_budget")), "status": row.get("effective_status"),
                                  "delivering": row.get("delivering"), "checked_at": read.get("checked_at")}
    return {"decisions": out, "campaigns": list(campaigns.values()), "server_time": now.isoformat()}
