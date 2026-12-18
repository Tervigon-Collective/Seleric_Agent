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
from seleric_swarm.services import creatives
from seleric_swarm.services.bots import live_state, store

TOOL = store.PROPOSE_TOOL
IST = ZoneInfo("Asia/Kolkata")
MAX_CALLS = 20  # a video launch with two ad sets is 13 steps
_log = logging.getLogger("seleric.bots.proposals")

# The live D-238 Meta write tools a proposal may use. Uploads take a file uploaded in the chat (D-267); creatives_preview is a read.
META_WRITE_TOOLS: frozenset[str] = frozenset({
    "meta_assets_upload_image", "meta_assets_upload_video",
    "meta_campaigns_set_status", "meta_campaigns_update_budget", "meta_campaigns_update", "meta_campaigns_create",
    "meta_adsets_set_status", "meta_adsets_update_budget", "meta_adsets_update", "meta_adsets_update_targeting",
    "meta_adsets_create", "meta_ads_set_status", "meta_ads_create",
    "meta_creatives_create_image", "meta_creatives_create_video",
})
ENTITY_ARGS = ("campaign_id", "adset_id", "ad_id")
BUDGET_ARGS = ("daily_budget", "lifetime_budget")
RUNTIME_ARGS = ("brand_id", "account_id", "validate_only", "confirmation_token", "idempotency_key", "file_url")
CONVERSION_GOALS = ("OFFSITE_CONVERSIONS", "VALUE")  # Meta refuses these without a pixel
CREATIVE_TOOLS = ("meta_creatives_create_image", "meta_creatives_create_video")


def _is_ref(v: Any) -> bool:
    return isinstance(v, list | tuple) and len(v) == 2 and isinstance(v[0], int) and str(v[1]).startswith("entity.")


def normalise(call: dict[str, Any]) -> dict[str, Any]:
    """Shapes models write that mean the same call: from_steps inside arguments, an id given inline as
    [step, "entity.id"], and Meta's raw object_story_spec instead of the tool's flat message / link / call_to_action."""
    args = dict(call.get("arguments") or {})
    steps = {**(args.pop("from_steps", None) or {}), **(call.get("from_steps") or {})}
    steps.update({k: list(v) for k, v in args.items() if _is_ref(v)})
    args = {k: v for k, v in args.items() if k not in steps}
    spec = args.pop("object_story_spec", None)
    if isinstance(spec, dict):
        data = spec.get("link_data") or spec.get("video_data") or {}
        args.setdefault("page_id", spec.get("page_id"))
        for key in ("message", "link", "call_to_action", "image_url"):
            if data.get(key) is not None:
                args.setdefault(key, data[key])
        if call.get("tool") == "meta_creatives_create_video":
            args.pop("link", None)  # a video creative carries its link in call_to_action.value.link
        args = {k: v for k, v in args.items() if v is not None}
    return {**call, "arguments": args, "from_steps": steps}


def brand_defaults(args: dict[str, Any], tool: str) -> dict[str, Any]:
    """The brand's Facebook page and purchase pixel (META_PAGE_ID / META_PIXEL_ID), so the model need not know them."""
    page, pixel = os.getenv("META_PAGE_ID", ""), os.getenv("META_PIXEL_ID", "")
    if tool in CREATIVE_TOOLS and page:  # always the brand's own page: the ad account can also publish as other brands
        args["page_id"] = page
    if (tool == "meta_adsets_create" and pixel and not args.get("promoted_object")
            and args.get("optimization_goal") in CONVERSION_GOALS):
        args["promoted_object"] = {"pixel_id": pixel, "custom_event_type": "PURCHASE"}
    if (tool == "meta_campaigns_create" and not args.get("bid_strategy")
            and (args.get("daily_budget") or args.get("lifetime_budget"))):
        # Live test 2026-12-04: a budgeted campaign without one makes Meta refuse every ad set ("Bid amount required").
        args["bid_strategy"] = "LOWEST_COST_WITHOUT_CAP"
    if tool == "meta_adsets_create" and isinstance(args.get("targeting"), dict):
        # Graph v24+ refuses an ad set whose targeting has no Advantage audience flag; 0 = exactly the targeting given.
        args["targeting"] = {"targeting_automation": {"advantage_audience": 0}, **args["targeting"]}
    return args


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
        c = normalise(c)
        args = {k: v for k, v in (c.get("arguments") or {}).items() if k not in RUNTIME_ARGS}
        args["account_id"] = account_id
        args = brand_defaults(args, c["tool"])
        steps = {}
        for arg, ref in (c.get("from_steps") or {}).items():
            if not (isinstance(ref, list | tuple) and len(ref) == 2 and isinstance(ref[0], int) and 0 <= ref[0] < i
                    and isinstance(ref[1], str)):
                raise ProposalError(f"call {i + 1}: from_steps.{arg} must be [earlier_step_index, 'entity.id']")
            steps[arg] = [ref[0], ref[1]]
            args.pop(arg, None)
        out.append({"tool": c["tool"], "arguments": args, "from_steps": steps})
    return out


async def _check(client: Any, tool: str, args: dict[str, Any]) -> dict[str, Any]:
    """The MCP's validate_only answer; a transport or parse failure is a refusal the model can read, not a crashed run."""
    try:
        return await client.raw(tool, args)
    except Exception as exc:
        raise ProposalError(f"{tool}: the Seleric MCP could not check this call ({type(exc).__name__}: {str(exc)[:200]}); "
                            "check the arguments (ids from earlier steps go in from_steps) and try once more") from exc


