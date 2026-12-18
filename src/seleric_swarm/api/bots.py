"""Bots API (D-244 Phase 1, read-only bots).

``GET    /v1/bots``                               bots with last run and next scheduled run
``GET    /v1/bots/templates``                     starting templates (config/bots/*.yaml) + the tools a bot may add
``POST   /v1/bots``                               create from a template
``GET    /v1/bots/{id}``                          one bot with its triggers
``PATCH  /v1/bots/{id}``                          name / role / enabled / instructions / tools / limits (needs expected_version)
``DELETE /v1/bots/{id}``                          the bot with its triggers, runs, activity and skills (refused mid-run)
``POST   /v1/bots/{id}/triggers``                 add a cron / signal / watch / webhook trigger (a webhook's secret is in this reply only)
``PATCH  /v1/bots/{id}/triggers/{tid}``           enable / disable, and/or new settings (D-257: schedules are editable)
``DELETE /v1/bots/{id}/triggers/{tid}``
``POST   /v1/bots/{id}/triggers/{tid}/run``       run this schedule now (its task, layout, recipients; not limited)
``POST   /v1/bots/{id}/runs``                     run now (manual) or ask it something (chat)
``GET    /v1/bots/{id}/runs``                     recent runs (``?kind=chat`` for the conversation)
``GET    /v1/bots/inbox?days=1``                  every bot's non-chat runs since local midnight (D-253 inbox)
``POST   /v1/bots/decisions/{id}/reject``         ``{"approver": ...}`` drops an open recommendation for the rest of the day
``GET    /v1/bots/decisions?days=3``              the decision ledger: open recommendations (with the run that can approve them),
                                                 taken and dropped changes with their follow-ups, and live campaign budgets
``GET    /v1/bots/meter?level=campaign|ad``   D-281: Bad / Average / Good by profit per rupee against every Meta campaign (ad)
``GET|PUT /v1/bots/meter/settings``           its window, cut points and minimum spend (``expected_version``; 409 on conflict)
``GET|PUT /v1/bots/today/settings``           Today pace: daily net-sales goal and average window (``expected_version``; 409 on conflict)
``GET    /v1/bots/forecast``                      shared day forecast (forecast_metrics P50 + order-date returns); refresh-on-read 1h TTL
``GET    /v1/bots/hot``                           Today hot path from per-brand SQLite (live attribution + Meta); no MCP on read
``GET    /v1/bots/hot/debug``                     realtime streams + Meta×Shopify×attribution reconcile
``POST   /hooks/hot/shopify``                     Shopify order webhook → SQLite (``X-Hot-Secret`` / HOT_SHOPIFY_WEBHOOK_SECRET)
``POST   /v1/bots/runs/{run_id}/dismiss``         a person dismisses a run from "Needs you" (``{"undo": true}`` brings it back)
``GET    /v1/bots/{id}/activity``                 the right-sidebar timeline
``GET    /v1/bots/{id}/proposals``                the bot's proposed ad changes (D-262) + who may approve
``POST   /v1/bots/{id}/proposals/{rid}/approve``  ``{"approver": ...}`` runs the change on Meta (ADS_ACTIONS_ENABLED)
``POST   /v1/bots/{id}/proposals/{rid}/reject``   ``{"approver": ...}``
``POST   /v1/bots/{id}/runs/{run_id}/proposals/{index}/approve``  file-from-report if needed, then run on Meta
``PUT    /v1/bots/{id}/skills``                   create (no skill_id) or replace a skill; ``DELETE .../skills/{sid}``
``GET    /v1/bots/{id}/memory?bank=bot|shared``  what Hindsight holds (``q``, ``offset``); ``POST`` adds a note
``DELETE /v1/bots/{id}/memory/{document_id}``    forget a run's learning or a note, with every fact taken from it
``GET    /v1/bots/skills/library``               skills a bot can turn on (config/bots/skills/*.yaml)
``POST   /v1/bots/{id}/skills/library/{key}``    turn a library skill on for this bot (follows the library until edited)
``POST   /v1/bots/{id}/skills/{sid}/library``    drop this bot's edits: the skill follows the library again (D-260)
``POST   /v1/bots/{id}/knowledge?name=&shared=`` upload one document (raw body) to Hindsight for this bot or the brand
``GET    /v1/bots/{id}/knowledge``               uploaded documents of the bot's and the brand's bank, with status
``DELETE /v1/bots/{id}/knowledge/{document_id}?shared=``  remove one from Hindsight
``POST   /hooks/bots/{trigger_id}``               webhook trigger: ``X-Bot-Secret`` header, body = data for the run (64 KB max)

Under ``/v1`` so the API-key middleware applies; every route needs an authenticated principal (as Monitoring).
The webhook route is outside ``/v1`` (callers have no API key): its per-trigger secret is the only credential.
Runs execute in the ``bots-cron`` worker, not in this process.
"""

from __future__ import annotations

import asyncio
import hashlib
import mimetypes
import tempfile
from hmac import compare_digest
from pathlib import Path, PurePath
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from seleric_swarm.api.ad_actions import with_mcp_client
from seleric_swarm.api.mission_access import request_principal
from seleric_swarm.config.settings import get_settings
from seleric_swarm.conversations.blobs import (
    BlobValidationError,
    ClamAVMalwareScanner,
    MalwareScanStatus,
    normalize_content_type,
)
from seleric_swarm.conversations.contracts import Principal
from seleric_swarm.services import creatives
from seleric_swarm.services.bots import decisions, hindsight, live_state, schedule, store

