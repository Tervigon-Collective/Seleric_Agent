"""One-click actions on a live finding: preview (build the exact MCP calls, let the MCP check its guardrails with
validate_only), then approve (run them, collecting the MCP's confirmation token server-side).

Clicking Approve in Seleric Agent is the approval the MCP asks for; the token never reaches the browser. The MCP's own
policy (brand allow list, created-only, +10 % raise, budget cap, kill switch) still applies and its refusals are shown.
Only a confirmed change is ``executed``; anything ambiguous is ``unconfirmed`` and never retried.
Every request and its result are kept in monitor.live_action_requests and noted on the finding's event trail.
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text

from seleric_swarm.services.bots import creatives
from seleric_swarm.services.live_monitor import config as C
from seleric_swarm.services.live_monitor import store
from seleric_swarm.services.live_monitor.core.model import Snapshot
from seleric_swarm.services.live_monitor.core.registry import ACTIONS, ActionDef, ensure_loaded
from seleric_swarm.services.live_monitor.mcp import McpClient

PREVIEW_TTL = timedelta(minutes=10)
VIDEO_WAIT_TRIES, VIDEO_WAIT_S = 12, 20  # D-267: up to ~4 min for Meta to process a new video
EXECUTING_STALE = timedelta(minutes=20)  # preview life + longest run: after that a crashed request stops blocking its target


class ActionError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def actions_enabled() -> bool:
    return os.getenv("ADS_ACTIONS_ENABLED", "false").strip().lower() in ("1", "true", "yes")


def _dig(obj: Any, path: str) -> Any:
    for part in path.split("."):
        obj = obj.get(part) if isinstance(obj, dict) else None
    return obj


def _error_text(env: dict[str, Any]) -> str:
    err = env.get("error") or {}
    why = (err.get("details") or {}).get("user_message")  # the platform's own explanation; "message" is often "Invalid parameter"
    return str(why or err.get("message") or env.get("message") or err.get("code") or "the MCP refused the change")


def _load_finding(conn: Any, finding_id: str) -> dict[str, Any]:
    row = conn.execute(text("SELECT finding_id, brand_id, state, severity, detector, diagnosis FROM monitor.findings WHERE finding_id = :f"),
                       {"f": finding_id}).mappings().first()
    if row is None or not str(row["detector"]).startswith(store.DETECTOR_PREFIX):
        raise ActionError(404, "no such live finding")
    return dict(row)


def _clean_inputs(act: ActionDef, prefill: dict[str, str], given: dict[str, Any]) -> dict[str, str]:
    out = dict(prefill)
    for spec in act.inputs:
        if spec.name in given and given[spec.name] is not None:
            v = str(given[spec.name]).strip()
            if len(v) > spec.max_length:
                raise ActionError(422, f"{spec.label} is longer than {spec.max_length} characters")
            out[spec.name] = v
    return {k: v for k, v in out.items() if k in {s.name for s in act.inputs}}


def agent_prompt(finding: dict[str, Any]) -> str:
    d = finding["diagnosis"] or {}
    where = " › ".join(d.get("entity", {}).get("path") or []) or "the ad account"
    return (f"Live monitor alert ({finding['severity']}): {d.get('title')} on {where} "
            f"({d.get('entity', {}).get('level')} {d.get('entity', {}).get('id')}). {d.get('narration') or ''} "
            "Look into it and suggest what to do.").strip()


async def preview(client: McpClient | None, finding_id: str, action_id: str, inputs: dict[str, Any], user: str) -> dict[str, Any]:
    ensure_loaded()
    with store.engine().connect() as conn:
        finding = _load_finding(conn, finding_id)
    d = finding["diagnosis"] or {}
    if finding["state"] == "resolved":
        raise ActionError(409, "this finding is resolved")
    if action_id not in {a["id"] for a in d.get("actions") or []}:
        raise ActionError(400, f"{action_id} is not offered for this finding")
    act = ACTIONS.get((d.get("platform"), action_id))
    if act is None:
        raise ActionError(400, f"unknown action {action_id}")
    if act.build is None:
        return {"kind": "link", "action_id": action_id, "title": act.title, "prompt": agent_prompt(finding)}
    if client is None:
        raise ActionError(503, "Seleric MCP is not configured here (SELERIC_MCP_URL / SELERIC_MCP_TOKEN)")

    cfg, _ = C.load()
    tenant = cfg.tenant(d.get("tenant_id"))
    if tenant is None:
        raise ActionError(409, "the tenant of this finding is no longer configured")
    with store.engine().connect() as conn:
        raw = store.get_state(conn, tenant.tenant_id, "snapshot")
    entity = Snapshot.from_json(raw).get(d["entity"]["id"]) if raw else None
    if entity is None:
        raise ActionError(409, "this entity is no longer in the live tree (paused or deleted)")
    cleaned = _clean_inputs(act, act.prefill(entity, tenant) if act.prefill else {}, inputs or {})
    try:
        plan = await act.build(client, entity, tenant, cleaned)
    except ValueError as exc:
        raise ActionError(422, str(exc)) from exc

    checks = []
    for call in plan.calls:
        if call.from_steps:
            checks.append({"tool": call.tool, "checked": False, "note": "checked when the step before it has run"})
            continue
        env = await client.raw(call.tool, {**call.arguments, "validate_only": True})
        if env.get("success") is False or env.get("error"):
            raise ActionError(422, f"Seleric MCP would refuse this: {_error_text(env)}")
        checks.append({"tool": call.tool, "checked": True})

    request_id = f"lar_{uuid.uuid4().hex[:20]}"
    expires = datetime.now(UTC) + PREVIEW_TTL
    stored = {
        "summary": plan.summary, "current": plan.current, "change": plan.change, "inputs": cleaned, "risk": act.risk,
        "tenant_id": tenant.tenant_id, "platform": d.get("platform"), "entity": d["entity"],
        "calls": [{"tool": c.tool, "arguments": c.arguments, "from_steps": {k: list(v) for k, v in c.from_steps.items()}} for c in plan.calls],
        "read": {"tool": plan.read.tool, "arguments": plan.read.arguments} if plan.read else None,
    }
    entity = d.get("entity") or {}
    with store.engine().begin() as conn:
        conn.execute(
            text("""INSERT INTO monitor.live_action_requests(request_id, finding_id, action_id, plan, status, requested_by, expires_at)
                    VALUES (:r, :f, :a, CAST(:p AS jsonb), 'previewed', :u, :e)"""),
            {"r": request_id, "f": finding_id, "a": action_id, "p": _json(stored), "u": user, "e": expires},
        )
        store.add_event(conn, finding_id, finding["state"], finding["state"],
                        f"preview by {user}: {plan.summary}"[:500],
                        {"kind": "preview", "actor": user, "actor_type": "user", "at": datetime.now(UTC).isoformat(),
                         "entity_level": entity.get("level"), "entity_id": entity.get("id"),
                         "request_id": request_id, "action_id": action_id, "requested_by": user,
                         "summary": plan.summary, "risk": act.risk})
    return {"kind": "write", "request_id": request_id, "action_id": action_id, "title": act.title, "summary": plan.summary,
            "current": plan.current, "change": plan.change, "risk": act.risk, "checks": checks,
            "expires_at": expires.isoformat(), "enabled": actions_enabled()}


def _target_busy(conn: Any, read: dict[str, Any]) -> bool:
    """Another approved change on the same entity is still running. The lock makes two simultaneous approvals take turns."""
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": _json(read)})
    return conn.execute(text("""SELECT 1 FROM monitor.live_action_requests WHERE status = 'executing'
                                AND plan->'read' = CAST(:r AS jsonb) AND created_at > :since LIMIT 1"""),
                        {"r": _json(read), "since": datetime.now(UTC) - EXECUTING_STALE}).first() is not None


async def _matches(client: McpClient, read: dict[str, Any], want: dict[str, Any], keys: Any) -> bool | None:
    """Whether the live entity has ``want``'s values; None when it could not be read."""
    try:
        live = (await client.call(read["tool"], read["arguments"])).get("entity")
    except Exception:
        return None
    def same(a: Any, b: Any) -> bool:
        return sorted(map(str, a)) == sorted(map(str, b)) if isinstance(a, list) and isinstance(b, list) else str(a) == str(b)

    return all(same(_dig(live, k), want.get(k)) for k in keys) if live else None


