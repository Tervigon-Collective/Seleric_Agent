"""B31: write a bot run's analysis onto ``monitor.findings.diagnosis`` (findings are the record).

Preserves gates / evidence / entity / allow-listed actions from the live monitor; only fills cause, bullets,
recommended action, and bot provenance. Cap skips leave a finding event so the card is not left silent forever.
The recommended action comes only from the bot's ``recommend_action`` calls (exact finding id + offered action id),
never from the wording of its answer.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any

from pydantic_ai import RunContext
from sqlalchemy import Connection, text

from seleric_swarm.agent.dependencies import SelericDeps
from seleric_swarm.services.live_monitor import diagnose as D
from seleric_swarm.services.live_monitor import store as live_store

_log = logging.getLogger("seleric.bots")
ACTOR = "bots.worker"
CAP_NOTE = "not investigated (cap)"
NO_ACTION = "none"
NO_CONCLUSION = "Checked together with other alerts; the bot gave no separate conclusion for this one."


def finding_ids_from_run(trigger: dict[str, Any], merged: list[dict[str, Any]] | None) -> list[str]:
    """Distinct finding ids from the primary trigger detail plus any merged signal entries."""
    ids: list[str] = []
    for entry in (trigger, *(merged or [])):
        if not isinstance(entry, dict) or entry.get("kind") != "signal":
            continue  # only the monitor names findings; a webhook's data never does
        fid = entry.get("finding_id")
        if fid and fid not in ids:
            ids.append(str(fid))
    return ids


def _headline_from_markdown(answer: str) -> str:
    for line in answer.splitlines():
        s = line.strip()
        if s.startswith("**") and s.endswith("**") and len(s) > 4:
            return s.strip("*").strip()[:400]
        if s.startswith("#"):
            return s.lstrip("#").strip()[:400]
    return ""


def load_findings(conn: Connection, ids: list[str]) -> list[dict[str, Any]]:
    """The run's findings as the bot needs them: what each is about and which actions it offers."""
    if not ids:
        return []
    rows = conn.execute(text("SELECT finding_id, summary, diagnosis FROM monitor.findings WHERE finding_id = ANY(:f)"),
                        {"f": ids}).mappings()
    out = []
    for r in rows:
        d = r["diagnosis"] or {}
        out.append({"finding_id": r["finding_id"], "summary": r["summary"], "entity": d.get("entity") or {},
                    "actions": [a for a in d.get("actions") or [] if a.get("id")]})
    return out


def findings_brief(findings: list[dict[str, Any]]) -> str:
    lines = [f"- {f['finding_id']}: {f['summary']} ({f['entity'].get('level') or 'account'} {f['entity'].get('id') or ''}). "
             f"Actions offered: {', '.join(a['id'] for a in f['actions']) or NO_ACTION}" for f in findings]
    return ("Monitoring findings in this run. Before your final answer, call recommend_action once for each, with its own "
            f"reason; use '{NO_ACTION}' when no offered action is right:\n" + "\n".join(lines))


def recommend_tool(findings: list[dict[str, Any]], decisions: dict[str, dict[str, Any]]) -> list[Any]:
    """The run's ``recommend_action`` tool; accepted calls land in ``decisions`` by finding id. Changes nothing live."""
    if not findings:
        return []
    offered = {f["finding_id"]: {a["id"] for a in f["actions"]} | {NO_ACTION} for f in findings}

    async def recommend_action(ctx: RunContext[SelericDeps], finding_id: str, action_id: str, reason: str) -> str:
        """Record your recommendation for one monitoring finding in this run. A person reviews it; nothing is changed.
        ``action_id`` must be an action offered on that finding, or 'none'. ``reason``: one or two plain sentences."""
        if finding_id not in offered:
            return json.dumps({"ok": False, "error": "not a finding in this run", "findings": sorted(offered)})
        if action_id not in offered[finding_id]:
            return json.dumps({"ok": False, "error": "not offered on this finding", "actions": sorted(offered[finding_id])})
        decisions[finding_id] = {"finding_id": finding_id, "action_id": action_id, "reason": reason.strip()[:400]}
        return json.dumps({"ok": True, **decisions[finding_id]})

    return [recommend_action]


def map_proposal_to_action(actions: list[dict[str, Any]], proposals: list[dict[str, Any]]) -> tuple[str | None, str | None]:
    """The offered action the proposals name by exact id; none, unknown or conflicting ids abstain to ``open_agent``."""
    offered = {a["id"]: a for a in actions if a.get("id")}
    named = {p.get("action_id") for p in proposals} & offered.keys()
    act = offered.get(named.pop() if len(named) == 1 else "open_agent")
    return (act["id"], act.get("title") or act["id"]) if act else (None, None)


