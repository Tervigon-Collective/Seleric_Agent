"""D-268: an hourly brief checks the previous brief's decisions against what actually changed on the live accounts.

A schedule with ``snapshot`` specs (live read tools + the fields to watch, the same shape as a watch trigger) reads
them in code before the run, keeps the result on the run's report (``live_state``), and hands the bot the previous
brief's decisions plus the field-level diff since then. The bot only classifies and measures impact; what changed is
decided here, not by the model.
"""

from __future__ import annotations

import json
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
        names = {schedule._row_key(r): str(r.get("name") or "") for r in (payload.get("data") or [])
                 if isinstance(r, dict)} if rows is not None else {}
        out[spec["tool"]] = {"rows": rows, "names": names, "error": error}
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
