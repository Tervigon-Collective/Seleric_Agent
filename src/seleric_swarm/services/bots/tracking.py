"""D-268: an hourly brief checks the previous brief's decisions against what actually changed on the live accounts.

A schedule with ``snapshot`` specs (live read tools + the fields to watch, the same shape as a watch trigger) reads
them in code before the run, keeps the result on the run's report (``live_state``), and hands the bot the previous
brief's decisions plus the field-level diff since then. The bot only classifies and measures impact; what changed is
decided here, not by the model.
"""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.engine import Connection

from seleric_swarm.services.bots import schedule

IST = ZoneInfo("Asia/Kolkata")
WINDOW = timedelta(hours=3)  # an older brief is not "the last hour's" decisions
MAX_CHANGES = 80


async def snapshot(mcp: Any, specs: list[dict[str, Any]]) -> dict[str, Any]:
    """{tool: {rows, names, error}} for each spec; rows None when the read failed or came back paged."""
    from seleric_swarm.agent.mcp_toolset import _execute

    out: dict[str, Any] = {}
    for spec in specs:
        payload, is_err = await _execute(mcp, spec["tool"], dict(spec.get("args") or {}))
        error = None
        if is_err:
            error = str(payload.get("error") if isinstance(payload, dict) else payload)[:300]
        elif schedule.truncated(payload):
            error = "result has more pages than one call returns"
        rows = None if error else schedule.project(payload, list(spec["fields"]))
        if rows is None and not error:
            error = "not a row list"
        data = [r for r in (payload.get("data") or []) if isinstance(r, dict)] if rows is not None else []
        names = {schedule._row_key(r): str(r.get("name") or "") for r in data}
        times = {schedule._row_key(r): r.get("updated_time") for r in data if r.get("updated_time")}
        out[spec["tool"]] = {"rows": rows, "names": names, "times": times, "error": error}
    from seleric_swarm.services.bots.live_state import annotate  # live_state imports this module's matcher

    return annotate(out)


def previous(conn: Connection, bot_id: str, run_id: str, now: datetime | None = None) -> dict[str, Any] | None:
    """This bot's latest finished scheduled brief within WINDOW (any of its schedules: 09:00 feeds 10:15)."""
    row = conn.execute(text("""SELECT run_id, finished_at, report FROM bots.runs
                               WHERE bot_id = :b AND run_id <> :r AND trigger_kind = 'cron'
                                 AND status IN ('completed', 'partial') AND finished_at > :since
                               ORDER BY finished_at DESC LIMIT 1"""),
                       {"b": bot_id, "r": run_id, "since": (now or datetime.now(UTC)) - WINDOW}).mappings().first()
    return dict(row) if row else None


def diff(before: dict[str, Any] | None, after: dict[str, Any]) -> list[str]:
    """Plain-language changes per tool; a side that could not be read says so instead of inventing 'no change'."""
    lines: list[str] = []
    for tool, now in after.items():
        then = (before or {}).get(tool) or {}
        if now.get("rows") is None or then.get("rows") is None:
            why = now.get("error") or then.get("error") or "no snapshot from the previous brief"
            lines.append(f"{tool}: cannot compare ({why}).")
            continue
        moved = schedule.changes(then["rows"], now["rows"], {**then.get("names", {}), **now.get("names", {})})
        lines += [f"{tool}: {m}" for m in moved[:MAX_CHANGES]] or [f"{tool}: no change in the watched fields."]
        if len(moved) > MAX_CHANGES:
            lines.append(f"{tool}: … {len(moved) - MAX_CHANGES} more changes not listed.")
    return lines