async def check_arguments(client: Any, planned: list[dict[str, Any]]) -> None:
    """Every step against the live tool definitions. The MCP ignores an argument it does not know (a headline would be
    lost without an error), and a step that waits for an earlier id is not checked by validate_only before approval."""
    try:
        schemas = await client.schemas()
    except Exception as exc:
        raise ProposalError(f"the Seleric MCP could not be reached to check this plan ({type(exc).__name__}); try again later") from exc
    problems = []
    for i, c in enumerate(planned):
        schema = schemas.get(c["tool"])
        if schema is None:
            problems.append(f"call {i + 1} {c['tool']}: not available on the Seleric MCP")
            continue
        known = set(schema.get("properties") or {}) - set(RUNTIME_ARGS) | {"account_id"}
        given = {*c["arguments"], *c["from_steps"]}
        uploads = {"creative"} if c["tool"] in creatives.UPLOAD_TOOLS else set()
        unknown = given - known - uploads
        missing = set(schema.get("required") or []) - given - set(RUNTIME_ARGS)
        if unknown or missing:
            problems.append(f"call {i + 1} {c['tool']}:" + (f" does not take {sorted(unknown)};" if unknown else "")
                            + (f" needs {sorted(missing)};" if missing else "") + f" it takes {sorted(known - {'account_id'} | uploads)}")
    if problems:
        raise ProposalError("\n".join(problems) + "\nFix these and file again. A setting no tool takes cannot be made: leave it "
                            "out and name it in the reason.")


def _expire_old(conn: Any, bot_id: str) -> None:
    conn.execute(text("""UPDATE monitor.live_action_requests SET status = 'expired'
                         WHERE bot_id = :b AND status = 'previewed' AND expires_at < NOW()"""), {"b": bot_id})


async def propose(client: Any, bot: dict[str, Any], run_id: str | None, account_id: str, calls: Any, summary: str, reason: str,
                  engine: Callable[[], Any] = store.engine, now: Callable[[], datetime] = lambda: datetime.now(UTC),
                  thread_id: str | None = None, requested_by: str | None = None) -> dict[str, Any]:
    """``run_id`` is the bot run that proposes; a main-chat proposal (D-267) has none and passes its ``thread_id``."""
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

    await check_arguments(client, planned)
    checks, changes, files = [], [], []
    for c in planned:
        if c["tool"] in creatives.UPLOAD_TOOLS:
            with engine().begin() as conn:
                try:
                    found = creatives.check_call(conn, c["tool"], c["arguments"], bot_id=bot["bot_id"], thread_id=thread_id)
                except creatives.CreativeError as exc:
                    raise ProposalError(str(exc)) from exc
            files.append({"key": c["arguments"]["creative"], **found})
            c["arguments"].setdefault("name", found["filename"])  # Meta's image upload names the file by this
            try:  # the MCP checks the account and policy; the link is made again, fresh, at approval
                probe = {**c["arguments"], "file_url": creatives.signed_url(c["arguments"]["creative"])}
            except creatives.CreativeError as exc:
                raise ProposalError(str(exc)) from exc
            probe.pop("creative")
            env = await _check(client, c["tool"], {**probe, "validate_only": True})
            if env.get("success") is False or env.get("error"):
                err = env.get("error") or {}
                raise ProposalError(f"{c['tool']}: Seleric MCP would refuse this: {err.get('message') or err.get('code') or env}")
            checks.append({"tool": c["tool"], "checked": True})
            continue
        if c["from_steps"]:
            checks.append({"tool": c["tool"], "checked": False, "note": "checked when the step before it has run"})
            continue
        env = await _check(client, c["tool"], {**c["arguments"], "validate_only": True})
        if env.get("success") is False or env.get("error"):
            err = env.get("error") or {}
            raise ProposalError(f"{c['tool']}: Seleric MCP would refuse this: {err.get('message') or err.get('code') or env}")
        checks.append({"tool": c["tool"], "checked": True})
        changes += budget_lines(c, env.get("current"))  # the MCP's live read of the target (None for a create)

    request_id = f"lar_{uuid.uuid4().hex[:20]}"
    expires = end_of_ist_day(now())
    plan = {"summary": str(summary)[:300], "reason": str(reason)[:3000], "change": "; ".join(changes) or None,
            "current": None, "risk": "write", "entity": {}, "account_id": account_id, "checks": checks,
            "calls": planned, "creatives": files}
    with engine().begin() as conn:
        conn.execute(text("""INSERT INTO monitor.live_action_requests(request_id, finding_id, action_id, plan, status,
                                 requested_by, expires_at, bot_id, bot_run_id, dedupe_key)
                             VALUES (:r, NULL, :a, CAST(:p AS jsonb), 'previewed', :u, :e, :b, :run, :k)"""),
                     {"r": request_id, "a": planned[0]["tool"], "p": json.dumps(plan, default=str),
                      "u": requested_by or f"bot:{bot['bot_id']}",
                      "e": expires, "b": bot["bot_id"], "run": run_id, "k": dedupe})
        if run_id:  # activity hangs off a bot run; a main-chat proposal shows in the approval panel only
            store.add_activity(conn, run_id, bot["bot_id"], kind="note", tool=TOOL, target=dedupe[:200], outcome="completed",
                               scope="meta_ads:write", decision="awaiting approval",
                               summary=f"Proposed: {plan['summary']}", detail={"request_id": request_id, "change": plan["change"]})
    return {"status": "awaiting_approval", "request_id": request_id, "change": plan["change"], "checks": checks,
            "expires_at": expires.isoformat(),
            "message": f"Proposed. Nothing has changed: a person must approve it in Seleric (Bots → {bot.get('name') or 'Marketing'} "
                       "→ Waiting for approval) before it runs."}


def target(calls: Any) -> dict[str, Any] | None:
    """D-280: the one campaign a filed change touches, in the decision ledger's terms ({campaign_key, change, after}),
    so Decide can show it beside the bots' advice for that campaign. None for launches and multi-campaign changes."""
    keys = {f"id={c['arguments']['campaign_id']}" for c in calls or [] if (c.get("arguments") or {}).get("campaign_id")}
    if len(keys) != 1 or any(not (c.get("arguments") or {}).get("campaign_id") for c in calls):
        return None
    out: dict[str, Any] = {"campaign_key": keys.pop(), "change": None, "after": None}
    for c in calls:
        args = c["arguments"]
        if c["tool"] == "meta_campaigns_set_status" and args.get("status") in ("PAUSED", "ACTIVE"):
            out["change"] = "pause" if args["status"] == "PAUSED" else "resume"
        elif c["tool"] == "meta_campaigns_update_budget" and args.get("daily_budget") is not None:
            out["change"], out["after"] = "budget", int(args["daily_budget"]) / 100  # Meta takes paise
    return out