router = APIRouter(prefix="/v1/bots")
hooks_router = APIRouter(prefix="/hooks/bots")
hot_hooks_router = APIRouter(prefix="/hooks/hot")
creatives_router = APIRouter(prefix="/public/creatives")  # D-267: no API key; the signed link is the key
WEBHOOK_MAX_BYTES = 64 * 1024
DOC_MAX_BYTES = 20 * 1024 * 1024
# What Hindsight can read (its file converters, OCR for images). Checked by extension; ClamAV scans the bytes.
DOC_TYPES = frozenset({".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx", ".csv", ".txt", ".md", ".json",
                       ".yaml", ".yml", ".html", ".htm", ".png", ".jpg", ".jpeg"})


def _bad(exc: Exception) -> HTTPException:
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail="bot not found")
    return HTTPException(status_code=409 if isinstance(exc, store.VersionConflict) else 400, detail=str(exc))


class CreateBot(BaseModel):
    template: str
    name: str | None = Field(default=None, max_length=80)
    role: str | None = Field(default=None, max_length=120)
    instructions: str | None = Field(default=None, max_length=20000)
    scope: dict[str, Any] | None = None  # Campaign Pilot: {campaigns: {id: name}, max_daily_budget}; store validates


class UpdateBot(BaseModel):
    expected_version: int
    name: str | None = Field(default=None, min_length=1, max_length=80)
    role: str | None = Field(default=None, max_length=120)
    enabled: bool | None = None
    instructions: str | None = Field(default=None, max_length=20000)
    tools: list[str] | None = None
    limits: dict[str, int] | None = None
    notify: dict[str, list[str]] | None = None
    scope: dict[str, Any] | None = None  # Campaign Pilot: {campaigns: {id: name}, max_daily_budget}; {} clears it


class NewTrigger(BaseModel):
    kind: Literal["cron", "signal", "watch", "webhook"]
    config: dict[str, Any]
    enabled: bool = True


class TriggerState(BaseModel):
    enabled: bool | None = None
    config: dict[str, Any] | None = None


class SkillBody(BaseModel):
    skill_id: str | None = None
    name: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=1, max_length=8000)
    enabled: bool = True


class NewNote(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    bank: Literal["bot", "shared"] = "bot"


class Decision(BaseModel):
    approver: str = Field(min_length=3, max_length=120)


def _acting_approver(request: Request, claimed: str) -> str:
    """The signed-in person when their role can change ads, or a name from ADS_APPROVERS when Dashboard login is off."""
    from seleric_swarm.api.access_scope import ADS_MODULES
    from seleric_swarm.conversations.contracts import PrincipalAuthMethod
    from seleric_swarm.services.bots import proposals

    principal = getattr(request.state, "principal", None)
    if principal is not None and principal.auth_method is PrincipalAuthMethod.DASHBOARD:
        scopes = {scope.lower() for scope in principal.scopes}
        if not principal.is_admin and not scopes & ADS_MODULES:
            raise proposals.ProposalError("You don't have permission to approve")
        profile = getattr(request.state, "dashboard_profile", None)
        email = ""
        if isinstance(profile, dict):
            email = str(profile.get("email") or "").strip().lower()
        who = email or str(principal.user_id).strip().lower()
        if len(who) < 3:
            raise proposals.ProposalError("signed-in account has no name")
        return who
    return proposals.check_approver(claimed)


class NewRun(BaseModel):
    kind: Literal["manual", "chat"] = "manual"
    message: str = Field(default="", max_length=4000)


@router.get("/templates")
def get_templates(_: Principal = Depends(request_principal)) -> dict[str, Any]:
    """Starting templates. ``goal`` is the short New-bot dialog text; ``instructions`` is what create installs
    (a playbook may be long — the UI must not dump it into the Goal field)."""
    templates = []
    for doc in store.templates().values():
        ins = str(doc.get("instructions") or "").strip()
        goal = str(doc.get("goal") or "").strip() or (ins if len(ins) <= 280 else str(doc.get("role") or doc.get("name") or "").strip())
        templates.append({**doc, "goal": goal, "instructions": ins})
    return {"templates": templates, "read_tools": sorted(store.READ_TOOLS)}


@router.get("")
def list_bots(_: Principal = Depends(request_principal)) -> dict[str, Any]:
    with store.engine().begin() as conn:
        return {"bots": store.list_bots(conn)}


def _judged(conn: Any, runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """D-274: each recommendation with where it stands on Meta now, and the thread that follows its decision."""
    threads = decisions.for_runs(conn, runs)
    for run in live_state.check_runs(conn, runs):
        for p in (run.get("report") or {}).get("proposals") or []:
            key = ((p.get("live") or {}).get("key"), decisions.kind_of(p))
            if all(key) and (tid := threads.get(f"{run['run_id']}:{key[0]}:{key[1]}")):
                p["thread_id"] = tid
    return runs


@router.get("/inbox")
def get_inbox(days: int = 1, _: Principal = Depends(request_principal)) -> dict[str, Any]:
    with store.engine().begin() as conn:
        return {"runs": _judged(conn, store.inbox(conn, days=min(max(days, 1), 14)))}


@router.get("/decisions")
def get_decisions(days: int = 3, _: Principal = Depends(request_principal)) -> dict[str, Any]:
    """D-278 Marketing pages: Decide, Did it work and each campaign's history read one record per change."""
    with store.engine().begin() as conn:
        return decisions.ledger(conn, days=min(max(days, 1), 14))


class MeterSettings(BaseModel):
    expected_version: int
    value: dict[str, Any]


@router.get("/meter/settings")
def get_meter_settings(_: Principal = Depends(request_principal)) -> dict[str, Any]:
    from seleric_swarm.services.bots import peer_meter

    with store.engine().begin() as conn:
        value, version = peer_meter.settings(conn)
    return {"value": value, "version": version, "defaults": peer_meter.load_defaults()}


@router.put("/meter/settings")
def put_meter_settings(body: MeterSettings, who: Principal = Depends(request_principal)) -> dict[str, Any]:
    from seleric_swarm.services.bots import peer_meter

    try:
        with store.engine().begin() as conn:
            value, version = peer_meter.save(conn, body.value, body.expected_version, str(getattr(who, "user_id", "") or ""))
    except peer_meter.SettingsError as exc:
        raise HTTPException(status_code=409 if isinstance(exc, peer_meter.Conflict) else 400, detail=str(exc)) from exc
    return {"value": value, "version": version, "defaults": peer_meter.load_defaults()}


class TodaySettings(BaseModel):
    expected_version: int
    value: dict[str, Any]


@router.get("/today/settings")
def get_today_settings(_: Principal = Depends(request_principal)) -> dict[str, Any]:
    from seleric_swarm.services.bots import today_settings

    with store.engine().begin() as conn:
        value, version = today_settings.settings(conn)
    return {"value": value, "version": version, "defaults": today_settings.load_defaults()}


@router.put("/today/settings")
def put_today_settings(body: TodaySettings, who: Principal = Depends(request_principal)) -> dict[str, Any]:
    from seleric_swarm.services.bots import today_settings

    try:
        with store.engine().begin() as conn:
            value, version = today_settings.save(conn, body.value, body.expected_version, str(getattr(who, "user_id", "") or ""))
    except today_settings.SettingsError as exc:
        raise HTTPException(status_code=409 if isinstance(exc, today_settings.Conflict) else 400, detail=str(exc)) from exc
    return {"value": value, "version": version, "defaults": today_settings.load_defaults()}


@router.get("/forecast")
async def get_forecast(
    brand_id: str = "20",
    force: bool = False,
    _: Principal = Depends(request_principal),
) -> dict[str, Any]:
    """Shared day forecast: Chronos P50 (+ P10/P90) and order-date estimated returns. Refresh-on-read, 1h TTL."""
    from seleric_swarm.main import get_runtime
    from seleric_swarm.services.bots import day_forecast

    try:
        return await day_forecast.get_or_refresh(get_runtime(), brand_id=brand_id, force=force)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"forecast not available: {type(exc).__name__}: {str(exc)[:200]}",
        ) from exc


@router.get("/hot")
def get_hot(brand_id: str = "20", _: Principal = Depends(request_principal)) -> dict[str, Any]:
    """Today hot path: read-only from this brand's SQLite (filled by hot_refresher)."""
    from seleric_swarm.services.bots import hot_store

    brand = str(brand_id or "20")
    try:
        return hot_store.read_hot(brand)
    except FileNotFoundError:
        raise HTTPException(
            status_code=503,
            detail=f"hot store not ready for brand {brand}; wait for hot_refresher",
        ) from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"hot path not available: {type(exc).__name__}: {str(exc)[:200]}",
        ) from exc


