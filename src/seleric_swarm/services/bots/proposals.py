"""D-262: a bot proposes Meta ad changes; a named person approves; only then does the change run.

The model gets one tool, ``propose_ad_change``. It never sees a write tool or a confirmation token: the proposal is
checked against the live MCP guardrails with ``validate_only`` (brand allow list, write targets, +10 % raise cap,
budget cap, live state) and stored as a pending request in ``monitor.live_action_requests`` — the same table and the
same ``live_monitor.actions.approve`` the Monitoring one-click actions use. Approval happens in the API, never in a run.
The account is fixed by the runtime (the bot's brand), never taken from the model.
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from pydantic_ai import RunContext
from sqlalchemy import text

from seleric_swarm.agent.dependencies import SelericDeps
from seleric_swarm.services.bots import store

TOOL = store.PROPOSE_TOOL
IST = ZoneInfo("Asia/Kolkata")
MAX_CALLS = 6  # campaign → ad set → creative → ad is four; room for a status flip each side
_log = logging.getLogger("seleric.bots.proposals")

# The live D-238 Meta write tools a proposal may use. Uploads need a file a run cannot make; creatives_preview is a read.
META_WRITE_TOOLS: frozenset[str] = frozenset({
    "meta_campaigns_set_status", "meta_campaigns_update_budget", "meta_campaigns_update", "meta_campaigns_create",
    "meta_adsets_set_status", "meta_adsets_update_budget", "meta_adsets_update", "meta_adsets_update_targeting",
    "meta_adsets_create", "meta_ads_set_status", "meta_ads_create",
    "meta_creatives_create_image", "meta_creatives_create_video",
})
ENTITY_ARGS = ("campaign_id", "adset_id", "ad_id")
BUDGET_ARGS = ("daily_budget", "lifetime_budget")
RUNTIME_ARGS = ("brand_id", "account_id", "validate_only", "confirmation_token", "idempotency_key")


class ProposalError(ValueError):
    pass


def approvers() -> list[str]:
    """Who may approve (ADS_APPROVERS, comma separated). No login yet (B9): the name is recorded, not verified."""
    return [a.strip().lower() for a in os.getenv("ADS_APPROVERS", "").split(",") if a.strip()]


def end_of_ist_day(now: datetime) -> datetime:
    """A proposal is for today's spend plan: it stays approvable until midnight IST."""
    day = now.astimezone(IST).date() + timedelta(days=1)
    return datetime.combine(day, time(0, 0), tzinfo=IST)


def _target(call: dict[str, Any]) -> str:
    args = call["arguments"]
    entity = next((f"{k}={args[k]}" for k in ENTITY_ARGS if args.get(k)), None)
    return f"{call['tool']}:{entity or 'new:' + str(args.get('name') or '')}"


def _rupees(minor: Any) -> str:
    try:
        return f"₹{int(minor) / 100:,.2f}"
    except (TypeError, ValueError):
        return str(minor)


def budget_lines(call: dict[str, Any], current: dict[str, Any] | None) -> list[str]:
    """Rupee view of a budget change against the live value, so a paise/rupee slip is visible before approval."""
    out = []
    for key in BUDGET_ARGS:
        new = call["arguments"].get(key)
        if new is None:
            continue
        old = (current or {}).get(key)
        try:
            pct = f" ({(int(new) - int(old)) / int(old):+.0%})" if old else ""
        except (TypeError, ValueError):
            pct = ""
        out.append(f"{key}: {_rupees(old) if old is not None else 'unknown'} → {_rupees(new)}{pct}")
    return out


