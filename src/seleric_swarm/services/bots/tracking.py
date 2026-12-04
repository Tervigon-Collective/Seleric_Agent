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
    return out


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
    decisions = [{k: p.get(k) for k in ("entity", "field", "current", "proposed", "condition", "reason")}
                 for p in rep.get("proposals") or []]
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
ACCOUNT = "Brand total (all spend, all orders)"
META_ALL = "All Meta (live)"
GOOGLE_ALL = "All Google"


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


def poisson_read(observed: float, expected: float) -> str:
    """Orders against what the same hours usually bring; a sample this small only supports a coarse read."""
    if expected < 1:
        return f"too few orders to judge (usually {expected:.1f} in these hours)"
    k = int(round(observed))
    cdf = sum(math.exp(-expected) * expected ** i / math.factorial(i) for i in range(k + 1))
    low, high = cdf, 1 - cdf + math.exp(-expected) * expected ** k / math.factorial(k)
    if low < 0.1:
        return f"below normal ({k} vs {expected:.1f} usual; chance this low ≤ {low:.0%})"
    if high < 0.1:
        return f"above normal ({k} vs {expected:.1f} usual; chance this high ≤ {high:.0%})"
    return f"in line ({k} vs {expected:.1f} usual)"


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
             have: dict[str, bool] | None = None) -> tuple[str, str]:
    """One table row and one plain sentence for an entity. A source that failed reads n/a, never 0."""
    a, y, w, b = m["now"], m["yesterday"], m["avg7"], m["before"]
    have = have or {}
    ctr = f"{a['clicks'] / a['impressions']:.2%}" if a["impressions"] else "—"
    cpc = _rs(a["spend"] / a["clicks"]) if a["clicks"] else "—"
    ratio = f"{a['spend'] / a['sales']:.0%}" if a["sales"] else "—"
    row = (f"| {name} | {change} | {hours} | {_rs(a['spend'])} | {_pct(a['spend'], b['spend']) if b else '—'} | "
           f"{_pct(a['spend'], y['spend'])} | {int(a['clicks'])} · {ctr} · {cpc} | {int(a['orders'])} ({w['orders']:.1f}) | "
           f"{_rs(a['sales'])} | {ratio} |")
    said = [f"{name}: spend {_rs(a['spend'])} in {hours}"]
    if b and b["spend"]:
        said.append(f"{_pct(a['spend'], b['spend'])} vs the hours just before")
    said.append(f"{_pct(a['spend'], y['spend'])} vs the same hours yesterday; orders "
                + (poisson_read(a["orders"], w["orders"]) if have.get("sales", True) else "n/a (source unavailable)"))
    cur, prop = (decision or {}).get("current"), (decision or {}).get("proposed")
    if change == "none" and cur and prop is not None and float(prop) < float(cur):
        said.append(f"not cutting cost about {_rs(a['spend'] * (1 - float(prop) / float(cur)))} over these hours")
    if not have.get("sales", True):
        cells = row.split(" | ")
        cells[-3:] = ["n/a", "n/a", "n/a |"]
        row = " | ".join(cells)
    if not have.get("spend", True):
        said[0] = f"{name}: spend n/a (source unavailable) in {hours}"
        row = row.replace(f"| {_rs(a['spend'])} |", "| n/a |", 1)
    return row, "; ".join(said) + "."


HEAD = ("| Campaign | Live change | Hours (IST) | Spend | vs before | vs yday | Clicks · CTR · CPC | Orders (usual) | "
        "Order value | Spend/sales |\n|---|---|---|---:|---:|---:|---|---:|---:|---:|")


def loaded_through(live: dict[int, float], warehouse: dict[int, float], hours: int) -> int:
    """Last hour of today (0..hours-1) through which the warehouse holds every hour completely, judged on Meta: an hour
    is loaded when warehouse Meta spend reaches 98% of Meta's live figure (a part-loaded hour reads low). -1 = none."""
    last = -1
    for h in range(hours):
        if warehouse.get(h, 0.0) < 0.98 * live.get(h, 0.0) or (h not in warehouse and live.get(h, 0.0) > 0):
            break
        last = h
    return last