@router.get("/hot/debug")
def get_hot_debug(
    brand_id: str = "20",
    window: str | None = None,
    since: str | None = None,
    until: str | None = None,
    _: Principal = Depends(request_principal),
) -> dict[str, Any]:
    """Realtime streams + campaign reconcile (Meta spend × Shopify orders × attribution).

    Optional ``window`` (5m/30m/1h/3h/6h/12h/today) or ``since``+``until`` (ISO) for a range.
    """
    from seleric_swarm.services.bots import hot_debug

    brand = str(brand_id or "20")
    try:
        return hot_debug.reconcile(brand, window=window, since=since, until=until)
    except FileNotFoundError:
        raise HTTPException(
            status_code=503,
            detail=f"hot store not ready for brand {brand}; wait for hot_refresher",
        ) from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"hot debug not available: {type(exc).__name__}: {str(exc)[:200]}",
        ) from exc


@router.get("/meter")
async def get_meter(level: Literal["campaign", "ad"] = "campaign", brand_id: str = "20",
                    _: Principal = Depends(request_principal)) -> dict[str, Any]:
    """D-281: every Meta campaign (or ad) graded against all of them over the last N complete days.

    Basis (margin, return rate) comes from the shared day forecast store — refreshed on read with a 1h TTL.
    """
    from seleric_swarm.main import get_runtime
    from seleric_swarm.services.bots import day_forecast, peer_meter

    brand = str(brand_id or day_forecast.DEFAULT_BRAND)
    try:
        await day_forecast.get_or_refresh(get_runtime(), brand_id=brand)
    except Exception as exc:
        # Prefer a fresh basis; if refresh fails, only serve a still-fresh stored row (never silent stale economics).
        with store.engine().begin() as conn:
            row = day_forecast.load(conn, brand, day_forecast.today_ist())
        if not day_forecast.is_fresh(row):
            raise HTTPException(
                status_code=502,
                detail=f"meter basis not available: {type(exc).__name__}: {str(exc)[:200]}",
            ) from exc
    with store.engine().begin() as conn:
        cfg, version = peer_meter.settings(conn)
        plan = peer_meter.latest_plan(conn, brand)
    if not plan or plan.get("margin") is None or plan.get("return_rate") is None:
        return {"level": level, "status": "no_plan", "settings": cfg, "version": version, "brand_id": brand}
    try:
        out = await peer_meter.read(level, cfg, version, plan)
        out["brand_id"] = brand
        return out
    except Exception as exc:  # the data layer is down or refused: say so, never a made-up grade
        raise HTTPException(status_code=502, detail=f"meter not available: {type(exc).__name__}: {str(exc)[:200]}") from exc