def list_requests(conn: Any, bot_id: str, limit: int = 50) -> list[dict[str, Any]]:
    _expire_old(conn, bot_id)
    rows = conn.execute(text("""SELECT request_id, bot_run_id, plan, status, requested_by, approved_by, result, created_at,
                                       expires_at, executed_at
                                FROM monitor.live_action_requests WHERE bot_id = :b ORDER BY created_at DESC LIMIT :n"""),
                        {"b": bot_id, "n": limit}).mappings().all()
    return [{**dict(r), "summary": r["plan"].get("summary"), "reason": r["plan"].get("reason"), "change": r["plan"].get("change"),
             "calls": r["plan"].get("calls"), "creatives": r["plan"].get("creatives") or [],
             "target": target(r["plan"].get("calls"))} for r in rows]


def check_approver(name: str, *, trusted: bool = False) -> str:
    """A name from ADS_APPROVERS, or the signed-in person the route already checked."""
    who = (name or "").strip().lower()
    if trusted:
        if len(who) < 3:
            raise ProposalError("signed-in account has no name")
        return who
    if who not in approvers():
        raise ProposalError("choose an approver from the list (ADS_APPROVERS)")
    return who


def run_of(conn: Any, bot_id: str, request_id: str) -> str | None:
    return conn.execute(text("SELECT bot_run_id FROM monitor.live_action_requests WHERE request_id = :r AND bot_id = :b"),
                        {"r": request_id, "b": bot_id}).scalar()


def reject(conn: Any, bot_id: str, request_id: str, approver: str, *, trusted: bool = False) -> str | None:
    """Returns the run that proposed it (the activity row hangs off that run)."""
    who = check_approver(approver, trusted=trusted)
    row = conn.execute(text("""UPDATE monitor.live_action_requests SET status = 'rejected', approved_by = :u, executed_at = NOW()
                               WHERE request_id = :r AND bot_id = :b AND status = 'previewed' RETURNING bot_run_id"""),
                       {"u": who, "r": request_id, "b": bot_id}).first()
    if row is None:
        raise ProposalError("no pending proposal with that id")
    return row[0]  # None for a main-chat proposal (D-267)


def auto_apply_on(bot: dict[str, Any]) -> bool:
    """Bot limit auto_apply=1: newly filed proposals run without a person (still gated by ADS_ACTIONS_ENABLED)."""
    try:
        return int((bot.get("limits") or {}).get("auto_apply") or 0) == 1
    except (TypeError, ValueError):
        return False


def _entity_haystack(row: dict[str, Any]) -> str:
    plan = row.get("plan") or {}
    return " ".join(str(x or "") for x in (row.get("summary"), plan.get("summary"), row.get("change"), plan.get("change"),
                                           row.get("reason"), plan.get("reason")))


def match_pending(conn: Any, bot_id: str, run_id: str, proposal: dict[str, Any] | None) -> dict[str, Any] | None:
    """The previewed Meta request for this decision: same run + entity in the summary/change, or the only pending for the run."""
    from seleric_swarm.services.bots.tracking import _squash

    _expire_old(conn, bot_id)
    rows = [dict(r) for r in conn.execute(text("""SELECT request_id, bot_run_id, plan, status, requested_by, approved_by, result,
                                                         created_at, expires_at, executed_at
                                                  FROM monitor.live_action_requests
                                                  WHERE bot_id = :b AND bot_run_id = :r AND status = 'previewed'
                                                  ORDER BY created_at"""),
                                          {"b": bot_id, "r": run_id}).mappings()]
    if not rows:
        return None
    shaped = [{**r, "summary": (r["plan"] or {}).get("summary"), "reason": (r["plan"] or {}).get("reason"),
               "change": (r["plan"] or {}).get("change"), "calls": (r["plan"] or {}).get("calls"),
               "creatives": (r["plan"] or {}).get("creatives") or []} for r in rows]
    if len(shaped) == 1:
        return shaped[0]
    entity = _squash(str((proposal or {}).get("entity") or ""))
    if len(entity) < 4:
        return None
    hits = [r for r in shaped if entity in _squash(_entity_haystack(r))]
    return hits[0] if len(hits) == 1 else None


def _campaign_id_from_key(key: str) -> str | None:
    for part in str(key).split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            if k in ("campaign_id", "id") and v:
                return v
    return None


def calls_from_report(proposal: dict[str, Any], campaign_id: str) -> list[dict[str, Any]]:
    """Budget/status report proposals → one Meta write call. Budgets in the report are rupees; Meta wants paise.

    A proposed budget of ₹0 is a pause (Meta refuses a zero daily budget); the brief writes it that way.
    """
    field = " ".join(str(proposal.get("field") or "").casefold().split())
    proposed = proposal.get("proposed")
    if field in ("daily budget", "lifetime budget"):
        if proposed is None:
            raise ProposalError("this proposal has no new budget value to apply")
        try:
            paise = int(round(float(proposed) * 100))
        except (TypeError, ValueError) as exc:
            raise ProposalError(f"proposed budget is not a number: {proposed!r}") from exc
        if paise <= 0:  # ₹0 / negative = pause; Meta will not take a zero budget
            return [{"tool": "meta_campaigns_set_status", "arguments": {"campaign_id": campaign_id, "status": "PAUSED"}}]
        arg = "daily_budget" if field.startswith("daily") else "lifetime_budget"
        return [{"tool": "meta_campaigns_update_budget", "arguments": {"campaign_id": campaign_id, arg: paise}}]
    if field == "status":
        status = str(proposed or "").strip().upper()
        if status not in ("ACTIVE", "PAUSED"):
            # Report sometimes only says "pause" / "review" with null proposed — accept common words in reason/condition.
            blob = " ".join(str(proposal.get(k) or "") for k in ("reason", "condition", "entity")).casefold()
            if "pause" in blob or "paused" in blob:
                status = "PAUSED"
            elif "activ" in blob or "resume" in blob or "unpause" in blob:
                status = "ACTIVE"
            else:
                raise ProposalError("status proposals need proposed ACTIVE or PAUSED")
        return [{"tool": "meta_campaigns_set_status", "arguments": {"campaign_id": campaign_id, "status": status}}]
    raise ProposalError(f"only daily budget, lifetime budget, or status can be applied from a report (got {field or 'blank'})")