def clean_calls(calls: Any, account_id: str) -> list[dict[str, Any]]:
    """Check the model's calls and pin the account. Raises ProposalError with a message the model can act on."""
    if not isinstance(calls, list) or not calls:
        raise ProposalError("calls must be a non-empty list of {tool, arguments}")
    if len(calls) > MAX_CALLS:
        raise ProposalError(f"at most {MAX_CALLS} calls in one proposal")
    if not account_id:
        raise ProposalError("this brand has no Meta ad account configured; cannot propose")
    out = []
    for i, c in enumerate(calls):
        if not isinstance(c, dict) or c.get("tool") not in META_WRITE_TOOLS:
            raise ProposalError(f"call {i + 1}: tool must be one of {sorted(META_WRITE_TOOLS)}")
        args = {k: v for k, v in (c.get("arguments") or {}).items() if k not in RUNTIME_ARGS}
        args["account_id"] = account_id
        steps = {}
        for arg, ref in (c.get("from_steps") or {}).items():
            if not (isinstance(ref, list | tuple) and len(ref) == 2 and isinstance(ref[0], int) and 0 <= ref[0] < i
                    and isinstance(ref[1], str)):
                raise ProposalError(f"call {i + 1}: from_steps.{arg} must be [earlier_step_index, 'entity.id']")
            steps[arg] = [ref[0], ref[1]]
            args.pop(arg, None)
        out.append({"tool": c["tool"], "arguments": args, "from_steps": steps})
    return out


def _expire_old(conn: Any, bot_id: str) -> None:
    conn.execute(text("""UPDATE monitor.live_action_requests SET status = 'expired'
                         WHERE bot_id = :b AND status = 'previewed' AND expires_at < NOW()"""), {"b": bot_id})