async def _replayed(client: McpClient, tool: str, sent: dict[str, Any]) -> bool:
    """Ask for the result of the call that got no answer: same key and single-use token, so it returns the stored result
    or is refused. Only used once the live value already shows the change, so it can never apply a second one."""
    try:
        return (await client.raw(tool, sent)).get("success") is True
    except Exception:
        return False


_GET_TOOL = {"campaign": "meta_campaigns_get", "adset": "meta_adsets_get", "ad": "meta_ads_get"}
_ID_ARG = {"campaign": "campaign_id", "adset": "adset_id", "ad": "ad_id"}


_CHECKED = ("status", "daily_budget", "lifetime_budget")  # values a call sets that the live entity must then show


async def _read_back(client: McpClient, calls: list[dict[str, Any]], results: list[dict[str, Any]]) -> bool:
    """Every campaign / ad set / ad the chain created or changed exists on Meta and shows the status and budgets the
    calls set (D-264: done = the platform's success AND the new value read back)."""
    want: dict[tuple[str, str], dict[str, str]] = {}
    for call, res in zip(calls, results, strict=False):
        ent = res.get("entity") or {}
        if ent.get("type") not in _GET_TOOL or not ent.get("id"):
            continue
        fields = want.setdefault((ent["type"], str(ent["id"])), {})
        if not call["tool"].endswith("_create"):  # a create is PAUSED by policy; later calls say what it should show
            fields.update({k: str(call["arguments"][k]) for k in _CHECKED if call["arguments"].get(k) is not None})
    if not want:
        return False
    account = calls[0]["arguments"].get("account_id")
    for (kind, eid), fields in want.items():
        try:
            live = (await client.call(_GET_TOOL[kind], {_ID_ARG[kind]: eid, "account_id": account})).get("entity") or {}
        except Exception:
            return False
        if str(live.get("id")) != eid or any(str(live.get(k)) != v for k, v in fields.items()):
            return False
    return True