@router.post("/decisions/{decision_id}/reject")
def reject_decision(decision_id: str, body: Decision, request: Request, _: Principal = Depends(request_principal)) -> dict[str, Any]:
    """Turn an open recommendation down. The signed-in owner is the approver."""
    from seleric_swarm.services.bots import proposals

    try:
        who = _acting_approver(request, body.approver)
    except proposals.ProposalError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    try:
        with store.engine().begin() as conn:
            return decisions.reject(conn, decision_id, who)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="no such decision") from exc


class Dismiss(BaseModel):
    undo: bool = False


@router.post("/runs/{run_id}/dismiss")
def dismiss_run(run_id: str, body: Dismiss, who: Principal = Depends(request_principal)) -> dict[str, Any]:
    try:
        with store.engine().begin() as conn:
            return store.dismiss_run(conn, run_id, actor=who.user_id, undo=body.undo)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="run not found") from exc


@router.post("", status_code=201)
def create_bot(body: CreateBot, who: Principal = Depends(request_principal)) -> dict[str, Any]:
    try:
        with store.engine().begin() as conn:
            return store.create_bot(conn, template=body.template, name=body.name, role=body.role,
                                    instructions=body.instructions, scope=body.scope, actor=who.user_id)
    except (store.BotError, KeyError) as exc:
        raise _bad(exc) from exc


@router.get("/{bot_id}")
def get_bot(bot_id: str, _: Principal = Depends(request_principal)) -> dict[str, Any]:
    try:
        with store.engine().begin() as conn:
            return store.get_bot(conn, bot_id)
    except KeyError as exc:
        raise _bad(exc) from exc


@router.patch("/{bot_id}")
def update_bot(bot_id: str, body: UpdateBot, who: Principal = Depends(request_principal)) -> dict[str, Any]:
    changes = body.model_dump(exclude_none=True, exclude={"expected_version"})
    try:
        with store.engine().begin() as conn:
            return store.update_bot(conn, bot_id, expected_version=body.expected_version, actor=who.user_id, changes=changes)
    except (store.BotError, KeyError) as exc:
        raise _bad(exc) from exc


@router.delete("/{bot_id}", status_code=204)
def delete_bot(bot_id: str, _: Principal = Depends(request_principal)) -> None:
    try:
        with store.engine().begin() as conn:
            store.delete_bot(conn, bot_id)
    except (store.BotError, KeyError) as exc:
        raise _bad(exc) from exc


@router.post("/{bot_id}/triggers", status_code=201)
def add_trigger(bot_id: str, body: NewTrigger, _: Principal = Depends(request_principal)) -> dict[str, Any]:
    try:
        with store.engine().begin() as conn:
            store.get_bot(conn, bot_id)
            return store.add_trigger(conn, bot_id, kind=body.kind, config=body.config, enabled=body.enabled)
    except (store.BotError, KeyError) as exc:
        raise _bad(exc) from exc


@router.patch("/{bot_id}/triggers/{trigger_id}")
def set_trigger(bot_id: str, trigger_id: str, body: TriggerState, _: Principal = Depends(request_principal)) -> dict[str, Any]:
    try:
        with store.engine().begin() as conn:
            if body.config is not None:
                store.update_trigger(conn, bot_id, trigger_id, body.config)
            if body.enabled is not None:
                store.set_trigger_enabled(conn, bot_id, trigger_id, body.enabled)
            return {"triggers": store.list_triggers(conn, bot_id)}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="trigger not found") from exc
    except store.BotError as exc:
        raise _bad(exc) from exc


@router.delete("/{bot_id}/triggers/{trigger_id}", status_code=204)
def delete_trigger(bot_id: str, trigger_id: str, _: Principal = Depends(request_principal)) -> None:
    with store.engine().begin() as conn:
        store.delete_trigger(conn, bot_id, trigger_id)


@router.post("/{bot_id}/triggers/{trigger_id}/run", status_code=202)
def run_trigger(bot_id: str, trigger_id: str, who: Principal = Depends(request_principal)) -> dict[str, Any]:
    try:
        with store.engine().begin() as conn:
            bot = store.get_bot(conn, bot_id)
            trig = store.get_trigger(conn, trigger_id)
            if not trig or trig["bot_id"] != bot_id:
                raise HTTPException(status_code=404, detail="trigger not found")
            return schedule.run_now(conn, bot, trig, who=who.user_id)
    except (store.BotError, KeyError) as exc:
        raise _bad(exc) from exc


@router.post("/{bot_id}/runs", status_code=202)
def start_run(bot_id: str, body: NewRun, who: Principal = Depends(request_principal)) -> dict[str, Any]:
    if body.kind == "chat" and not body.message.strip():
        raise HTTPException(status_code=400, detail="a chat message is required")
    try:
        with store.engine().begin() as conn:
            bot = store.get_bot(conn, bot_id)
            if not bot["enabled"]:
                raise store.BotError("this bot is paused; turn it on first")
            # A bare Run now repeats the latest schedule (its plan figures, tracking, format and email); without the
            # schedule the brief has nothing to verify against.
            if body.kind == "manual" and not body.message.strip() and (trig_id := store.latest_schedule(conn, bot_id)):
                return schedule.run_now(conn, bot, store.get_trigger(conn, trig_id), who=who.user_id)
            reason = (f"asked by {who.user_id}" if body.kind == "chat"
                      else f"run now by {who.user_id}" + (f": {body.message.strip()}" if body.message.strip() else ""))
            return store.enqueue_run(conn, bot_id, kind=body.kind, reason=reason, query=body.message.strip(),
                                     requested_by=who.user_id)
    except (store.BotError, KeyError) as exc:
        raise _bad(exc) from exc