def block(prev: dict[str, Any] | None, live: dict[str, Any]) -> str:
    """The text the run is given: the previous decisions and the live diff, or why there is nothing to track."""
    if prev is None:
        return ("Decision tracking: no earlier brief in the last 3 hours, so there are no decisions to check yet. Say so "
                "on the tracking page and start the ledger with this brief's decisions.")
    rep = prev.get("report") or {}
    at = prev["finished_at"].astimezone(IST).strftime("%H:%M")
    decisions = [{k: p.get(k) for k in ("entity", "action", "field", "current", "proposed", "condition", "reason")}
                 for p in rep.get("proposals") or []]
    if "proposals" not in rep:
        decisions = "could not be read from that brief's answer, so none are tracked (say so; do not write 0)"
    changes = diff(rep.get("live_state"), live)
    fields = ", ".join(sorted({f for t in live.values() for r in (t.get("rows") or {}).values() for f in r}))
    return (f"Decision tracking (computed in code, not by you): your previous brief finished at {at} IST "
            f"(run {prev['run_id']}). Its headline: {rep.get('headline') or 'not recorded'}.\n"
            f"Its decisions, as extracted from that brief: {json.dumps(decisions, ensure_ascii=False)}\n"
            f"Live changes between {at} IST and now (fields: {fields or 'none'}; budgets in rupees):\n- "
            + "\n- ".join(changes))


# ---------------------------------------------------------------- impact (D-268, owner: "detailed accurate impact")
# Every figure below is read and computed here; the bot copies the table and explains it.

LOOKBACK_DAYS = 7
MAX_ENTITIES = 25
META_ALL = "All Meta campaigns"


def _norm(name: str) -> str:
    return " ".join(str(name or "").casefold().split())


def _squash(name: str) -> str:
    """Letters and digits only: 'CrabDash Toy, 1 Dec' and 'TH-284-CRABDASH TOY-1DEC' meet as ...crabdashtoy1dec."""
    return "".join(ch for ch in str(name or "").casefold() if ch.isalnum())


def matched(entity: str, names: dict[str, str]) -> str | None:
    """The live campaign a decision names: exact name first, else the ONE name that contains it or is contained in it
    (letters and digits only). Two candidates → None: never guess which campaign a decision meant."""
    want = _squash(entity)
    if len(want) < 4:
        return None
    exact = [k for k, n in names.items() if _squash(n) == want]
    if exact:
        return exact[0]
    near = [k for k, n in names.items() if len(_squash(n)) >= 4 and (_squash(n) in want or want in _squash(n))]
    return near[0] if len(near) == 1 else None


def poisson_side(observed: float, expected: float) -> tuple[str | None, float]:
    """("below" | "above" | "in line", chance) for orders against what the same hours usually bring; None when the
    usual is under one order, too few to judge. A sample this small only supports this coarse read."""
    if expected < 1:
        return None, 1.0
    k = int(round(observed))
    cdf = sum(math.exp(-expected) * expected ** i / math.factorial(i) for i in range(k + 1))
    low, high = cdf, 1 - cdf + math.exp(-expected) * expected ** k / math.factorial(k)
    return ("below", low) if low < 0.1 else ("above", high) if high < 0.1 else ("in line", 1.0)


def poisson_read(observed: float, expected: float) -> str:
    side, chance = poisson_side(observed, expected)
    k = int(round(observed))
    if side is None:
        return f"too few to judge (usual {expected:.1f} in these hours)"
    if side == "in line":
        return f"in line ({k} vs {expected:.1f} usual)"
    return f"{side} normal ({k} vs {expected:.1f} usual; chance this {'low' if side == 'below' else 'high'} ≤ {chance:.0%})"


def windows(start: datetime, now: datetime) -> tuple[list[int], list[int], bool]:
    """(after hours, before hours, partial) on today's IST clock. After = the hour the decision/change fell in through
    the last complete hour; before = as many hours just before it. Only the current hour → it, flagged partial."""
    s, n = start.astimezone(IST), now.astimezone(IST)
    first, last = s.hour if s.date() == n.date() else 0, n.hour - 1
    partial = last < first
    after = [n.hour] if partial else list(range(first, last + 1))
    before = list(range(max(0, after[0] - len(after)), after[0]))
    return after, before, partial