def _pause_call(calls: list[dict[str, Any]]) -> bool:
    """True when the only change is setting a campaign to PAUSED (incl. a ₹0 budget mapped that way)."""
    return (len(calls) == 1 and calls[0].get("tool") == "meta_campaigns_set_status"
            and str((calls[0].get("arguments") or {}).get("status") or "").upper() == "PAUSED")


async def resolve_campaign(client: Any, account_id: str, entity: str) -> dict[str, Any]:
    """Live Meta campaign row (id, status, …) for a report entity name (same matcher as decision tracking)."""
    from seleric_swarm.services.bots.schedule import _row_key
    from seleric_swarm.services.bots.tracking import matched

    if client is None:
        raise ProposalError("Seleric MCP is not configured here (SELERIC_MCP_URL / SELERIC_MCP_TOKEN)")
    env = await _check(client, "meta_campaigns_list",
                       {"account_id": account_id, "status": ["ACTIVE", "PAUSED"], "limit": 500})
    if env.get("success") is False or env.get("error"):
        err = env.get("error") or {}
        raise ProposalError(f"could not list Meta campaigns: {err.get('message') or err.get('code') or env}")
    data = [r for r in (env.get("data") if isinstance(env.get("data"), list) else []) if isinstance(r, dict)]
    names = {_row_key(r): str(r.get("name") or "") for r in data}
    key = matched(entity, names)
    if not key:
        raise ProposalError(f"no Meta campaign matched {entity!r}; check the name or file the change with propose_ad_change")
    cid = _campaign_id_from_key(key)
    if not cid:
        raise ProposalError(f"matched {entity!r} but could not read its campaign id")
    row = next((r for r in data if str(r.get("id") or "") == cid), None) or {}
    return {"id": cid, "status": str(row.get("status") or row.get("effective_status") or "").upper(), "name": row.get("name")}


async def resolve_campaign_id(client: Any, account_id: str, entity: str) -> str:
    """Live Meta campaign id for a report entity name (same matcher as decision tracking)."""
    return (await resolve_campaign(client, account_id, entity))["id"]


async def fresh_live(client: Any, account_id: str) -> dict[str, Any]:
    """A fresh read of the account's ACTIVE campaigns and ACTIVE ads, in the shape live_state judges."""
    from seleric_swarm.services.bots.schedule import _row_key, project

    out: dict[str, Any] = {}
    now = datetime.now(UTC).isoformat()
    for tool, fields in ((live_state.CAMPAIGNS, ["effective_status", "daily_budget", "lifetime_budget", "updated_time"]),
                         (live_state.ADS, ["campaign_id", "effective_status"])):
        status = live_state.SERVING if tool == live_state.ADS else ["ACTIVE"]
        env = await _check(client, tool, {"account_id": account_id, "status": status, "limit": 500})
        paging = env.get("paging") or {}
        if env.get("success") is False or env.get("error") or paging.get("has_next"):
            raise ProposalError(f"could not read what is live on Meta right now ({tool}); try again in a minute")
        rows = project(env, fields) or {}
        names = {_row_key(r): str(r.get("name") or "") for r in env.get("data") or [] if isinstance(r, dict)}
        out[tool] = {"rows": rows, "names": names, "checked_at": now}
    return live_state.annotate(out)


def guardrail(proposal: dict[str, Any], live: dict[str, Any], names: dict[str, str], brand_id: Any,
              key: str | None = None) -> None:
    """The brand's limits on a budget change, on the live value: step size, floor, and time since the last change."""
    from seleric_swarm.services.bots.tracking import _rs, matched
    from seleric_swarm.services.live_monitor.config import meta_tenant

    field = " ".join(str(proposal.get("field") or "").casefold().split())
    tenant = meta_tenant(int(brand_id)) if brand_id is not None else None
    camps = live.get(live_state.CAMPAIGNS) or {}
    key = key or matched(str(proposal.get("entity") or ""), {**names, **(camps.get("names") or {})})
    row = (camps.get("rows") or {}).get(key or "") or {}
    if tenant is None or "budget" not in field or not row:
        return
    limits = tenant.actions
    try:
        cur = float(row.get("lifetime_budget" if field.startswith("lifetime") else "daily_budget") or 0)
        new = float(proposal.get("proposed"))
    except (TypeError, ValueError):
        return
    if new <= 0:
        return  # a pause: no size or floor to check
    floor = limits.min_daily_budget_minor / 100
    if field.startswith("daily") and new < floor:
        raise ProposalError(f"{_rs(new)} is below the {_rs(floor)} a-day floor; pause the campaign instead")
    if cur and abs(new - cur) / cur * 100 > limits.budget_step_pct + 0.5:
        raise ProposalError(f"{_rs(cur)} → {_rs(new)} is a {abs(new - cur) / cur:.0%} step; the limit is "
                            f"{limits.budget_step_pct}% per change")
    changed = str(row.get("updated_time") or "")
    if changed and limits.min_hours_between_changes:
        try:
            last = datetime.strptime(changed, "%Y-%m-%dT%H:%M:%S%z")
        except ValueError:
            return
        wait = last + timedelta(hours=limits.min_hours_between_changes) - datetime.now(UTC)
        if wait.total_seconds() > 0:
            raise ProposalError(f"this campaign was last changed at {last.astimezone(IST).strftime('%H:%M')} IST; "
                                f"the limit is one change per {limits.min_hours_between_changes} hours, so wait until "
                                f"{(last + timedelta(hours=limits.min_hours_between_changes)).astimezone(IST).strftime('%H:%M')} IST")