async def propose(client: Any, bot: dict[str, Any], run_id: str, account_id: str, calls: Any, summary: str, reason: str,
                  engine: Callable[[], Any] = store.engine, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> dict[str, Any]:
    if client is None:
        raise ProposalError("Seleric MCP is not configured here (SELERIC_MCP_URL / SELERIC_MCP_TOKEN)")
    if not str(summary).strip() or not str(reason).strip():
        raise ProposalError("summary and reason are required")
    planned = clean_calls(calls, account_id)
    dedupe = "|".join(_target(c) for c in planned)
    with engine().begin() as conn:
        _expire_old(conn, bot["bot_id"])
        dup = conn.execute(text("""SELECT request_id FROM monitor.live_action_requests
                                   WHERE bot_id = :b AND dedupe_key = :k AND status = 'previewed'"""),
                           {"b": bot["bot_id"], "k": dedupe}).scalar()
        if dup:
            return {"status": "already_pending", "request_id": dup,
                    "message": "A change to the same target is already waiting for approval; not filed again. "
                               "Mention it; a person can reject it if this one should replace it."}
        pending = conn.execute(text("SELECT COUNT(*) FROM monitor.live_action_requests WHERE bot_id = :b AND status = 'previewed'"),
                               {"b": bot["bot_id"]}).scalar() or 0
    if pending >= int(bot["limits"]["max_pending_proposals"]):
        raise ProposalError(f"{pending} changes already wait for approval (limit {bot['limits']['max_pending_proposals']}); "
                            "list them in your answer instead of proposing more")

    checks, changes = [], []
    for c in planned:
        if c["from_steps"]:
            checks.append({"tool": c["tool"], "checked": False, "note": "checked when the step before it has run"})
            continue
        env = await client.raw(c["tool"], {**c["arguments"], "validate_only": True})
        if env.get("success") is False or env.get("error"):
            err = env.get("error") or {}
            raise ProposalError(f"{c['tool']}: Seleric MCP would refuse this: {err.get('message') or err.get('code') or env}")
        checks.append({"tool": c["tool"], "checked": True})
        changes += budget_lines(c, env.get("current"))  # the MCP's live read of the target (None for a create)

    request_id = f"lar_{uuid.uuid4().hex[:20]}"
    expires = end_of_ist_day(now())
    plan = {"summary": str(summary)[:300], "reason": str(reason)[:1000], "change": "; ".join(changes) or None,
            "current": None, "risk": "write", "entity": {}, "account_id": account_id, "checks": checks,
            "calls": planned}
    with engine().begin() as conn:
        conn.execute(text("""INSERT INTO monitor.live_action_requests(request_id, finding_id, action_id, plan, status,
                                 requested_by, expires_at, bot_id, bot_run_id, dedupe_key)
                             VALUES (:r, NULL, :a, CAST(:p AS jsonb), 'previewed', :u, :e, :b, :run, :k)"""),
                     {"r": request_id, "a": planned[0]["tool"], "p": json.dumps(plan, default=str), "u": f"bot:{bot['bot_id']}",
                      "e": expires, "b": bot["bot_id"], "run": run_id, "k": dedupe})
        store.add_activity(conn, run_id, bot["bot_id"], kind="note", tool=TOOL, target=dedupe[:200], outcome="completed",
                           scope="meta_ads:write", decision="awaiting approval",
                           summary=f"Proposed: {plan['summary']}", detail={"request_id": request_id, "change": plan["change"]})
    return {"status": "awaiting_approval", "request_id": request_id, "change": plan["change"], "checks": checks,
            "expires_at": expires.isoformat(),
            "message": "Proposed. Nothing has changed: a person must approve it in Seleric before it runs."}


def list_requests(conn: Any, bot_id: str, limit: int = 50) -> list[dict[str, Any]]:
    _expire_old(conn, bot_id)
    rows = conn.execute(text("""SELECT request_id, bot_run_id, plan, status, requested_by, approved_by, result, created_at,
                                       expires_at, executed_at
                                FROM monitor.live_action_requests WHERE bot_id = :b ORDER BY created_at DESC LIMIT :n"""),
                        {"b": bot_id, "n": limit}).mappings().all()
    return [{**dict(r), "summary": r["plan"].get("summary"), "reason": r["plan"].get("reason"), "change": r["plan"].get("change"),
             "calls": r["plan"].get("calls")} for r in rows]


def check_approver(name: str) -> str:
    who = (name or "").strip().lower()
    if who not in approvers():
        raise ProposalError("choose an approver from the list (ADS_APPROVERS)")
    return who


def run_of(conn: Any, bot_id: str, request_id: str) -> str | None:
    return conn.execute(text("SELECT bot_run_id FROM monitor.live_action_requests WHERE request_id = :r AND bot_id = :b"),
                        {"r": request_id, "b": bot_id}).scalar()


def reject(conn: Any, bot_id: str, request_id: str, approver: str) -> str:
    """Returns the run that proposed it (the activity row hangs off that run)."""
    who = check_approver(approver)
    run_id = conn.execute(text("""UPDATE monitor.live_action_requests SET status = 'rejected', approved_by = :u, executed_at = NOW()
                                  WHERE request_id = :r AND bot_id = :b AND status = 'previewed' RETURNING bot_run_id"""),
                          {"u": who, "r": request_id, "b": bot_id}).scalar()
    if run_id is None:
        raise ProposalError("no pending proposal with that id")
    return run_id


def build(bot: dict[str, Any], run_id: str, account_id: str, client_factory: Callable[[], Any] | None = None) -> list[Any]:
    """The run's proposal tool, bound to this bot, run and account."""

    def _client() -> Any:
        if client_factory is not None:
            return client_factory()
        from seleric_swarm.services.live_monitor.mcp import McpClient

        try:
            return McpClient()
        except RuntimeError:
            return None

    async def propose_ad_change(ctx: RunContext[SelericDeps], calls: list[dict[str, Any]], summary: str, reason: str) -> str:
        """Propose a Meta ad change for a person to approve. Nothing changes until they approve it in Seleric.

        ``calls``: the Meta write calls in order, each {"tool": ..., "arguments": {...}} and optionally
        "from_steps": {"<arg>": [<earlier step index>, "entity.id"]} to use an id a previous step creates
        (e.g. a new ad set's campaign_id). Tools: meta_campaigns_set_status / _update_budget / _update / _create,
        meta_adsets_set_status / _update_budget / _update / _update_targeting / _create, meta_ads_set_status /
        _create, meta_creatives_create_image / _create_video. Budgets are MINOR units (paise): ₹1,500 = 150000.
        Creates are always made PAUSED. Do not pass brand_id or account_id: the runtime sets the account.
        ``summary``: one line a person reads ("Cut <campaign name> daily budget ₹20,000 → ₹15,000").
        ``reason``: the evidence (figures, normal range) behind the change.
        Returns awaiting_approval with the rupee change, already_pending, or why the MCP would refuse it.
        """
        client = _client()
        try:
            out = await propose(client, bot, run_id, account_id, calls, summary, reason)
        except ProposalError as exc:
            return json.dumps({"status": "refused", "message": str(exc)})
        finally:
            if client is not None:
                await client.aclose()
        return json.dumps(out, default=str)

    return [propose_ad_change]