@router.get("/{bot_id}/runs")
def get_runs(bot_id: str, kind: str | None = None, limit: int = 30, _: Principal = Depends(request_principal)) -> dict[str, Any]:
    with store.engine().begin() as conn:
        try:
            brand = store.get_bot(conn, bot_id)["brand_id"]
        except KeyError as exc:
            raise _bad(exc) from exc
        runs = [{**r, "brand_id": brand} for r in store.list_runs(conn, bot_id, kind=kind, limit=min(max(limit, 1), 100))]
        return {"runs": _judged(conn, runs)}


@router.get("/{bot_id}/activity")
def get_activity(bot_id: str, limit: int = 200, _: Principal = Depends(request_principal)) -> dict[str, Any]:
    with store.engine().begin() as conn:
        return {"activity": store.list_activity(conn, bot_id, limit=min(max(limit, 1), 500))}


@router.put("/{bot_id}/skills")
def put_skill(bot_id: str, body: SkillBody, who: Principal = Depends(request_principal)) -> dict[str, Any]:
    try:
        with store.engine().begin() as conn:
            store.get_bot(conn, bot_id)
            store.save_skill(conn, bot_id, name=body.name, body=body.body, enabled=body.enabled, author=who.user_id,
                             skill_id=body.skill_id)
            return {"skills": store.list_skills(conn, bot_id)}
    except (store.BotError, KeyError) as exc:
        raise _bad(exc) from exc


@router.get("/skills/library")
def skill_library(_: Principal = Depends(request_principal)) -> dict[str, Any]:
    return {"skills": [{k: v for k, v in s.items() if k in ("key", "name", "summary", "tools", "body")}
                       for s in store.skill_library().values()]}


@router.post("/{bot_id}/skills/library/{key}")
def add_library_skill(bot_id: str, key: str, who: Principal = Depends(request_principal)) -> dict[str, Any]:
    try:
        with store.engine().begin() as conn:
            store.get_bot(conn, bot_id)
            store.add_library_skill(conn, bot_id, key, author=who.user_id)
            return {"skills": store.list_skills(conn, bot_id)}
    except (store.BotError, KeyError) as exc:
        raise _bad(exc) from exc


@router.post("/{bot_id}/skills/{skill_id}/library")
def reset_skill(bot_id: str, skill_id: str, who: Principal = Depends(request_principal)) -> dict[str, Any]:
    try:
        with store.engine().begin() as conn:
            store.reset_skill_to_library(conn, bot_id, skill_id, author=who.user_id)
            return {"skills": store.list_skills(conn, bot_id)}
    except (store.BotError, KeyError) as exc:
        raise _bad(exc) from exc


@router.delete("/{bot_id}/skills/{skill_id}", status_code=204)
def delete_skill(bot_id: str, skill_id: str, _: Principal = Depends(request_principal)) -> None:
    with store.engine().begin() as conn:
        store.delete_skill(conn, bot_id, skill_id)


def _hook(trigger_id: str, secret: str, data: str, idempotency_key: str) -> dict[str, Any] | None:
    with store.engine().begin() as conn:
        trig = store.webhook_trigger(conn, trigger_id)
        if trig is None or not trig["secret_hash"] or not compare_digest(trig["secret_hash"], store.secret_hash(secret)):
            return None
        bot = store.get_bot(conn, trig["bot_id"])
        status = schedule.fire(conn, trig, bot, kind="webhook", reason=f"webhook {trigger_id} ({len(data)} characters)",
                               dedupe_key=f"webhook:{trigger_id}:{idempotency_key}" if idempotency_key else None,
                               detail={"data": data[:4000]}, query=data)
        if status != "duplicate":
            conn.execute(text("UPDATE bots.triggers SET last_fired_at = NOW() WHERE trigger_id = :t"), {"t": trigger_id})
        return {"status": status}


@hot_hooks_router.post("/shopify", status_code=202)
async def hot_shopify_webhook(request: Request) -> dict[str, Any]:
    """Ingest a Shopify order into the brand hot SQLite for realtime debug/reconcile.

    Auth: ``X-Hot-Secret`` must match ``HOT_SHOPIFY_WEBHOOK_SECRET``. Body is Shopify order JSON
    (or ``{brand_id, order}``). Without a configured secret the route answers 404.
    """
    import json
    import os
    from datetime import datetime
    from zoneinfo import ZoneInfo

    expected = (os.environ.get("HOT_SHOPIFY_WEBHOOK_SECRET") or "").strip()
    got = request.headers.get("x-hot-secret", "")
    if not expected or not compare_digest(expected, got):
        raise HTTPException(status_code=404, detail="not found")
    raw = await request.body()
    if len(raw) > WEBHOOK_MAX_BYTES:
        raise HTTPException(status_code=413, detail=f"body over {WEBHOOK_MAX_BYTES} bytes")
    try:
        payload = json.loads(raw.decode() or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="invalid json") from exc
    order = payload.get("order") if isinstance(payload.get("order"), dict) else payload
    brand = str(payload.get("brand_id") or order.get("brand_id") or "20")
    name = str(order.get("name") or order.get("order_name") or order.get("order_number") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="order name required")
    total = order.get("total_price") or order.get("total_sales") or order.get("current_total_price") or 0
    created = str(order.get("created_at") or "")[:10]
    day = created or datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
    from seleric_swarm.services.bots import hot_store

    with hot_store.open_brand(brand, write=True) as conn:
        hot_store.upsert_shopify_order(conn, {
            "day": day,
            "order_name": name,
            "total_sales": float(total or 0),
            "platform": order.get("platform") or "shopify",
            "channel": order.get("channel") or "shopify_webhook",
            "campaign_name": order.get("campaign_name"),
            "source": "shopify_webhook",
            "as_of": datetime.now(ZoneInfo("UTC")).isoformat().replace("+00:00", "Z"),
        })
    return {"status": "accepted", "brand_id": brand, "day": day, "order_name": name}