def build_patch(
    *,
    bot_id: str,
    run_id: str,
    outcome: str | None,
    why: str,
    answer: str,
    report: dict[str, Any] | None,
    status: str,
) -> dict[str, Any]:
    """Diagnosis fields to merge; does not include gates/evidence (caller keeps those)."""
    report = report or {}
    headline = str(report.get("headline") or "").strip() or _headline_from_markdown(answer) or (why[:400] if why else "")
    if not headline and outcome == "cleared":
        headline = "Alert cleared on live re-check."
    if not headline:
        headline = PENDING_FALLBACK if status != "failed" else "Bot could not finish this investigation."

    bullets: list[str] = []
    for m in (report.get("movers") or [])[:5]:
        if isinstance(m, dict):
            line = " · ".join(x for x in (m.get("entity"), m.get("figure"), m.get("note")) if x)
            if line:
                bullets.append(str(line)[:200])
    for c in (report.get("checks") or [])[:4]:
        if isinstance(c, dict) and c.get("label"):
            bullets.append(f"{c['label']}: {c.get('now') or '–'} ({c.get('read') or '–'})"[:200])
    for c in (report.get("eda_checks") or [])[:4]:
        if isinstance(c, dict) and c.get("label") and len(bullets) < 6:
            bullets.append(f"{c['label']}: {c.get('now')} ({c.get('read')})"[:200])
    if not bullets and why:
        bullets = [why[:200]]

    ready = status == "completed" and bool(answer.strip()) and outcome != "unverified"
    diag_status = "ready" if ready else "needs_evidence"
    source = f"bot:{bot_id}"
    now = datetime.now().astimezone().isoformat()
    return {
        "status": diag_status,
        "cause": headline[:400],
        "bullets": bullets[:6],
        "narration": headline[:400],
        "narration_source": source,
        "narrated_at": now,
        "diagnosed_at": now,
        "diagnosed_by": ACTOR,
        "diagnosis_source": source,
        "bot_run_id": run_id,
        "bot_id": bot_id,
        "bot_outcome": outcome,
        "proposals": list(report.get("proposals") or []),
    }


PENDING_FALLBACK = D.PENDING_CAUSE


def apply_bot_diagnosis(
    conn: Connection,
    finding_id: str,
    *,
    bot_id: str,
    run_id: str,
    outcome: str | None,
    why: str,
    answer: str,
    report: dict[str, Any] | None,
    run_status: str,
    shared: bool = False,
) -> None:
    """Merge the bot's analysis into the finding; preserve gates/evidence/entity/actions. ``shared``: the run covered
    more than this finding, so its headline and verdict are not this finding's."""
    row = conn.execute(
        text("SELECT diagnosis, state FROM monitor.findings WHERE finding_id = :f"),
        {"f": finding_id},
    ).mappings().first()
    if row is None:
        _log.warning("finding_handoff_missing finding=%s run=%s", finding_id, run_id)
        return
    existing = dict(row["diagnosis"] or {})
    actions = list(existing.get("actions") or [])
    patch = build_patch(bot_id=bot_id, run_id=run_id, outcome=outcome, why=why, answer=answer,
                        report=report, status=run_status)
    mine = [r for r in (report or {}).get("recommendations") or [] if r.get("finding_id") == finding_id]
    if shared:
        why_here = next((r["reason"] for r in mine if r.get("reason")), NO_CONCLUSION)
        verdict = ("no_action" if mine[0]["action_id"] == NO_ACTION else "action_needed") if mine else None
        patch |= {"cause": why_here, "narration": why_here, "bullets": [], "proposals": [], "bot_outcome": verdict}
    # An unfinished or unverified run endorses nothing; the card still shows the rule's suggestion as background.
    endorsed = mine if patch["status"] == "ready" and patch["bot_outcome"] != "cleared" else []
    patch["recommended_action_id"], patch["recommended_summary"] = map_proposal_to_action(actions, endorsed)

    merged = {**existing, **patch}
    live_store.set_diagnosis(conn, finding_id, merged)
    live_store.add_event(
        conn, finding_id, None, row["state"] or "open",
        f"bot diagnosis: {patch['cause']}"[:500],
        {
            "kind": "diagnosis",
            "actor": ACTOR,
            "actor_type": "system",
            "at": patch["diagnosed_at"],
            "status": patch["status"],
            "recommended_action_id": merged.get("recommended_action_id"),
            "source": patch["diagnosis_source"],
            "bot_run_id": run_id,
            "bot_outcome": outcome,
        },
    )


def note_not_investigated(conn: Connection, finding_id: str, *, why: str = CAP_NOTE, bot_id: str | None = None) -> None:
    """Mark a finding that a signal trigger saw but the bot did not run (daily cap)."""
    row = conn.execute(
        text("SELECT diagnosis, state FROM monitor.findings WHERE finding_id = :f"),
        {"f": finding_id},
    ).mappings().first()
    if row is None:
        return
    existing = dict(row["diagnosis"] or {})
    now = datetime.now().astimezone().isoformat()
    patch = {
        **existing,
        "status": existing.get("status") or "pending_bot",
        "cause": existing.get("cause") if existing.get("diagnosis_source", "").startswith("bot:") else why,
        "narration": existing.get("narration") if existing.get("diagnosis_source", "").startswith("bot:") else why,
        "bot_skip_reason": why,
        "bot_skip_at": now,
        "bot_skip_bot_id": bot_id,
    }
    if not str(existing.get("diagnosis_source") or "").startswith("bot:"):
        patch["diagnosis_source"] = "awaiting_bot"
        patch["narration_source"] = "awaiting_bot"
    live_store.set_diagnosis(conn, finding_id, patch)
    live_store.add_event(
        conn, finding_id, None, row["state"] or "open", why[:500],
        {"kind": "diagnosis", "actor": ACTOR, "actor_type": "system", "at": now, "status": "skipped_cap",
         "source": "awaiting_bot", "bot_id": bot_id},
    )


def write_back(
    conn: Connection,
    *,
    bot_id: str,
    run_id: str,
    trigger_kind: str,
    trigger: dict[str, Any],
    merged: list[dict[str, Any]] | None,
    outcome: str | None,
    why: str,
    answer: str,
    report: dict[str, Any] | None,
    run_status: str,
) -> list[str]:
    """Write bot analysis onto every finding linked to this run, also when its signal merged into another kind of run."""
    ids = finding_ids_from_run(trigger, merged)
    shared = trigger_kind != "signal" or bool(merged)
    for fid in ids:
        apply_bot_diagnosis(conn, fid, bot_id=bot_id, run_id=run_id, outcome=outcome, why=why,
                            answer=answer, report=report, run_status=run_status, shared=shared)
    return ids