def _record_taken(conn: Any, bot: dict[str, Any], proposal: dict[str, Any], live: dict[str, Any], names: dict[str, str],
                  who: str, out: dict[str, Any]) -> None:
    """D-274: an executed approval takes the decision it answers (and opens one if the brief's was never recorded)."""
    from seleric_swarm.services.bots import decisions
    from seleric_swarm.services.bots.tracking import _rs, matched

    change = decisions.kind_of(proposal)
    known = {**names, **((live.get(live_state.CAMPAIGNS) or {}).get("names") or {})}
    key = matched(str(proposal.get("entity") or ""), known)
    if out.get("status") != "executed" or not change or not key or bot.get("brand_id") is None:
        return
    cur, new = proposal.get("current"), proposal.get("proposed")
    value = f": {_rs(float(cur))} → {_rs(float(new))} a day" if change in ("cut", "raise") else ""
    decisions.taken(conn, brand_id=int(bot["brand_id"]), key=key, name=known.get(key, ""), change=change,
                    by=f"approved by {who}", line=f"**Approved by {who} and applied on Meta**{value}.",
                    before=cur, after=new if change in ("cut", "raise") else None)


async def approve_report_proposal(client: Any, bot: dict[str, Any], run: dict[str, Any], index: int, approver: str,
                                  account_id: str, auto: bool = False, *, trusted: bool = False) -> dict[str, Any]:
    """Approve the decision at report.proposals[index]: reuse a pending request, or file from the report then approve.

    A pause that is already live on Meta is recorded as executed without another write. ``auto``: the bot approves
    itself (auto_execute) — every call must pass auto_hold, and a request already waiting is left to its person.
    """
    from seleric_swarm.services.live_monitor import actions

    who = f"bot:{bot['bot_id']}:auto" if auto else check_approver(approver, trusted=trusted)
    report = run.get("report") or {}
    proposals_list = list(report.get("proposals") or [])
    if index < 0 or index >= len(proposals_list):
        raise ProposalError("no proposal at that index on this run")
    proposal = proposals_list[index]
    with store.engine().begin() as conn:
        pending = match_pending(conn, bot["bot_id"], run["run_id"], proposal)
    request_id = pending["request_id"] if pending else None
    names = (((report.get("live_state") or {}).get(live_state.CAMPAIGNS) or {}).get("names")) or {}
    now = await fresh_live(client, account_id)
    seen = live_state.verdict(proposal, now, names)
    if seen and seen["state"] == "done":  # Meta already shows it: record it so the item clears, write nothing
        out = {"status": "executed", "summary": str(proposal.get("entity") or ""), "error": None, "already": True,
               "message": seen["note"]}
        with store.engine().begin() as conn:
            store.add_activity(conn, run["run_id"], bot["bot_id"], kind="note", tool="approve_ad_change",
                               target=str(proposal.get("entity") or ""), outcome="completed", scope="meta_ads:write",
                               decision=f"approved by {who} (already live)", summary=seen["note"], detail=out)
        return out
    if seen and seen["state"] != "open":
        raise ProposalError(seen["note"])
    guardrail(proposal, now, names, bot.get("brand_id"))
    if auto and request_id is not None:
        raise ProposalError("a change for this campaign is already waiting for a person's approval")
    if request_id is None:
        entity = str(proposal.get("entity") or "").strip()
        if not entity:
            raise ProposalError("this proposal has no campaign name to resolve")
        live = await resolve_campaign(client, account_id, entity)
        campaign_id = live["id"]
        calls = calls_from_report(proposal, campaign_id)
        field = str(proposal.get("field") or "value")
        cur, prop = proposal.get("current"), proposal.get("proposed")
        if _pause_call(calls):
            summary = f"Pause {entity}"
        else:
            summary = (f"{'Cut' if (cur is not None and prop is not None and prop < cur) else 'Set'} {entity} {field}"
                       + (f" ₹{cur:,.0f} → ₹{prop:,.0f}" if isinstance(cur, (int, float)) and isinstance(prop, (int, float))
                          else f" → {prop}" if prop is not None else ""))
        # Already paused on Meta: nothing to run; treat Approve as done so Needs you can clear.
        if _pause_call(calls) and live["status"] == "PAUSED":
            out = {"status": "executed", "summary": summary, "error": None, "already": True,
                   "message": f"{entity} is already paused on Meta; nothing to change."}
            with store.engine().begin() as conn:
                store.add_activity(conn, run["run_id"], bot["bot_id"], kind="note", tool="approve_ad_change",
                                   target=campaign_id, outcome="completed", scope="meta_ads:write",
                                   decision=f"approved by {who} (already paused)",
                                   summary=out["message"], detail=out)
            return out
        if auto and (hold := await auto_hold(client, bot, account_id, calls)):
            raise ProposalError(hold)
        reason = str(proposal.get("reason") or proposal.get("condition") or "Approved from the Needs action card.")
        filed = await propose(client, bot, run["run_id"], account_id, calls, summary[:300], reason[:1000],
                              requested_by=f"approve-report:{who}")
        if filed.get("status") == "already_pending":
            if auto:
                raise ProposalError("a change for this campaign is already waiting for a person's approval")
            request_id = filed["request_id"]
        elif filed.get("status") == "awaiting_approval":
            request_id = filed["request_id"]
        else:
            raise ProposalError(filed.get("message") or "could not file this change")
    out = await actions.approve(client, request_id, who, bot_id=bot["bot_id"])
    with store.engine().begin() as conn:
        _record_taken(conn, bot, proposal, now, names, who, out)
        store.add_activity(conn, run["run_id"], bot["bot_id"], kind="note", tool="approve_ad_change", target=request_id,
                           outcome="completed" if out.get("status") == "executed" else "failed", scope="meta_ads:write",
                           decision=f"approved by {who}",
                           summary=f"{out.get('summary')}: {out.get('status')}"
                                   + (f" ({out['error']})" if out.get("error") else ""),
                           detail=out)
    return out