@hooks_router.post("/{trigger_id}", status_code=202)
async def webhook(trigger_id: str, request: Request) -> dict[str, Any]:
    """Unknown trigger, paused bot and wrong secret all answer 404, so the URL reveals nothing without the secret."""
    secret = request.headers.get("x-bot-secret", "")
    raw = await request.body()
    if len(raw) > WEBHOOK_MAX_BYTES:
        raise HTTPException(status_code=413, detail=f"body over {WEBHOOK_MAX_BYTES} bytes")
    if not secret:
        raise HTTPException(status_code=404, detail="not found")
    done = await asyncio.to_thread(_hook, trigger_id, secret, raw.decode("utf-8", "replace"),
                                   request.headers.get("idempotency-key", "")[:200])
    if done is None:
        raise HTTPException(status_code=404, detail="not found")
    return done


def _memory_bank(bot_id: str, bank: str) -> tuple[hindsight.Memory, str]:
    mem = hindsight.memory()
    if mem is None:
        raise HTTPException(status_code=503, detail="bot memory is not set up on this server (no Hindsight key)")
    try:
        with store.engine().begin() as conn:
            bot = store.get_bot(conn, bot_id)
    except KeyError as exc:
        raise _bad(exc) from exc
    if bank not in ("bot", "shared"):
        raise HTTPException(status_code=400, detail="bank must be bot or shared")
    return mem, mem.bot_bank(bot) if bank == "bot" else mem.shared_bank(bot)


async def _hindsight(call: Any) -> Any:
    try:
        return await call
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"memory service error: {type(exc).__name__}") from exc


@router.get("/{bot_id}/memory")
async def get_memory(bot_id: str, bank: str = "bot", q: str = "", offset: int = 0,
                     _: Principal = Depends(request_principal)) -> dict[str, Any]:
    mem, bank_id = await asyncio.to_thread(_memory_bank, bot_id, bank)
    found = await _hindsight(mem.list(bank_id, limit=50, offset=max(offset, 0), q=q.strip()[:200]))
    # D-257: facts read from uploaded documents are listed under Knowledge > Documents, not as things it learned.
    # shortcut: filtered after paging, so a page can hold fewer than 50; page by tag if Hindsight's list takes one.
    found["items"] = [i for i in found.get("items") or [] if hindsight.DOC_TAG not in (i.get("tags") or [])]
    return {"bank": bank_id, **found}


@router.post("/{bot_id}/memory", status_code=202)
async def add_note(bot_id: str, body: NewNote, who: Principal = Depends(request_principal)) -> dict[str, Any]:
    mem, bank_id = await asyncio.to_thread(_memory_bank, bot_id, body.bank)
    doc = hindsight.new_note_id()
    await _hindsight(mem.retain(bank_id, content=body.text.strip(), document_id=doc, kind="note",
                                context=f"Note from {who.user_id} for Seleric bots"))
    return {"bank": bank_id, "document_id": doc}  # facts appear once Hindsight has extracted them


@router.delete("/{bot_id}/memory/{document_id}", status_code=204)
async def forget(bot_id: str, document_id: str, bank: str = "bot", _: Principal = Depends(request_principal)) -> None:
    mem, bank_id = await asyncio.to_thread(_memory_bank, bot_id, bank)
    await _hindsight(mem.forget(bank_id, document_id))



# ---------------------------------------------------------------- knowledge (D-257)

def doc_id(name: str) -> str:
    """Same file name, same id: uploading it again replaces it in that bank."""
    return "doc_" + hashlib.sha256(name.encode()).hexdigest()[:16]


def check_document(name: str, size: int) -> str:
    """The file's content type, or HTTPException for a name, type or size we do not take."""
    name = PurePath(name.replace("\\", "/")).name.strip()
    ext = PurePath(name).suffix.lower()
    if not name or ext not in DOC_TYPES:
        raise HTTPException(status_code=415, detail=f"file type not supported: {ext or name or 'no name'}")
    if size == 0:
        raise HTTPException(status_code=400, detail="the file is empty")
    if size > DOC_MAX_BYTES:
        raise HTTPException(status_code=413, detail=f"file over {DOC_MAX_BYTES // (1024 * 1024)} MB")
    return mimetypes.guess_type(name)[0] or "application/octet-stream"


def scan(data: bytes) -> None:
    """ClamAV over the bytes (a temp file, removed right after). No scanner or not clean: refused (fail closed)."""
    s = get_settings()
    if s.malware_scanner_backend != "clamav" or not s.clamav_host.strip():
        raise HTTPException(status_code=503, detail="virus scanner is not set up on this server; uploads are off")
    with tempfile.NamedTemporaryFile() as tmp:
        tmp.write(data)
        tmp.flush()
        found = ClamAVMalwareScanner(s.clamav_host, s.clamav_port, max(s.clamav_timeout_s, 30.0)).scan(Path(tmp.name))
    if found.status is MalwareScanStatus.QUARANTINED:
        raise HTTPException(status_code=422, detail="the virus scanner flagged this file; it was not uploaded")
    if found.status is not MalwareScanStatus.CLEAN:
        raise HTTPException(status_code=503, detail=f"virus scan did not finish ({found.status.value}); try again")