def _sum(series: dict[tuple[str, int], dict[str, float]], days: list[str], hours: list[int]) -> dict[str, float]:
    out = {k: 0.0 for k in ("spend", "impressions", "clicks", "orders", "sales")}
    for d in days:
        for h in hours:
            for k, v in (series.get((d, h)) or {}).items():
                out[k] = out.get(k, 0.0) + v
    if len(days) > 1:
        out = {k: v / len(days) for k, v in out.items()}
    return out


def _rs(v: float) -> str:
    """₹ with Indian grouping, whole rupees."""
    neg, n = v < 0, str(int(round(abs(v))))
    head, tail = n[:-3], n[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    body = ",".join([g for g in [head, *groups] if g] + [tail]) if head or groups else tail
    return ("−" if neg else "") + "₹" + body


def _pct(a: float, b: float) -> str:
    return "—" if not b else f"{(a - b) / b:+.0%}"


def measure(series: dict[tuple[str, int], dict[str, float]], today: str, past: list[str], after: list[int],
            before: list[int]) -> dict[str, Any]:
    now = _sum(series, [today], after)
    return {"now": now, "before": _sum(series, [today], before) if before else None,
            "yesterday": _sum(series, past[:1], after), "avg7": _sum(series, past, after)}


def describe(name: str, change: str, m: dict[str, Any], hours: str, decision: dict[str, Any] | None,
             no_orders: str = "") -> tuple[str, str]:
    """One table row and one reading line. ``no_orders`` = why orders cannot be read for these hours; never shown as 0."""
    a, y, w, b = m["now"], m["yesterday"], m["avg7"], m["before"]
    cpc = _rs(a["spend"] / a["clicks"]) if a["clicks"] else "—"
    orders = "pending" if no_orders else f"{int(a['orders'])} ({w['orders']:.1f})"
    row = (f"| {name} | {change} | {hours} | {_rs(a['spend'])} | {_pct(a['spend'], b['spend']) if b else '—'} | "
           f"{_pct(a['spend'], y['spend'])} | {int(a['clicks'])} | {cpc} | {orders} | "
           f"{'pending' if no_orders else _rs(a['sales'])} |")
    said = ["orders: " + (no_orders or poisson_read(a["orders"], w["orders"]))]
    cur, prop = _amount((decision or {}).get("current")), _amount((decision or {}).get("proposed"))
    if change == "none" and cur and prop is not None and prop < cur:
        said.append(f"change not made: about {_rs(a['spend'] * (1 - prop / cur))} spent that it would have saved")
    return row, f"**{name}**: " + "; ".join(said) + "."


HEAD = ("| Campaign | Live change | Hours (IST) | Spend | vs hours before | vs same hours yday | Clicks | CPC | "
        "Orders (usual) | Sales |\n|---|---|---|---:|---:|---:|---:|---:|---:|---:|")
HOW = ("**How to read:** Meta campaigns only. Hours are IST, from the last brief (or Meta's own change time) to the "
       "last complete hour; (part) = the current hour so far, its comparisons pro-rated to the same minutes. Spend, "
       "clicks and CPC are live from Meta (may be revised). Orders and sales are Shopify orders credited to the "
       "campaign (sales incl. GST); (usual) = the 7-day average for the same hours; 'pending' = order data, which "
       "arrives hours late, has not reached those hours yet (not zero orders).")


def _hour_key(stamp: str) -> tuple[str, int]:
    return stamp[:10], int(stamp[11:13])


def _amount(v: Any) -> float | None:
    """A budget in rupees, or None for a status value (a pause proposes "PAUSED") or nothing."""
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _f(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


async def _meta_hourly(mcp: Any, account: str, since: str, until: str, ids: list[str] | None) -> list[dict[str, Any]]:
    from seleric_swarm.agent.mcp_toolset import _execute

    args: dict[str, Any] = {"object_id": account, "account_id": account, "hourly": True, "time_increment": "1",
                            "fields": ["campaign_id", "spend", "impressions", "clicks"],
                            "time_range": {"since": since, "until": until}, "limit": 500}
    if ids is not None:
        args |= {"level": "campaign", "filtering": [{"field": "campaign.id", "operator": "IN", "value": ids}]}
    rows: list[dict[str, Any]] = []
    for _ in range(30):  # pages of 500
        payload, err = await _execute(mcp, "meta_insights_live", args)
        if err or not isinstance(payload, dict) or payload.get("success") is False:
            raise RuntimeError(str(payload.get("error") if isinstance(payload, dict) else payload)[:200])
        rows += [r for r in payload.get("data") or [] if isinstance(r, dict)]
        paging = payload.get("paging") or {}
        if not paging.get("has_next") or not paging.get("after"):
            return rows
        args["after"] = paging["after"]
    raise RuntimeError("more than 30 pages")


async def _cube_hourly(mcp: Any, measures: list[str], since: str, until: str, dims: list[str] | None = None,
                       filters: list[dict[str, Any]] | None = None, *, brand_id: str | int) -> list[dict[str, Any]]:
    from seleric_swarm.agent.mcp_toolset import _execute

    args: dict[str, Any] = {"measures": measures, "time_range": {"start": since, "end": until}, "granularity": "hour",
                            "brand_id": str(brand_id)}
    args |= {k: v for k, v in (("dimensions", dims), ("filters", filters)) if v}
    payload, err = await _execute(mcp, "metrics_query", args)
    if err or not isinstance(payload, dict) or not isinstance(payload.get("rows"), list):
        raise RuntimeError(str(payload.get("error") if isinstance(payload, dict) else payload)[:200])
    return payload["rows"]


def _moved(field: str, old: Any, new: Any) -> str:
    """'daily budget ₹4,000→₹3,000' / 'status ACTIVE→PAUSED' for the table."""
    if "budget" in field:
        def show(v: Any) -> str:
            return "none" if v in (None, "") else _rs(_f(v))
        return f"{field.replace('_', ' ')} {show(old)}→{show(new)}"
    if field == "delivering":
        return "ads stopped delivering" if old and not new else "ads started delivering"
    return f"{field.replace('effective_', '').replace('_', ' ')} {old}→{new}"


def _changed_keys(before: dict[str, Any] | None, after: dict[str, Any] | None) -> dict[str, str]:
    """key -> what changed, from the same rows diff() reads."""
    b, a = (before or {}).get("rows") or {}, (after or {}).get("rows") or {}
    out = {}
    for key in set(a) | set(b):
        if key not in b:
            out[key] = "new campaign"
        elif key not in a:
            out[key] = "paused / removed"
        else:
            moved = [_moved(f, b[key].get(f), a[key].get(f)) for f in a[key] if b[key].get(f) != a[key].get(f)]
            if moved:
                out[key] = ", ".join(moved)
    return out


async def impact(mcp: Any, prev: dict[str, Any] | None, live: dict[str, Any], account: str,
                 now: datetime | None = None, *, brand_id: str | int) -> tuple[str, dict[str, Any]]:
    """PDF-ready markdown impact block (Meta only) for the previous brief's decisions and every live change since,
    plus its data. A failed Meta read raises: the caller writes 'Impact not measured' rather than zeros."""
    if prev is None:
        return "", {}
    now = (now or datetime.now(UTC)).astimezone(IST)
    today = now.date()
    past = [(today - timedelta(days=i)).isoformat() for i in range(1, LOOKBACK_DAYS + 1)]
    since, until = past[-1], today.isoformat()
    rep = prev.get("report") or {}
    meta_now = live.get("meta_campaigns_list") or {}
    meta_then = (rep.get("live_state") or {}).get("meta_campaigns_list")
    names: dict[str, str] = {**((meta_then or {}).get("names") or {}), **(meta_now.get("names") or {})}
    changed = _changed_keys(meta_then, meta_now) if meta_then and meta_now.get("rows") is not None else {}
    picked: dict[str, dict[str, Any] | None] = {k: None for k in changed}
    loose: list[dict[str, Any]] = []  # decisions on no Meta campaign (account call, anything else)
    for d in rep.get("proposals") or []:
        key = matched(str(d.get("entity") or ""), names)
        if key:
            picked[key] = d
        else:
            loose.append(d)
    keys = list(picked)[:MAX_ENTITIES]
    series: dict[str, dict[tuple[str, int], dict[str, float]]] = {}

    def add(entity: str, when: tuple[str, int], **vals: float) -> None:
        slot = series.setdefault(entity, {}).setdefault(when, {})
        for k, v in vals.items():
            slot[k] = slot.get(k, 0.0) + v

    for entity, ids in ((None, [k.split("=", 1)[1] for k in keys]), (META_ALL, None)):
        if entity is None and not ids:
            continue
        for r in await _meta_hourly(mcp, account, since, until, ids):
            when = (r["date_start"], int(str(r["hourly_stats_aggregated_by_advertiser_time_zone"])[:2]))
            add(entity or f"id={r['campaign_id']}", when, spend=_f(r.get("spend")),
                impressions=_f(r.get("impressions")), clicks=_f(r.get("clicks")))
    sales_ok, notes = True, []
    # Orders load in late batches. Watermark = newest order hour today across *all* platforms (Meta-only would mark
    # hours complete while Shopify organic is still landing). Series values stay Meta-attributed.
    newest = -1
    by_name = {_norm(names[k]): k for k in keys}
    try:
        for r in await _cube_hourly(mcp, ["total_sales", "payment_orders"], since, until,
                                    ["campaign_name", "ad_platform"], brand_id=brand_id):
            when = _hour_key(r["order_created_at.hour"])
            if when[0] == until and _f(r.get("payment_orders")) > 0:
                newest = max(newest, when[1])
            if str(r.get("ad_platform") or "").casefold() != "meta":
                continue
            vals = {"sales": _f(r.get("total_sales")), "orders": _f(r.get("payment_orders"))}
            add(META_ALL, when, **vals)
            if key := by_name.get(_norm(r.get("campaign_name") or "")):
                add(key, when, **vals)
    except Exception as exc:
        sales_ok = False
        notes.append(f"Shopify orders unavailable ({type(exc).__name__}: {exc}); orders and sales read n/a.")

    rows, lines, data = [], [], {}

    def one(entity: str, label: str, change: str, decision: dict[str, Any] | None, start: datetime) -> None:
        after, before, partial = windows(start, now)
        m = measure(series.get(entity, {}), today.isoformat(), past, after, before)
        hours = f"{after[0]:02d}:00–{after[-1]:02d}:59"
        if partial:  # only part of the current hour has happened: compare it with the same share of the baselines
            frac = max(now.minute, 1) / 60
            hours = f"{after[0]:02d}:00–{after[0]:02d}:{now.minute:02d} (part)"
            m = {k: (v if k == "now" or v is None else {f: x * frac for f, x in v.items()}) for k, v in m.items()}
        no_orders = ("not available (Shopify read failed)" if not sales_ok else
                     "" if after[-1] < newest else "pending, order data has not reached these hours yet")
        row, said = describe(label, change, m, hours, decision, no_orders)
        rows.append(row)
        lines.append(said)
        data[label] = {"hours": hours, "change": change, **m}

    start_default = prev["finished_at"]
    one(META_ALL, META_ALL, "—", next((d for d in loose if _norm(str(d.get("entity"))).startswith("account")), None),
        start_default)
    for key in keys:
        start = start_default
        if key in changed and (meta_now.get("times") or {}).get(key):
            try:
                # Never start before the previous brief (that pulled in up to 3h of pre-decision spend). If Meta's
                # updated_time is after the brief, measure from the change; otherwise from the brief.
                when = datetime.strptime(meta_now["times"][key], "%Y-%m-%dT%H:%M:%S%z")
                start = max(start_default, when)
            except ValueError:
                pass
        one(key, names.get(key) or key, changed.get(key, "none"), picked[key], start)
    for d in loose:
        if not _norm(str(d.get("entity"))).startswith("account"):
            lines.append(f"**{d.get('entity')}**: no Meta campaign by this name; not tracked.")
    text_out = HEAD + "\n" + "\n".join(rows) + "\n\n" + "\n".join("- " + ln for ln in lines) + "\n\n" + HOW
    if notes:
        text_out += "\n\n" + " ".join(notes)
    return text_out, {"sales_ok": sales_ok, "notes": notes, "entities": data}


# ---------------------------------------------------------------- decision status (2026-12-07: the model miscounted)
# The status of each previous decision and the summary line are decided here from the two Meta snapshots, not by the
# model. Snapshots list ACTIVE campaigns only, so "absent" = paused or removed. D-274: a campaign can stay ACTIVE while
# every ad is off — ``delivering`` on the row is the real on/off; treat not-delivering like absent.

STATUSES = ("Implemented", "Partly implemented", "Not implemented", "Hold kept", "Overtaken", "Cannot verify")


def _action(d: dict[str, Any]) -> str:
    """The decision's action; briefs stored before the action field get it from their two values."""
    action, cur, prop = str(d.get("action") or "other"), d.get("current"), d.get("proposed")
    if action == "other" and cur is not None and prop is not None and _f(prop) != _f(cur):
        return "increase" if _f(prop) > _f(cur) else "reduce"
    return action


def _delivering(row: dict[str, Any] | None) -> bool:
    """Whether the campaign can spend now. Missing ``delivering`` (older snapshots) → present means on."""
    if row is None:
        return False
    if "delivering" in row:
        return bool(row["delivering"])
    return True


def _live_label(then: dict[str, Any] | None, now: dict[str, Any] | None, changed: str | None) -> str:
    """What Meta actually shows for this campaign: prefer the field diff; else the live delivery/budget fact."""
    if changed:
        return changed
    if now is None:
        return "paused / removed"
    if not _delivering(now):
        then_on = _delivering(then)
        return "ads stopped delivering" if then_on else "ads not delivering"
    budget = now.get("daily_budget")
    if budget not in (None, ""):
        return f"still {_rs(_f(budget))}"
    return "none"


def status_of(action: str, then: dict[str, Any] | None, now: dict[str, Any] | None,
              proposed: float | None, current: float | None) -> str:
    """One decision against the live rows of its campaign before (``then``) and now (None / not delivering = off)."""
    action = _action({"action": action, "current": current, "proposed": proposed})
    then_on, now_on = _delivering(then), _delivering(now)
    # Budget maths use the row when the campaign was listed; delivery decides on/off (D-274).
    if action == "pause":
        return "Implemented" if not now_on else "Not implemented"
    if action == "resume":
        return "Implemented" if now_on else "Not implemented"
    budget = (lambda r: _f(r.get("daily_budget")) if r and r.get("daily_budget") not in (None, "") else None)  # noqa: E731
    b0, b1 = budget(then), budget(now)
    same = then_on == now_on and b0 == b1
    if action in ("keep", "watch"):
        return "Hold kept" if same else "Overtaken"
    if action not in ("increase", "reduce"):
        return "Cannot verify"
    if not now_on:
        return "Overtaken"  # paused / ads off instead of a budget change
    if b0 is None or b1 is None:
        return "Cannot verify"  # lifetime budget, or the campaign was not active at the last brief
    if proposed is not None and abs(b1 - proposed) < 0.5:
        return "Implemented"  # at the target, even when it was set before the last brief's snapshot
    sign, moved = (1 if action == "increase" else -1), b1 - b0
    if moved == 0:
        return "Not implemented"
    if sign * moved < 0:
        return "Overtaken"
    if proposed is None or sign * (proposed - b0) <= 0:
        return "Implemented"
    return "Implemented" if sign * moved >= sign * (proposed - b0) - 0.5 else "Partly implemented"


def decisions(prev: dict[str, Any] | None, live: dict[str, Any]) -> str:
    """PDF-ready block for [[DECISIONS]]: one row per previous Meta-campaign decision with its status, the other live
    changes, and the summary line counted from the table. Empty when there is no previous brief."""
    if prev is None:
        return ""
    rep = prev.get("report") or {}
    if "proposals" not in rep:  # not "no decisions": they could not be read
        return ("The last brief's decisions could not be read from its answer, so none are tracked this hour (this is "
                "not '0 decisions').")
    snap_then = (rep.get("live_state") or {}).get("meta_campaigns_list") or {}
    snap_now = live.get("meta_campaigns_list") or {}
    rows_then, rows_now = snap_then.get("rows"), snap_now.get("rows")
    names = {**(snap_then.get("names") or {}), **(snap_now.get("names") or {})}
    changed = _changed_keys(snap_then, snap_now) if rows_then is not None and rows_now is not None else {}
    table, seen, counts = [], set(), {s: 0 for s in STATUSES}

    def _account_status(action: str) -> tuple[str, str]:
        """Account-level Meta spend call: judge by whether any campaign still delivers (not a single campaign row)."""
        if rows_then is None or rows_now is None:
            return "Cannot verify", "snapshot not read"
        then_on = any(_delivering(r) for r in rows_then.values())
        now_on = any(_delivering(r) for r in rows_now.values())
        n_then = sum(1 for r in rows_then.values() if _delivering(r))
        n_now = sum(1 for r in rows_now.values() if _delivering(r))
        live_change = (f"delivering campaigns {n_then}→{n_now}" if n_then != n_now else
                       f"still {n_now} delivering" if now_on else "no campaigns delivering")
        if action == "pause":
            return ("Implemented" if not now_on else "Not implemented"), live_change
        if action == "resume":
            return ("Implemented" if now_on else "Not implemented"), live_change
        if action in ("keep", "watch"):
            return ("Hold kept" if then_on == now_on else "Overtaken"), live_change
        return "Cannot verify", live_change

    for d in rep.get("proposals") or []:
        entity = str(d.get("entity") or "")
        action, cur, prop = _action(d), _amount(d.get("current")), _amount(d.get("proposed"))
        rec = action + (f" {_rs(cur)}→{_rs(prop)}" if cur is not None and prop is not None else
                        f" to {_rs(prop)}" if prop is not None else "")
        if _norm(entity).startswith("account"):
            status, live_change = _account_status(action)
            key = None
        else:
            key = matched(entity, names)
            if rows_then is None or rows_now is None:
                status, live_change = "Cannot verify", "snapshot not read"
            elif key is None:
                status, live_change = "Cannot verify", "no single Meta campaign by this name"
            else:
                seen.add(key)
                then_row, now_row = rows_then.get(key), rows_now.get(key)
                status = status_of(action, then_row, now_row,
                                   None if prop is None else _f(prop), None if cur is None else _f(cur))
                live_change = _live_label(then_row, now_row, changed.get(key))
        counts[status] += 1
        label = ((names.get(key) if key else None) or entity).replace("|", "/")  # a '|' would split the cell
        table.append(f"| {label} | {rec} | {live_change} | {status} |")
    others = [f"- {names.get(k) or k}: {c}" for k, c in sorted(changed.items(), key=lambda kv: names.get(kv[0]) or kv[0])
              if k not in seen]
    m = len(table)
    out = ["| Decision | Recommended | Live change | Status |\n|---|---|---|---|", *table] if table else \
          ["No Meta-campaign decisions in the last brief."]
    out += ["", "**Other live changes not in the brief:**", *(others or ["None."]), "",
            f"**{counts['Implemented']} of {m} decisions implemented; {counts['Partly implemented']} partly; "
            f"{counts['Not implemented']} not; {counts['Cannot verify']} cannot verify; {counts['Hold kept']} hold kept; "
            f"{counts['Overtaken']} overtaken.**"]
    return "\n".join(out)
