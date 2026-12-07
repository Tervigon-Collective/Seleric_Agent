"""Notification center API: the live ads monitor's status, findings with their narration, and one-click actions.

``GET  /v1/notifications``                                       status strip, pulse, open + recently resolved findings, activity,
                                                                 bot runs reported in the last 48 h (``bots``)
``GET  /v1/notifications/{finding_id}/events``                    the finding's trail (state changes, actions, diagnosis)
``GET  /v1/notifications/entities/{level}/{entity_id}/activity``  activity across findings for one entity
``POST /v1/notifications/{finding_id}/label``                     useful / noise / wrong_action (the tuning signal)
``POST /v1/notifications/{finding_id}/actions/{action_id}/preview`` the exact change, checked by Seleric MCP; nothing runs
``POST /v1/notifications/actions/{request_id}/approve``           run a previewed change (needs ADS_ACTIONS_ENABLED)
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from seleric_swarm.api.ad_actions import with_mcp_client
from seleric_swarm.api.mission_access import request_principal
from seleric_swarm.services.live_monitor import actions, store
from seleric_swarm.services.live_monitor import config as C
from seleric_swarm.services.live_monitor.actions import actions_enabled

router = APIRouter(prefix="/v1/notifications")
STALE_AFTER_TICKS = 3
RESOLVED_WINDOW_H = 24


class LabelBody(BaseModel):
    label: Literal["useful", "noise", "wrong_action"]
    note: str = Field(default="", max_length=500)


class PreviewBody(BaseModel):
    inputs: dict[str, str] = Field(default_factory=dict)


def _status(hb: dict[str, Any] | None, updated_at: datetime | None) -> dict[str, Any]:
    if not hb or updated_at is None:
        return {"status": "never_run", "age_s": None}
    age = (datetime.now(UTC) - updated_at).total_seconds()
    tick = float(hb.get("tick_s") or 300)
    status = hb.get("status") or "ok"
    if status != "down" and age > STALE_AFTER_TICKS * tick:
        status = "stale"
    return {**hb, "status": status, "age_s": round(age)}


def _timeline_item(r: dict[str, Any]) -> dict[str, Any]:
    details = r.get("details") or {}
    kind = details.get("kind") or r.get("kind")
    actor = details.get("actor") or details.get("approved_by") or details.get("requested_by") or details.get("labelled_by")
    if not actor and kind in (None, "lifecycle", "diagnosis"):
        actor = "live_monitor"
    return {
        "at": r["at"],
        "finding_id": r.get("finding_id"),
        "from_state": r.get("from_state"),
        "to_state": r.get("to_state"),
        "note": r.get("note") or "",
        "kind": kind,
        "actor": actor,
        "actor_type": details.get("actor_type") or ("user" if details.get("approved_by") or details.get("requested_by") or details.get("labelled_by") else "system"),
        "change_summary": details.get("summary") or details.get("change") or details.get("cause") or r.get("note"),
        "request_id": details.get("request_id"),
        "action_id": details.get("action_id"),
        "status": details.get("status"),
        "entity_level": details.get("entity_level"),
        "entity_id": details.get("entity_id"),
        "details": details,
        "severity": r.get("severity"),
        "title": r.get("title"),
        "entity_name": r.get("entity_name"),
        "request_status": r.get("request_status"),
    }


def _rule_suggestion(d: dict[str, Any]) -> str | None:
    """Background only: what the alert rule alone would do, when the investigation could not back it."""
    if d.get("status") != "needs_evidence":
        return None
    from seleric_swarm.services.live_monitor.diagnose import pick_recommended

    changes = [a for a in d.get("actions") or [] if a.get("risk") != "link"]
    return pick_recommended(changes)[1]


def _item(r: dict[str, Any], label: str | None) -> dict[str, Any]:
    d = r["diagnosis"] or {}
    e = d.get("entity") or {}
    gates = d.get("gates") or {}
    return {
        "finding_id": r["finding_id"], "state": r["state"], "severity": r["severity"], "title": d.get("title") or r["detector"],
        "rule_id": d.get("rule_id"), "tier": d.get("tier"), "platform": d.get("platform"), "summary": r["summary"],
        "narration": d.get("narration") or d.get("cause"), "narration_source": d.get("narration_source") or d.get("diagnosis_source"),
        "narrated_at": d.get("narrated_at") or d.get("diagnosed_at"),
        "cause": d.get("cause"), "bullets": d.get("bullets") or [], "artifacts": d.get("artifacts") or [],
        "diagnosis_status": d.get("status"), "gates": gates,
        "recommended_action_id": d.get("recommended_action_id"),
        "recommended_summary": d.get("recommended_summary"),
        "rule_suggestion": _rule_suggestion(d),
        "bot_run_id": d.get("bot_run_id"), "bot_id": d.get("bot_id"), "bot_outcome": d.get("bot_outcome"),
        "bot_skip_reason": d.get("bot_skip_reason"),
        "level": e.get("level") or r.get("entity_type"), "entity_id": e.get("id") or r.get("entity_id"),
        "entity_name": e.get("name"), "path": e.get("path") or [],
        "evidence": d.get("evidence") or {}, "actions": d.get("actions") or [], "playbook_ref": d.get("playbook_ref"),
        "impact_inr": r["impact_high"], "confidence": r["confidence"] if r["confidence"] is not None else gates.get("confidence"),
        "opened_at": r["opened_at"], "updated_at": r["updated_at"],
        "resolved_at": r["resolved_at"], "label": label,
    }


def _read(brand_id: int | None) -> dict[str, Any]:
    cfg, meta = C.load()
    tenants = [t for t in cfg.tenants if brand_id is None or t.brand_id == brand_id]
    brands = sorted({t.brand_id for t in tenants})
    out: dict[str, Any] = {"tenants": [], "items": [], "activity": [], "config_error": meta.get("error")}
    if not brands:
        return out
    with store.engine().connect() as conn:
        for t in tenants:
            hb = store.get_state(conn, t.tenant_id, "heartbeat")
            out["tenants"].append({"tenant_id": t.tenant_id, "name": t.name, "brand_id": t.brand_id, "platform": t.platform,
                                   "enabled": t.enabled, **_status(hb, store.state_updated_at(conn, t.tenant_id, "heartbeat"))})
        out["items"] = [_item(r, r["label"]) for r in store.feed_findings(conn, brands, RESOLVED_WINDOW_H)]
        out["activity"] = store.feed_activity(conn, brands)
    open_items = [i for i in out["items"] if i["state"] != "resolved"]
    out["counts"] = {s: sum(1 for i in open_items if i["severity"] == s) for s in ("critical", "warning", "info")}
    return out


@router.get("")
async def feed(request: Request, brand_id: int | None = None) -> dict[str, Any]:
    request_principal(request)
    data = await asyncio.to_thread(_read, brand_id)
    return {**data, "actions_enabled": actions_enabled(), "server_time": datetime.now(UTC).isoformat()}


@router.get("/entities/{level}/{entity_id}/activity")
async def entity_activity(level: str, entity_id: str, request: Request, brand_id: int | None = None,
                          limit: int = 50) -> dict[str, Any]:
    """Newest-first trail for every live finding on this entity (and optional sibling findings)."""
    request_principal(request)
    lim = max(1, min(limit, 100))

    def _q() -> list[dict[str, Any]]:
        with store.engine().connect() as conn:
            return [_timeline_item(r) for r in store.entity_events(conn, level, entity_id, brand_id, lim)]

    return {"level": level, "entity_id": entity_id, "brand_id": brand_id, "events": await asyncio.to_thread(_q)}


@router.get("/{finding_id}/events")
async def events(finding_id: str, request: Request) -> dict[str, Any]:
    request_principal(request)
    def _q() -> list[dict[str, Any]]:
        with store.engine().connect() as conn:
            return [_timeline_item(r) for r in store.finding_events(conn, finding_id)]

    return {"finding_id": finding_id, "events": await asyncio.to_thread(_q)}


@router.post("/{finding_id}/label")
async def label(finding_id: str, body: LabelBody, request: Request) -> dict[str, Any]:
    principal = request_principal(request)
    def _w() -> bool:
        with store.engine().begin() as conn:
            return store.label_finding(conn, finding_id, body.label, body.note, principal.user_id)

    if not await asyncio.to_thread(_w):
        raise HTTPException(status_code=404, detail="no such live finding")
    return {"finding_id": finding_id, "label": body.label}


@router.post("/{finding_id}/actions/{action_id}/preview")
async def preview_action(finding_id: str, action_id: str, body: PreviewBody, request: Request) -> dict[str, Any]:
    principal = request_principal(request)
    return await with_mcp_client(lambda c: actions.preview(c, finding_id, action_id, body.inputs, principal.user_id))


@router.post("/actions/{request_id}/approve")
async def approve_action(request_id: str, request: Request) -> dict[str, Any]:
    principal = request_principal(request)
    if not actions.actions_enabled():
        raise HTTPException(status_code=403, detail="one-click actions are switched off (ADS_ACTIONS_ENABLED)")
    return await with_mcp_client(lambda c: actions.approve(c, request_id, principal.user_id))