async def _read_capped(request: Request) -> bytes:
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > DOC_MAX_BYTES:
            raise HTTPException(status_code=413, detail=f"file over {DOC_MAX_BYTES // (1024 * 1024)} MB")
    return bytes(data)


@router.post("/{bot_id}/knowledge", status_code=202)
async def upload_document(bot_id: str, request: Request, name: str, shared: bool = False,
                          who: Principal = Depends(request_principal)) -> dict[str, Any]:
    """One file per request, as the raw body (no multipart). Hindsight converts, chunks, embeds and indexes it."""
    mem, bank = await asyncio.to_thread(_memory_bank, bot_id, "shared" if shared else "bot")
    data = await _read_capped(request)
    name = PurePath(name.replace("\\", "/")).name.strip()[:200]
    content_type = check_document(name, len(data))
    await asyncio.to_thread(scan, data)
    document_id = doc_id(name)
    ops = await _hindsight(mem.retain_files(bank, [(name, data, content_type)], [{
        "document_id": document_id, "context": f"{name}, uploaded by {who.user_id} for Seleric bots",
        "tags": [hindsight.DOC_TAG, f"{hindsight.NAME_TAG}{name}"]}]))
    return {"bank": bank, "document_id": document_id, "name": name, "operation_id": ops[0] if ops else None,
            "status": "processing"}


def document_status(docs: list[dict[str, Any]], ops: list[dict[str, Any]], scope: str) -> list[dict[str, Any]]:
    """One row per document: ready once indexed; processing / failed from its latest operation (a file is converted,
    then retained: two operations with the same document id)."""
    latest: dict[str, dict[str, Any]] = {}
    for op in sorted(ops, key=lambda o: str(o.get("created_at") or "")):
        if op.get("document_id"):
            latest[op["document_id"]] = op
    rows = {}
    for d in docs:
        rows[d["id"]] = {"document_id": d["id"], "name": hindsight.document_name(d.get("tags") or [], d["id"]),
                         "scope": scope, "status": "ready", "updated_at": d.get("updated_at"), "error": None}
    for did, op in latest.items():
        status = str(op.get("status") or "")
        if status in ("pending", "processing"):
            state = "processing"
        elif status in ("failed", "cancelled"):
            state = "failed"
        else:
            continue  # completed: the document row says ready
        if did not in rows and not str(op.get("filename") or ""):
            continue  # a run learning or a note, not an upload
        rows[did] = {"document_id": did, "name": rows.get(did, {}).get("name") or op.get("filename") or did, "scope": scope,
                     "status": state, "updated_at": op.get("updated_at"), "error": op.get("error_message")}
    return sorted(rows.values(), key=lambda r: str(r["updated_at"] or ""), reverse=True)


@router.get("/{bot_id}/knowledge")
async def list_documents(bot_id: str, _: Principal = Depends(request_principal)) -> dict[str, Any]:
    out = []
    for scope in ("bot", "shared"):
        mem, bank = await asyncio.to_thread(_memory_bank, bot_id, scope)
        docs, ops = await asyncio.gather(_hindsight(mem.documents(bank)), _hindsight(mem.operations(bank)))
        out += [{**r, "bank": bank} for r in document_status(docs, ops, scope)]
    return {"documents": out, "storage": "Hindsight Cloud", "max_mb": DOC_MAX_BYTES // (1024 * 1024),
            "types": sorted(DOC_TYPES)}


@router.delete("/{bot_id}/knowledge/{document_id}", status_code=204)
async def delete_document(bot_id: str, document_id: str, shared: bool = False, _: Principal = Depends(request_principal)) -> None:
    mem, bank = await asyncio.to_thread(_memory_bank, bot_id, "shared" if shared else "bot")
    await _hindsight(mem.forget(bank, document_id))


@router.get("/{bot_id}/proposals")
def get_proposals(bot_id: str, _: Principal = Depends(request_principal)) -> dict[str, Any]:
    from seleric_swarm.services.bots import proposals
    from seleric_swarm.services.live_monitor.actions import actions_enabled

    with store.engine().begin() as conn:
        return {"proposals": proposals.list_requests(conn, bot_id), "approvers": proposals.approvers(),
                "enabled": actions_enabled()}


@router.post("/{bot_id}/proposals/{request_id}/approve")
async def approve_proposal(bot_id: str, request_id: str, body: Decision, request: Request,
                           _: Principal = Depends(request_principal)) -> dict[str, Any]:
    """The signed-in owner runs the change. Their email is what gets recorded."""
    from seleric_swarm.services.bots import proposals
    from seleric_swarm.services.live_monitor import actions

    try:
        who = _acting_approver(request, body.approver)
    except proposals.ProposalError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    out = await with_mcp_client(lambda c: actions.approve(c, request_id, who, bot_id=bot_id))
    with store.engine().begin() as conn:
        run_id = proposals.run_of(conn, bot_id, request_id)
        if run_id:  # a main-chat proposal (D-267) has no bot run to log against
            store.add_activity(conn, run_id, bot_id, kind="note", tool="approve_ad_change", target=request_id,
                               outcome="completed" if out["status"] == "executed" else "failed", scope="meta_ads:write",
                               decision=f"approved by {who}", summary=f"{out['summary']}: {out['status']}"
                               + (f" ({out['error']})" if out.get("error") else ""), detail=out)
    return out