def _hour_key(stamp: str) -> tuple[str, int]:
    return stamp[:10], int(stamp[11:13])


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
                       filters: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    from seleric_swarm.agent.mcp_toolset import _execute

    args: dict[str, Any] = {"measures": measures, "time_range": {"start": since, "end": until}, "granularity": "hour",
                            "brand_id": "20"}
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
                 now: datetime | None = None) -> tuple[str, dict[str, Any]]:
    """PDF-ready markdown impact block for the previous brief's decisions and every live change since, plus its data."""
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
    decisions = list(rep.get("proposals") or [])
    picked: dict[str, dict[str, Any] | None] = {k: None for k in changed}
    loose: list[dict[str, Any]] = []  # decisions on no Meta campaign (Google, account)
    for d in decisions:
        key = matched(str(d.get("entity") or ""), names)
        if key:
            picked[key] = d
        else:
            loose.append(d)
    keys = list(picked)[:MAX_ENTITIES]
    notes: list[str] = []
    series: dict[str, dict[tuple[str, int], dict[str, float]]] = {}

    def add(entity: str, when: tuple[str, int], **vals: float) -> None:
        slot = series.setdefault(entity, {}).setdefault(when, {})
        for k, v in vals.items():
            slot[k] = slot.get(k, 0.0) + v

    sources = {"meta": True, "google": True, "sales": True}
    try:
        for r in await _meta_hourly(mcp, account, since, until, [k.split("=", 1)[1] for k in keys]) if keys else []:
            when = (r["date_start"], int(str(r["hourly_stats_aggregated_by_advertiser_time_zone"])[:2]))
            add(f"id={r['campaign_id']}", when, spend=_f(r.get("spend")), impressions=_f(r.get("impressions")),
                clicks=_f(r.get("clicks")))
        for r in await _meta_hourly(mcp, account, since, until, None):
            when = (r["date_start"], int(str(r["hourly_stats_aggregated_by_advertiser_time_zone"])[:2]))
            vals = {"spend": _f(r.get("spend")), "impressions": _f(r.get("impressions")), "clicks": _f(r.get("clicks"))}
            add(ACCOUNT, when, **vals)
            add(META_ALL, when, **vals)
    except Exception as exc:
        sources["meta"] = False
        notes.append(f"Meta live hourly delivery unavailable ({type(exc).__name__}: {exc}).")
    google_names: set[str] = set()
    # Google reaches the warehouse 1-2 h late: its rows only count through the last hour the warehouse fully holds
    g_last, g_seen, wh_meta = -1, -1, {}
    try:
        for r in await _cube_hourly(mcp, ["ad_spend", "clicks", "impressions"], since, until,
                                    ["campaign_name", "ad_platform"]):
            when = _hour_key(r["report_hour.hour"])
            vals = {"spend": _f(r.get("ad_spend")), "impressions": _f(r.get("impressions")), "clicks": _f(r.get("clicks"))}
            if when[0] == today.isoformat() and str(r.get("ad_platform") or "").casefold() == "meta":
                wh_meta[when[1]] = wh_meta.get(when[1], 0.0) + vals["spend"]
            if str(r.get("ad_platform") or "").casefold() != "google":
                continue
            google_names.add(r.get("campaign_name") or "")
            if when[0] == today.isoformat():
                g_seen = max(g_seen, when[1])
            add("google:" + (r.get("campaign_name") or ""), when, **vals)
            add(GOOGLE_ALL, when, **vals)
            add(ACCOUNT, when, **vals)
    except Exception as exc:
        sources["google"] = False
        notes.append(f"Google hourly spend unavailable ({type(exc).__name__}: {exc}).")
    if sources["meta"]:
        live_meta = {h: v.get("spend", 0.0) for (d, h), v in series.get(META_ALL, {}).items() if d == today.isoformat()}
        g_last = loaded_through(live_meta, wh_meta, now.hour)
    else:  # no live Meta to judge completeness against: drop the newest observed hour, it may be part-loaded
        g_last = g_seen - 1
    by_name = {_norm(names[k]): k for k in keys}
    try:
        for r in await _cube_hourly(mcp, ["total_sales", "payment_orders"], since, until, ["campaign_name", "ad_platform"]):
            when, name = _hour_key(r["order_created_at.hour"]), r.get("campaign_name") or ""
            vals = {"sales": _f(r.get("total_sales")), "orders": _f(r.get("payment_orders"))}
            platform = str(r.get("ad_platform") or "").casefold()
            add(by_name.get(_norm(name)) or "google:" + name, when, **vals)
            add(ACCOUNT, when, **vals)
            if platform in ("meta", "google"):
                add(META_ALL if platform == "meta" else GOOGLE_ALL, when, **vals)
    except Exception as exc:
        sources["sales"] = False
        notes.append(f"Shopify hourly attributed orders unavailable ({type(exc).__name__}: {exc}).")

    start_default = prev["finished_at"]
    rows, lines, data = [], [], {}

    def one(entity: str, label: str, change: str, decision: dict[str, Any] | None, start: datetime,
            cap: int | None = None) -> None:
        after, before, partial = windows(start, now)
        lagged = False
        if cap is not None:  # a late source: only hours it fully holds, compared like for like
            if cap < 0:
                rows.append(f"| {label} | {change} | no complete hour loaded today |" + " — |" * 7)
                lines.append(f"{label}: no complete hour of today is in the warehouse yet; measure at the next brief.")
                return
            kept = [h for h in after if h <= cap]
            lagged, partial = not kept, False
            # nothing since the decision is loaded yet: the same number of most recent loaded hours, labelled as such
            after = kept or list(range(max(0, cap - len(after) + 1), cap + 1))
            before = list(range(max(0, after[0] - len(after)), after[0]))
        hours = f"{after[0]:02d}:00–{after[-1]:02d}:59" + (" (so far)" if partial else "")
        if lagged:
            hours += " (lag)"
        m = measure(series.get(entity, {}), today.isoformat(), past, after, before)
        if partial:  # only part of the current hour has happened: compare it with the same share of the baselines
            frac = max(now.minute, 1) / 60
            hours = f"{after[0]:02d}:00–{after[0]:02d}:{now.minute:02d} (part)"
            m = {k: (v if k == "now" or v is None else {f: x * frac for f, x in v.items()}) for k, v in m.items()}
        spend_ok = sources["google"] if entity.startswith("google:") else sources["meta"]
        if entity == ACCOUNT:
            spend_ok = sources["meta"] and sources["google"]
        elif entity == META_ALL:
            spend_ok = sources["meta"]
        elif entity == GOOGLE_ALL:
            spend_ok = sources["google"]
        row, said = describe(label, change, m, hours, decision, {"sales": sources["sales"], "spend": spend_ok})
        rows.append(row)
        lines.append(said)
        data[label] = {"hours": hours, "change": change, **m}

    account_decision = next((d for d in loose if _norm(str(d.get("entity"))).startswith("account")), None)
    one(ACCOUNT, ACCOUNT, "—", account_decision, start_default, cap=g_last if sources["google"] else None)
    one(META_ALL, META_ALL, "—", None, start_default)
    if sources["google"]:
        one(GOOGLE_ALL, GOOGLE_ALL, "—", None, start_default, cap=g_last)
    for key in keys:
        start = start_default
        if key in changed and (meta_now.get("times") or {}).get(key):
            try:
                start = max(start_default - timedelta(hours=3), datetime.strptime(meta_now["times"][key], "%Y-%m-%dT%H:%M:%S%z"))
            except ValueError:
                pass
        one(key, names.get(key) or key, changed.get(key, "none"), picked[key], start)
    for d in loose:
        ent = str(d.get("entity") or "")
        g = matched(ent, {n: n for n in google_names})
        if g:
            one("google:" + g, g, "not readable (Google: spend-inferred)", d, start_default, cap=g_last)
        elif not _norm(ent).startswith("account"):
            rows.append(f"| {ent} | no live campaign by this name | — |" + " — |" * 7)
            lines.append(f"{ent}: no Meta or Google campaign is named this, so it has no row of its own; "
                         "judge it on the platform rows.")
    text_out = (
HEAD + "\n" + "\n".join(rows) + "\n\n- "
        + "\n- ".join(lines) + "\n\n*How to read:* hours are IST clock hours from the hour of the decision or of the live "
        "change (Meta's own change time) through the last complete hour; 'vs before' = the same number of hours just "
        "before; 'vs yday' = the same hours yesterday; '(part)' = the current hour so far, its baselines "
        "pro-rated to the same minutes; '(lag)' = Google is not loaded for the hours since the last brief yet, so "
        "the row shows the latest fully loaded hours (before that brief); live change 'none' = no budget or status "
        "change; 'usual' orders = the 7-day average for these hours. Meta delivery "
        "is live from Meta (minutes behind, may be revised); Google spend comes from the warehouse (about an hour "
        "behind, so Google and brand-total rows stop at the last hour it fully holds; a row marked 'latest loaded' "
        "shows those hours instead of the hours since the last brief); orders and order value are Shopify orders "
        "credited to the campaign or platform (order value incl. GST; brand total includes uncredited orders)."
        + ("\nData notes: " + " ".join(notes) if notes else ""))
    return text_out, {"sources": sources, "notes": notes, "entities": data}