def policy_text(bot: dict[str, Any], tenant: Any, owned: dict[str, str]) -> str:
    """"Your limits" for the brief, rendered from the brand's action limits and this bot's scope: the one copy the
    system enforces (auto_hold, submit_run_result), so instructions and skills never restate a number."""
    if tenant is None:
        return ""
    from seleric_swarm.services.bots.tracking import _rs

    a = tenant.actions
    lines = [
        "Your limits (set by the team on the Live monitoring and Bots pages and enforced by the system; never restate "
        "other numbers from memory):",
        "- " + ("Cuts and pauses inside these limits may apply without a person; everything else waits for approval."
                if auto_apply_on(bot) else "Every change you propose is filed for a person to approve; nothing applies by itself."),
        f"- A daily budget moves at most {a.budget_step_pct}% per change (a raise at most "
        f"{min(a.budget_step_pct, a.max_raise_pct)}% of the live budget), never below {_rs(a.min_daily_budget_minor / 100)} a day, "
        f"and at least {a.min_hours_between_changes} hours apart on one campaign.",
    ]
    if scope := pilot(bot):
        names = ", ".join(f"{n} (id {c})" for c, n in scope["campaigns"].items())
        lines.append(f"- You pilot only {names}; approved daily-budget ceiling {_rs(float(scope['max_daily_budget']))}. "
                     "Never act on, or propose for, any other campaign.")
    if owned:
        lines.append(f"- Piloted by another bot, so leave them alone: {', '.join(sorted(set(owned.values())))}.")
    return "\n".join(lines)


def pilot(bot: dict[str, Any]) -> dict[str, Any]:
    """The bot's scope (Campaign Pilot): {"campaigns": {id: name}, "max_daily_budget": rupees}, else {}. It lives on the
    bot row (migration 036), set on the Bots page, so piloting another campaign is a setting, not a deploy."""
    return dict(bot.get("scope") or {})


def owned_elsewhere(bot: dict[str, Any]) -> dict[str, str]:
    """Campaigns {id: name} another enabled bot of this brand pilots: no other bot acts on them (owner 2026-12-11)."""
    with store.engine().begin() as conn:
        others = [b for b in store.list_bots(conn) if b["bot_id"] != bot.get("bot_id") and b.get("enabled")
                  and str(b.get("brand_id")) == str(bot.get("brand_id"))]
    return {str(k): str(v) for b in others for k, v in (pilot(b).get("campaigns") or {}).items()}