@router.post("/{bot_id}/proposals/{request_id}/reject")
def reject_proposal(bot_id: str, request_id: str, body: Decision, request: Request,
                    _: Principal = Depends(request_principal)) -> dict[str, Any]:
    from seleric_swarm.services.bots import proposals

    try:
        who = _acting_approver(request, body.approver)
        with store.engine().begin() as conn:
            run_id = proposals.reject(conn, bot_id, request_id, who, trusted=True)
            if run_id:
                store.add_activity(conn, run_id, bot_id, kind="note", tool="approve_ad_change", target=request_id,
                                   outcome="completed", decision=f"rejected by {who}", summary="Rejected")
    except proposals.ProposalError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"request_id": request_id, "status": "rejected"}


@router.post("/{bot_id}/runs/{run_id}/proposals/{index}/approve")
async def approve_report_proposal(bot_id: str, run_id: str, index: int, body: Decision, request: Request,
                                  _: Principal = Depends(request_principal)) -> dict[str, Any]:
    """Needs-action card Approve: reuse a filed request, or resolve the report proposal → file → run on Meta."""
    from seleric_swarm.exploration.space import default_meta_account_id
    from seleric_swarm.services.bots import proposals

    try:
        who = _acting_approver(request, body.approver)
    except proposals.ProposalError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    try:
        with store.engine().begin() as conn:
            bot = store.get_bot(conn, bot_id)
            run = store.get_run(conn, bot_id, run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="bot or run not found") from exc
    account = default_meta_account_id(bot.get("brand_id"))
    if not account:
        raise HTTPException(status_code=400, detail="this brand has no Meta ad account configured")
    try:
        return await with_mcp_client(
            lambda c: proposals.approve_report_proposal(c, bot, run, index, who, account, trusted=True)
        )
    except proposals.ProposalError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# ---------------------------------------------------------------- creatives (D-267)

def _blob_store(request: Request) -> Any:
    provider = getattr(request.app.state, "runtime_provider", None)
    blob = getattr(provider(), "blob_store", None) if callable(provider) else None
    if blob is None:
        raise HTTPException(status_code=503, detail="file storage is not configured")
    return blob


def _stream(blob: Any, key: str, found: dict[str, Any], head: bool) -> StreamingResponse:
    headers = {"Content-Length": str(found["size_bytes"]), "Cache-Control": "private, max-age=300",
               "Content-Disposition": f'inline; filename="{PurePath(str(found["filename"])).name.replace(chr(34), "")}"'}
    body = iter(()) if head else blob.iter_bytes(key)
    return StreamingResponse(body, media_type=str(found["content_type"]), headers=headers)


@router.post("/{bot_id}/creatives", status_code=201)
async def upload_creative(bot_id: str, request: Request, name: str, who: Principal = Depends(request_principal)) -> dict[str, Any]:
    """An image or video for an ad, as the raw body with its Content-Type. Virus-scanned; kept for this bot's chat."""
    def _exists() -> None:
        with store.engine().begin() as conn:
            store.get_bot(conn, bot_id)

    try:
        await asyncio.to_thread(_exists)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="no such bot") from exc
    try:
        content_type = normalize_content_type(request.headers.get("content-type") or "")
    except BlobValidationError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    if not content_type.startswith(("image/", "video/")):
        raise HTTPException(status_code=415, detail="only images and videos can be ad creatives")
    name = PurePath(name.replace("\\", "/")).name.strip()[:200] or "creative"
    size = int(request.headers.get("content-length") or 0) or None
    blob, key = _blob_store(request), creatives.new_key()
    try:
        result = await blob.put(key, request.stream(), content_type=content_type, expected_size=size)
    except BlobValidationError as exc:
        raise HTTPException(status_code=413 if "size" in str(exc).lower() else 415, detail=str(exc)) from exc
    if result.scan.status is not MalwareScanStatus.CLEAN:
        await asyncio.to_thread(blob.delete, key)
        raise HTTPException(status_code=422 if result.scan.status is MalwareScanStatus.QUARANTINED else 503,
                            detail=f"virus scan: {result.scan.status.value.lower()}; the file was not kept")
    with store.engine().begin() as conn:
        creatives.remember(conn, key, bot_id, name, content_type, result.size_bytes, result.checksum_sha256, who.user_id)
    return {"key": key, "filename": name, "content_type": content_type, "size_bytes": result.size_bytes}


@router.api_route("/{bot_id}/creatives/{key}", methods=["GET", "HEAD"])
def get_creative(bot_id: str, key: str, request: Request, _: Principal = Depends(request_principal)) -> StreamingResponse:
    """The file behind a proposal's creative, for the approval card (bot or main-chat upload)."""
    with store.engine().begin() as conn:
        found = creatives.any_stored(conn, key) if creatives.KEY_RE.match(key) else None
    if found is None:
        raise HTTPException(status_code=404, detail="no such file")
    return _stream(_blob_store(request), key, found, request.method == "HEAD")


@creatives_router.api_route("/{exp}/{sig}/{key}", methods=["GET", "HEAD"])
def public_creative(exp: int, sig: str, key: str, request: Request) -> StreamingResponse:
    """What Meta and the Seleric MCP fetch after an approval. Same 404 for a bad, expired or unknown link."""
    if not creatives.verify(key, exp, sig):
        raise HTTPException(status_code=404, detail="not found")
    with store.engine().begin() as conn:
        found = creatives.any_stored(conn, key)
    if found is None:
        raise HTTPException(status_code=404, detail="not found")
    return _stream(_blob_store(request), key, found, request.method == "HEAD")