def _kind_for_tool(tool: str) -> str | None:
    if "campaign" in tool:
        return "campaign"
    if "adset" in tool:
        return "adset"
    if tool.startswith("meta_ads_") or tool.startswith("ads_"):
        return "ad"
    return None


async def _already_shows(client: McpClient, calls: list[dict[str, Any]]) -> bool:
    """True when every call's status/budget already shows on Meta (e.g. already paused) — nothing left to write.

    Creates and from_steps chains are not checkable this way; those still go through the write path.
    """
    want: dict[tuple[str, str], dict[str, str]] = {}
    account = None
    for call in calls:
        if call.get("from_steps") or str(call.get("tool") or "").endswith("_create"):
            return False
        kind = _kind_for_tool(str(call.get("tool") or ""))
        args = call.get("arguments") or {}
        if kind is None or not args.get(_ID_ARG[kind]):
            return False
        fields = {k: str(args[k]) for k in _CHECKED if args.get(k) is not None}
        if not fields:
            return False
        want[(kind, str(args[_ID_ARG[kind]]))] = fields
        account = args.get("account_id") or account
    if not want:
        return False
    for (kind, eid), fields in want.items():
        try:
            live = (await client.call(_GET_TOOL[kind], {_ID_ARG[kind]: eid, "account_id": account})).get("entity") or {}
        except Exception:
            return False
        if str(live.get("id")) != eid or any(str(live.get(k)) != v for k, v in fields.items()):
            return False
    return True


def _set_status(request_id: str, status: str) -> None:
    with store.engine().begin() as conn:
        conn.execute(text("UPDATE monitor.live_action_requests SET status = :s WHERE request_id = :r"), {"s": status, "r": request_id})