def drop_owned(bot: dict[str, Any], items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Report decisions minus those on a campaign another bot pilots (by its exact live name)."""
    from seleric_swarm.services.bots.tracking import _squash

    names = {_squash(n) for n in owned_elsewhere(bot).values()}
    return [p for p in items if _squash(str(p.get("entity") or "")) not in names]


async def auto_hold(client: Any, bot: dict[str, Any], account_id: str, calls: list[dict[str, Any]],
                    fresh: bool = True) -> str | None:
    """Why a change must wait for a person instead of auto-applying, or None. Auto-apply covers only campaign
    daily-budget cuts and pauses, on fresh hourly data, inside the brand's step / floor / gap limits."""
    from seleric_swarm.services.bots import plan
    from seleric_swarm.services.bots.tracking import _rs
    from seleric_swarm.services.live_monitor.config import meta_tenant

    tenant = meta_tenant(int(bot["brand_id"])) if bot.get("brand_id") is not None else None
    if tenant is None:
        return "this brand has no action limits configured"
    own = {str(k) for k in (pilot(bot).get("campaigns") or {})}
    cap = float(pilot(bot).get("max_daily_budget") or 0)
    for c in calls:
        a = c.get("arguments") or {}
        budget = c.get("tool") == "meta_campaigns_update_budget" and a.get("daily_budget") is not None and "lifetime_budget" not in a
        pause = c.get("tool") == "meta_campaigns_set_status" and a.get("status") == "PAUSED"
        ad_pause = own and c.get("tool") == "meta_ads_set_status" and a.get("status") == "PAUSED" and a.get("ad_id")
        if not (a.get("campaign_id") or ad_pause) or not (budget or pause or ad_pause) or c.get("from_steps"):
            return ("only budget changes and pauses on its own campaign run without a person" if own
                    else "only campaign daily-budget changes and pauses run without a person")
    now = datetime.now(UTC)
    # fresh=False: a stop rule decided on live Meta data, so warehouse lag must not block the pause
    env = await client.raw("build_dataset_query", plan.coverage_args(str(bot["brand_id"]), now.astimezone(IST).date())) if fresh else {}
    body = env.get("data") if isinstance(env.get("data"), dict) else env
    if fresh and (why := plan.stale_sources(body.get("sources") or [], now, tenant.actions.max_data_age_minutes)):
        return "data is not fresh enough to act on: " + "; ".join(why)
    live = await fresh_live(client, account_id)
    names = (live.get(live_state.CAMPAIGNS) or {}).get("names") or {}
    ads = (live.get(live_state.ADS) or {}).get("rows") or {}
    taken = owned_elsewhere(bot)
    for c in calls:
        a = c["arguments"]
        if c["tool"] == "meta_ads_set_status":
            ad = next((r for k, r in ads.items() if f"id={a['ad_id']}" in k.split(",")), None)
            if ad is None or str(ad.get("campaign_id")) not in own:
                return f"ad {a['ad_id']} is not serving in a campaign this bot pilots"
            continue
        cid = str(a["campaign_id"])
        if own and cid not in own:
            return f"campaign {cid} is not one this bot pilots"
        if cid in taken:
            return f"{taken[cid]} is piloted by another bot; it decides changes there"
        key = next((k for k in names if f"id={cid}" in k.split(",")), None)
        if key is None:
            return f"campaign {cid} is not active on Meta right now"
        if c["tool"] == "meta_campaigns_update_budget":
            live_budget = float(((live[live_state.CAMPAIGNS].get("rows") or {}).get(key) or {}).get("daily_budget") or 0)
            new = int(a["daily_budget"]) / 100
            if not live_budget or (new > live_budget and not cap):
                return "budget raises wait for a person; only cuts and pauses run on their own"
            if new > live_budget and new > cap:
                return f"{_rs(new)} is above this bot's approved {_rs(cap)} a day"
            top = min(tenant.actions.budget_step_pct, tenant.actions.max_raise_pct)
            if new > live_budget * (1 + top / 100):
                return f"a raise from {_rs(live_budget)} to {_rs(new)} is over the {top}% raise limit"
            try:
                guardrail({"entity": names[key], "field": "daily budget", "proposed": int(a["daily_budget"]) / 100},
                          live, {}, bot["brand_id"], key=key)
            except ProposalError as exc:
                return str(exc)
    return None


async def maybe_auto_apply(client: Any, bot: dict[str, Any], run_id: str | None, filed: dict[str, Any],
                           account_id: str = "", calls: list[dict[str, Any]] | None = None,
                           fresh: bool = True) -> dict[str, Any]:
    """When auto_apply is on and actions are enabled, approve a just-filed proposal without a person — unless
    auto_hold finds a reason it must wait; then it stays awaiting approval with that reason recorded."""
    from seleric_swarm.services.live_monitor import actions

    if filed.get("status") != "awaiting_approval" or not auto_apply_on(bot) or not actions.actions_enabled():
        return filed
    request_id = filed.get("request_id")
    if not request_id:
        return filed
    try:
        hold = await auto_hold(client, bot, account_id, calls or [], fresh)
    except Exception as exc:  # a failed freshness or live read never auto-applies
        hold = f"could not check data freshness or live state ({type(exc).__name__}: {exc})"[:300]
    if hold:
        if run_id:
            with store.engine().begin() as conn:
                store.add_activity(conn, run_id, bot["bot_id"], kind="note", tool="approve_ad_change", target=request_id,
                                   outcome="completed", scope="meta_ads:write", decision="auto-apply held for a person",
                                   summary=hold, detail={"held": hold})
        return {**filed, "auto_apply": {"status": "held", "reason": hold}}
    who = f"bot:{bot['bot_id']}:auto"
    try:
        out = await actions.approve(client, request_id, who, bot_id=bot["bot_id"])
    except actions.ActionError as exc:
        filed = {**filed, "auto_apply": {"status": "failed", "error": exc.message}}
        if run_id:
            with store.engine().begin() as conn:
                store.add_activity(conn, run_id, bot["bot_id"], kind="note", tool="approve_ad_change", target=request_id,
                                   outcome="failed", scope="meta_ads:write", decision=f"auto-apply failed",
                                   summary=exc.message, detail={"error": exc.message})
        return filed
    filed = {**filed, "status": out.get("status") or "executed", "auto_apply": out,
             "message": f"Auto-applied on Meta ({out.get('status')})."}
    if run_id:
        with store.engine().begin() as conn:
            store.add_activity(conn, run_id, bot["bot_id"], kind="note", tool="approve_ad_change", target=request_id,
                               outcome="completed" if out.get("status") == "executed" else "failed",
                               scope="meta_ads:write", decision=f"auto-approved by {who}",
                               summary=f"{out.get('summary')}: {out.get('status')}"
                                       + (f" ({out['error']})" if out.get("error") else ""),
                               detail=out)
    return filed


async def auto_execute(bot: dict[str, Any], run: dict[str, Any], account_id: str, client: Any = None) -> list[dict[str, Any]]:
    """A finished run's cuts and pauses (report.proposals), applied without a person when the bot's auto_apply is on.
    Each goes through approve_report_proposal(auto=True); one the gate holds keeps its Approve card, and the reason
    is on the run's timeline. Raises, resumes and account calls are never touched here."""
    from seleric_swarm.services.bots import decisions
    from seleric_swarm.services.live_monitor import actions

    mine = drop_owned(bot, list((run.get("report") or {}).get("proposals") or []))
    todo = [(i, p) for i, p in enumerate((run.get("report") or {}).get("proposals") or [])
            if decisions.kind_of(p) in ("cut", "pause") and p in mine]
    if not todo or not auto_apply_on(bot) or not actions.actions_enabled() or not account_id:
        return []
    if client is None:
        from seleric_swarm.services.live_monitor.mcp import McpClient
        client, own = McpClient(), True
    else:
        own = False
    out = []
    try:
        for i, p in todo:
            entity = str(p.get("entity") or "")
            try:
                res = await approve_report_proposal(client, bot, run, i, "", account_id, auto=True)
            except Exception as exc:  # one held or failed decision never stops the rest
                res = {"status": "held", "error": (getattr(exc, "message", None) or str(exc))[:500]}
                with store.engine().begin() as conn:
                    store.add_activity(conn, run["run_id"], bot["bot_id"], kind="note", tool="approve_ad_change",
                                       target=entity[:200], outcome="completed", scope="meta_ads:write",
                                       decision="auto-apply held for a person", summary=f"{entity}: {res['error']}",
                                       detail=res)
            out.append({"entity": entity, **res})
    finally:
        if own:
            await client.aclose()
    return out


async def stop_campaign(bot: dict[str, Any], run_id: str, account_id: str, campaign_id: str, why: str,
                        client: Any = None) -> dict[str, Any]:
    """A stop rule fired (signal trigger with pause_on_hit): file the campaign pause in code, and with auto_apply on
    run it now through auto_hold. The model never decides whether a stop rule applies."""
    calls = [{"tool": "meta_campaigns_set_status", "arguments": {"campaign_id": str(campaign_id), "status": "PAUSED"}}]
    own = client is None
    if own:
        from seleric_swarm.services.live_monitor.mcp import McpClient
        client = McpClient()
    try:
        filed = await propose(client, bot, run_id, account_id, calls, f"Pause {pilot(bot).get('campaigns', {}).get(str(campaign_id), campaign_id)} (stop rule)"[:300],
                              why[:1000], requested_by=f"bot:{bot['bot_id']}:stop-rule")
        return await maybe_auto_apply(client, bot, run_id, filed, account_id, calls, fresh=False)
    finally:
        if own:
            await client.aclose()


def build(bot: dict[str, Any], run_id: str | None, account_id: str, client_factory: Callable[[], Any] | None = None,
          thread_id: str | None = None, requested_by: str | None = None) -> list[Any]:
    """The run's proposal tool, bound to this bot, run and account. A main-chat run (D-267) binds the Marketing bot,
    no run, and its own thread (so it may use that thread's uploads)."""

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
        _create, meta_creatives_create_image / _create_video, meta_assets_upload_image / _upload_video.
        Budgets are MINOR units (paise): ₹1,500 = 150000. Creates are always made PAUSED.
        Do not pass brand_id, account_id, page_id or file_url: the runtime sets the account and the brand's page,
        and fills the purchase pixel for an ad set that optimises for conversions or value.
        Before planning a launch or a settings change, call ad_change_settings for the tools you will use, and read the team's guides for it with search_brand_documents (one
        search per topic: campaign settings, ad set structure, audience, placements, creative, pre-publish checks) and
        build the plan from what they say and what the person asked; names, objective, audience, number of ad sets and
        copy rules come from there, never from this description. Look up ids: cities and interests with
        meta_targeting_search, the Instagram account with meta_identities_list; never guess one. In ``reason`` name the guide sections you followed
        and every point you could not meet. Ask the person for what is missing (product, landing link, budget, text).
        The shape of a launch, values in <> are yours to fill: [
         {"tool": "meta_assets_upload_image", "arguments": {"creative": "<uploaded file id>"}},
         {"tool": "meta_campaigns_create", "arguments": {"name": "<name>", "objective": "<objective>", "daily_budget": <paise>}},
         {"tool": "meta_adsets_create", "arguments": {"name": "<name>", "optimization_goal": "<goal>",
          "billing_event": "IMPRESSIONS", "targeting": {<Meta targeting spec>}}, "from_steps": {"campaign_id": [1, "entity.id"]}},
         {"tool": "meta_creatives_create_image", "arguments": {"name": "<name>", "message": "<primary text>", "link": "<url>",
          "call_to_action": {"type": "<type>", "value": {"link": "<url>"}}}, "from_steps": {"image_hash": [0, "entity.id"]}},
         {"tool": "meta_ads_create", "arguments": {"name": "<name>"}, "from_steps": {"adset_id": [2, "entity.id"], "creative_id": [3, "entity.id"]}},
         {"tool": "meta_campaigns_set_status", "arguments": {"status": "ACTIVE"}, "from_steps": {"campaign_id": [1, "entity.id"]}}]
        More ad sets or ads: more steps. To publish on approval, set the campaign, every ad set and every ad ACTIVE at the
        end. A budget goes on the campaign or on its ad sets, not both. Arguments are the tools' own flat fields, not
        Meta's raw object_story_spec. Video: meta_assets_upload_video plus a cover via meta_assets_upload_image, then
        meta_creatives_create_video with from_steps video_id = [video step, "entity.id"] and image_url = [cover step,
        "entity.url"]; no cover: ask for one.
        ``summary``: one line a person reads ("Cut <campaign name> daily budget ₹20,000 → ₹15,000").
        ``reason``: the evidence (figures, normal range) behind the change.
        Returns awaiting_approval with the rupee change, already_pending, or why the MCP would refuse it.
        """
        client = _client()
        try:
            out = await propose(client, bot, run_id, account_id, calls, summary, reason,
                                thread_id=thread_id, requested_by=requested_by)
            if not str(requested_by or "").startswith("chat:"):  # a person asked in chat: a person approves it
                out = await maybe_auto_apply(client, bot, run_id, out, account_id, calls)
        except ProposalError as exc:
            return json.dumps({"status": "refused", "message": str(exc)})
        finally:
            if client is not None:
                await client.aclose()
        return json.dumps(out, default=str)

    async def ad_change_settings(ctx: RunContext[SelericDeps], tools: list[str]) -> str:
        """What the Meta write tools named in ``tools`` accept right now: every setting you can use in propose_ad_change.
        Read it before planning a create or a settings change, so each thing the guide asks for is set where a tool can."""
        client = _client()
        if client is None:
            return json.dumps({"available": False, "reason": "Seleric MCP is not configured"})
        try:
            schemas = await client.schemas()
        except Exception as exc:
            return json.dumps({"available": False, "reason": type(exc).__name__})
        finally:
            await client.aclose()
        return json.dumps({t: {"about": schemas[t]["description"], "required": schemas[t].get("required") or [],
                               "settings": {k: v for k, v in (schemas[t].get("properties") or {}).items() if k not in RUNTIME_ARGS}}
                           for t in tools if t in META_WRITE_TOOLS and t in schemas})

    return [propose_ad_change, ad_change_settings]


def chat_lookups() -> tuple[str, ...]:
    """The read tools the approval skill needs to find ids; the main chat gets them with propose_ad_change."""
    return tuple(t for t in store.skill_library()["meta_ads_actions"]["tools"] if t != TOOL)


def for_chat(thread_id: str | None, owner_user_id: str | None, brand_id: str | None) -> list[Any]:
    """D-267: the main chat files ad changes under the brand's bot that has the approval skill, so they land in the
    same "Waiting for approval" panel. Nothing when actions are off or no bot has the skill."""
    from seleric_swarm.exploration.space import default_meta_account_id
    from seleric_swarm.services.live_monitor.actions import actions_enabled

    if not actions_enabled() or not thread_id or not brand_id:
        return []
    with store.engine().begin() as conn:
        bots = [store.get_bot(conn, b["bot_id"]) for b in store.list_bots(conn) if str(b.get("brand_id")) == str(brand_id)]
    bot = next((b for b in bots if TOOL in b["run_tools"]), None)
    account = default_meta_account_id(str(brand_id))
    if bot is None or not account:
        return []
    return build(bot, None, account, thread_id=thread_id, requested_by=f"chat:{owner_user_id or 'unknown'}")