async def approve(client: McpClient | None, request_id: str, user: str, bot_id: str | None = None) -> dict[str, Any]:
    """``bot_id``: approve a bot's proposal (D-262); without it only finding requests are approvable here."""
    if not actions_enabled():
        raise ActionError(403, "one-click actions are switched off (ADS_ACTIONS_ENABLED)")
    if client is None:
        raise ActionError(503, "Seleric MCP is not configured here (SELERIC_MCP_URL / SELERIC_MCP_TOKEN)")
    refused: ActionError | None = None
    with store.engine().begin() as conn:
        row = conn.execute(text("""SELECT request_id, finding_id, action_id, plan, status, expires_at, bot_id
                                   FROM monitor.live_action_requests WHERE request_id = :r FOR UPDATE"""),
                           {"r": request_id}).mappings().first()
        if row is None or row.get("bot_id") != bot_id:
            raise ActionError(404, "no such action request")
        if row["status"] != "previewed":
            raise ActionError(409, f"this request is already {row['status']}")
        plan = row["plan"]
        finding = _load_finding(conn, row["finding_id"]) if row["finding_id"] else None  # D-262: a bot proposal has none
        read = plan.get("read")
        if row["expires_at"] < datetime.now(UTC):
            refused = ActionError(410, "the preview expired; preview again")
        elif finding and finding["state"] == "resolved":
            refused = ActionError(409, "this finding is resolved; nothing was changed")
        elif read and _target_busy(conn, read):
            raise ActionError(409, "another change to the same target is running; try again when it has finished")
        conn.execute(text("UPDATE monitor.live_action_requests SET status = :s, approved_by = :u WHERE request_id = :r"),
                     {"s": "expired" if refused else "executing", "u": None if refused else user, "r": request_id})
    if refused:  # raised outside the transaction, which would otherwise roll the status back
        raise refused
    if read:
        same = await _matches(client, read, plan["current"], plan["change"])
        if not same:
            # Live already shows the desired change (e.g. already paused) — treat as done, do not write again.
            already = await _matches(client, read, plan["change"], plan["change"])
            if already is True:
                note = f"{plan['summary']}: already on Meta"
                entity = ((finding or {}).get("diagnosis") or {}).get("entity") or plan.get("entity") or {}
                outcome = {"status": "executed", "error": None, "results": [], "already": True}
                with store.engine().begin() as conn:
                    conn.execute(text("""UPDATE monitor.live_action_requests SET status = :s, result = CAST(:res AS jsonb),
                                         executed_at = NOW() WHERE request_id = :r"""),
                                 {"s": "executed", "res": _json(outcome), "r": request_id})
                    if finding is None:
                        return {"request_id": request_id, **outcome, "summary": plan["summary"]}
                    store.add_event(conn, finding["finding_id"], finding["state"], finding["state"],
                                    f"action by {user}: {note}"[:500],
                                    {"kind": "action", "actor": user, "actor_type": "user",
                                     "at": datetime.now(UTC).isoformat(),
                                     "entity_level": entity.get("level"), "entity_id": entity.get("id"),
                                     "request_id": request_id, "action_id": row["action_id"], "approved_by": user,
                                     "status": "executed", "change": plan.get("change"), "current": plan.get("current"),
                                     "already": True})
                return {"request_id": request_id, **outcome, "summary": plan["summary"]}
            _set_status(request_id, "expired")
            raise ActionError(409, "the live value changed since the preview; preview again" if same is False
                              else "the live value could not be read; nothing was changed")
    elif await _already_shows(client, plan["calls"]):
        # Bot proposal with no single read target: already paused / already at the budget — done without a write.
        outcome = {"status": "executed", "error": None, "results": [], "already": True}
        with store.engine().begin() as conn:
            conn.execute(text("""UPDATE monitor.live_action_requests SET status = :s, result = CAST(:res AS jsonb),
                                 executed_at = NOW() WHERE request_id = :r"""),
                         {"s": "executed", "res": _json(outcome), "r": request_id})
        return {"request_id": request_id, **outcome, "summary": plan["summary"]}

    results: list[dict[str, Any]] = []
    error: str | None = None
    unconfirmed = False
    sent: dict[str, Any] = {}
    for i, call in enumerate(plan["calls"]):
        args = dict(call["arguments"])
        for arg, (step, path) in (call.get("from_steps") or {}).items():
            args[arg] = _dig(results[step], path)
            if args[arg] is None:
                error = f"step {i + 1}: could not read {path} from step {step + 1}"
                break
        if error:
            break
        if "creative" in args:  # D-267: the uploaded file, as a fresh short-lived public link only Meta and the MCP fetch
            args["file_url"] = creatives.signed_url(args.pop("creative"))
        try:
            # A new video is still processing on Meta for a minute or two; its creative is refused until then.
            for attempt in range(VIDEO_WAIT_TRIES if call["tool"] == "meta_creatives_create_video" else 1):
                if attempt:
                    await asyncio.sleep(VIDEO_WAIT_S)
                args["idempotency_key"] = f"{request_id}:{i}" + (f":{attempt}" if attempt else "")
                sent = args
                env = await client.raw(call["tool"], args)
                if env.get("status") == "APPROVAL_REQUIRED" and env.get("confirmation_token"):
                    sent = {**args, "confirmation_token": env["confirmation_token"]}
                    env = await client.raw(call["tool"], sent)
                if env.get("success") is True:
                    break
        except Exception as exc:
            error, unconfirmed = f"{call['tool']}: {type(exc).__name__}: {exc}", True  # it may have landed
            break
        results.append({k: env.get(k) for k in ("success", "status", "operation", "operation_id", "approval_id", "entity", "error")})
        if env.get("success") is False or env.get("error"):
            error = f"{call['tool']}: {_error_text(env)}"
            break
        if env.get("success") is not True:
            error, unconfirmed = f"{call['tool']}: the platform did not confirm the change", True
            break

    # Done = the provider's own success and the new value read back.
    if (unconfirmed or not error) and not read and finding is None:
        # D-267: a bot proposal has no single target; read back every entity it created or switched.
        shows = await _read_back(client, plan["calls"], results)
        error, unconfirmed = (error, unconfirmed) if shows else (error or "the platform accepted it but it could not be read back", True)
        error = error if unconfirmed else None
    elif unconfirmed or not error:
        shows = bool(read) and await _matches(client, read, plan["change"], plan["change"])
        if shows and unconfirmed and call is plan["calls"][-1]:
            unconfirmed = not await _replayed(client, call["tool"], sent)
        elif not shows:
            error, unconfirmed = error or "the platform accepted the change but it could not be read back", True
        error = error if unconfirmed else None
    status = "unconfirmed" if unconfirmed else "failed" if error else "executed"
    outcome = {"status": status, "error": error, "results": results}
    note = f"{plan['summary']}: {'done' if not error else f'{status}: {error}'}"[:500]
    entity = ((finding or {}).get("diagnosis") or {}).get("entity") or plan.get("entity") or {}
    with store.engine().begin() as conn:
        conn.execute(text("""UPDATE monitor.live_action_requests SET status = :s, result = CAST(:res AS jsonb), executed_at = NOW()
                             WHERE request_id = :r"""), {"s": status, "res": _json(outcome), "r": request_id})
        if finding is None:
            return {"request_id": request_id, **outcome, "summary": plan["summary"]}
        store.add_event(conn, finding["finding_id"], finding["state"], finding["state"], f"action by {user}: {note}",
                        {"kind": "action", "actor": user, "actor_type": "user", "at": datetime.now(UTC).isoformat(),
                         "entity_level": entity.get("level"), "entity_id": entity.get("id"),
                         "request_id": request_id, "action_id": row["action_id"], "approved_by": user,
                         "status": status, "change": plan.get("change"), "current": plan.get("current"), "error": error})
    return {"request_id": request_id, **outcome, "summary": plan["summary"]}


def _json(v: Any) -> str:
    return json.dumps(v, default=str)
