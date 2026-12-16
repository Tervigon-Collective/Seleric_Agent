"""Postgres access for Bots (schema ``bots``, migrations 022-025): registry, triggers, runs, activity, skills."""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml
from sqlalchemy import Connection, Engine, create_engine, text

from seleric_swarm.config.settings import get_settings
from seleric_swarm.protocols.mcp.servers.seleric_remote import ADS_READ_TOOLS
from seleric_swarm.services import eda
from seleric_swarm.services.bots.cron import next_cron  # also validates the expression and timezone

TEMPLATES_DIR = Path("config/bots")  # relative to the working dir, like config/live_monitor.yaml (/app in the image)
SKILLS_DIR = TEMPLATES_DIR / "skills"  # D-257 skill library: what a skill knows how to do + the read tools it needs

# A bot may add these to the agent's base (catalogue/metrics) set. No write tool is ever on this list: D-262 bots get
# propose_ad_change, which only files a change for a named person to approve (services/bots/proposals.py).
PROPOSE_TOOL = "propose_ad_change"
READ_TOOLS: frozenset[str] = frozenset({*ADS_READ_TOOLS, eda.TOOL, PROPOSE_TOOL})
TRIGGER_KINDS = ("cron", "signal", "watch", "webhook")
# Triggers with no person waiting: they merge into a queued run and count toward max_scheduled_runs_per_day.
AUTO_KINDS = ("cron", "signal", "watch", "webhook")
WATCH_MIN_INTERVAL = 5  # minutes; live-monitor-cron already reads the same account every 5
MAX_NOTIFY = 20
MAX_TASK_CHARS = 2000  # a schedule's "what to do", in plain words
# auto_apply: 0/1 — when 1, a successful propose_ad_change is approved in the same turn (ADS_ACTIONS_ENABLED still gates Meta).
DEFAULT_LIMITS: dict[str, int] = {"max_scheduled_runs_per_day": 24, "max_tool_calls": 40, "max_pending_proposals": 5, "auto_apply": 0}


class BotError(ValueError):
    pass


class VersionConflict(BotError):
    pass


@lru_cache(maxsize=1)
def engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=3, max_overflow=2)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


def _j(value: Any) -> str:
    return json.dumps(value, default=str)


# ---------------------------------------------------------------- templates

def templates() -> dict[str, dict[str, Any]]:
    out = {}
    for path in sorted(TEMPLATES_DIR.glob("*.yaml")):
        doc = yaml.safe_load(path.read_text()) or {}
        out[doc["template"]] = doc
    return out


def skill_library() -> dict[str, dict[str, Any]]:
    out = {}
    for path in sorted(SKILLS_DIR.glob("*.yaml")):
        doc = yaml.safe_load(path.read_text()) or {}
        out[doc["key"]] = doc
    return out


def check_tools(tools: list[str]) -> list[str]:
    bad = sorted(set(tools) - READ_TOOLS)
    if bad:
        raise BotError(f"not allowed for bots in this phase (read-only): {', '.join(bad)}")
    return sorted(set(tools))


def check_trigger(kind: str, config: dict[str, Any]) -> dict[str, Any]:
    if kind not in TRIGGER_KINDS:
        raise BotError(f"trigger kind must be one of {TRIGGER_KINDS}")
    if kind == "cron":
        try:
            next_cron(str(config.get("cron") or ""), str(config.get("timezone") or "Asia/Kolkata"))
        except Exception as exc:  # croniter / zoneinfo raise several types
            raise BotError(f"invalid cron schedule: {exc}") from exc
        return {"cron": str(config["cron"]).strip(), "timezone": str(config.get("timezone") or "Asia/Kolkata"),
                **check_schedule(config)}
    if kind == "webhook":
        return {}
    if kind == "watch":
        tool, fields = str(config.get("tool") or ""), [str(f) for f in config.get("fields") or [] if str(f).strip()]
        if tool not in ADS_READ_TOOLS:  # a watch calls MCP directly; bot_eda is computed in the agent, not an MCP tool
            raise BotError(f"watch tool must be one of the live ad read tools, got {tool!r}")
        if not fields:
            raise BotError("watch trigger needs the fields whose change should start a run (e.g. effective_status)")
        args = config.get("args") or {}
        if not isinstance(args, dict):
            raise BotError("watch args must be an object")
        interval = int(config.get("interval_min") or 15)
        if interval < WATCH_MIN_INTERVAL:
            raise BotError(f"watch interval must be at least {WATCH_MIN_INTERVAL} minutes")
        return {"tool": tool, "args": args, "fields": fields, "interval_min": interval}
    sev = [s for s in (config.get("severities") or ["critical", "warning"]) if s in ("critical", "warning", "info")]
    prefix = str(config.get("detector_prefix") or "").strip()
    if not prefix or not sev:
        raise BotError("signal trigger needs detector_prefix and at least one severity")
    # pause_on_hit: a stop rule — the finding's campaign is paused in code before the run (Campaign Pilot)
    return {"detector_prefix": prefix, "severities": sev, **({"pause_on_hit": True} if config.get("pause_on_hit") else {})}


def check_schedule(config: dict[str, Any]) -> dict[str, Any]:
    """D-257: what a schedule does besides its time. All optional; a cron with no task does the bot's goal."""
    out: dict[str, Any] = {}
    title, task = str(config.get("title") or "").strip(), str(config.get("task") or "").strip()
    if title:
        out["title"] = title[:120]
    if task:
        if len(task) > MAX_TASK_CHARS:
            raise BotError(f"a schedule's task is at most {MAX_TASK_CHARS} characters")
        out["task"] = task
    doc = config.get("format_doc")
    if doc:
        if not isinstance(doc, dict) or not all(str(doc.get(k) or "").strip() for k in ("bank", "document_id")):
            raise BotError("format_doc needs bank and document_id")
        out["format_doc"] = {"bank": str(doc["bank"]), "document_id": str(doc["document_id"]),
                             "name": str(doc.get("name") or doc["document_id"])[:200]}
    if config.get("snapshot"):  # D-268: live state read before each run so the brief can track its last decisions
        specs = config["snapshot"]
        if not isinstance(specs, list) or not all(
                isinstance(x, dict) and x.get("tool") in ADS_READ_TOOLS and x.get("fields") and isinstance(x.get("args") or {}, dict)
                for x in specs):
            raise BotError("snapshot needs a list of {tool: a live ad read tool, args, fields}")
        out["snapshot"] = [{"tool": x["tool"], "args": dict(x.get("args") or {}), "fields": [str(f) for f in x["fields"]]}
                           for x in specs]
    if config.get("plan"):  # D-276: the day plan's figures, computed in code (services/bots/plan.py)
        from seleric_swarm.services.bots.plan import check_config

        try:
            out["plan"] = check_config(config["plan"])
        except ValueError as exc:
            raise BotError(str(exc)) from exc
    if config.get("email"):
        out["email"] = check_notify({"email": list(config["email"])})["email"]
    if config.get("quiet"):  # Campaign Pilot: an hourly check emails only when it needs or made a change
        out["quiet"] = True
    return out


MAX_SCOPE_CAMPAIGNS = 20


def check_scope(scope: Any) -> dict[str, Any]:
    """A pilot bot's scope: {"campaigns": {campaign id: name}, "max_daily_budget": rupees}; {} for every other bot.
    The ceiling is the most it may ever set a piloted campaign's daily budget to; a person sets it on the Bots page."""
    if not scope:
        return {}
    if not isinstance(scope, dict) or set(scope) - {"campaigns", "max_daily_budget"}:
        raise BotError("scope is {campaigns, max_daily_budget}")
    camps = scope.get("campaigns") or {}
    if not isinstance(camps, dict) or not camps or len(camps) > MAX_SCOPE_CAMPAIGNS:
        raise BotError(f"scope.campaigns maps 1 to {MAX_SCOPE_CAMPAIGNS} Meta campaign ids to their names")
    out = {}
    for cid, name in camps.items():
        if not str(cid).isdigit() or not isinstance(name, str) or not name.strip() or len(name) > 200:
            raise BotError(f"scope.campaigns: {cid!r} must be a numeric Meta campaign id with its name")
        out[str(cid)] = name.strip()
    cap = scope.get("max_daily_budget")
    if isinstance(cap, bool) or not isinstance(cap, int | float) or not 0 < cap <= 10_000_000:
        raise BotError("scope.max_daily_budget is the approved daily-budget ceiling in rupees, above 0")
    return {"campaigns": out, "max_daily_budget": cap}


def _scope_is_free(conn: Connection, scope: dict[str, Any], brand_id: int, bot_id: str | None) -> None:
    """No two enabled bots of a brand pilot the same campaign: each would refuse the other's changes."""
    for cid in (scope or {}).get("campaigns") or {}:
        other = conn.execute(text("""SELECT name FROM bots.bots WHERE brand_id = :brand AND enabled
                                     AND bot_id IS DISTINCT FROM :b AND scope->'campaigns' ? :c"""),
                             {"brand": brand_id, "b": bot_id, "c": str(cid)}).scalar()
        if other:
            raise BotError(f"campaign {cid} is already piloted by {other}")


def check_notify(notify: dict[str, Any]) -> dict[str, Any]:
    """B19: who gets this bot's emails. Each entry is a contact name, group or address; it must resolve in the email
    contacts (allowed domains) when mail is set up. Without mail the list is kept as typed and nothing is sent."""
    from seleric_swarm.mail.recipients import Clarify, resolve
    from seleric_swarm.mail.session import get_mail_runtime

    refs = list(dict.fromkeys(str(r).strip() for r in (notify.get("email") or []) if str(r).strip()))
    if len(refs) > MAX_NOTIFY:
        raise BotError(f"at most {MAX_NOTIFY} email recipients")
    mail = get_mail_runtime()
    for ref in refs if mail else []:
        found = resolve(ref, mail.contacts)
        if isinstance(found, Clarify):
            raise BotError(found.reason)
    return {"email": refs}


# ---------------------------------------------------------------- bots

_BOT_COLS = ("bot_id, brand_id, name, template, role, enabled, instructions, instructions_version, tools, limits, notify, scope, "
             "version, created_by, updated_by, created_at, updated_at")
_TRIGGER_COLS = "trigger_id, bot_id, kind, config, enabled, next_run_at, cursor, last_fired_at, state, created_at"


def list_bots(conn: Connection) -> list[dict[str, Any]]:
    rows = conn.execute(text(f"""
        SELECT {_BOT_COLS},
          (SELECT MIN(t.next_run_at) FROM bots.triggers t WHERE t.bot_id = b.bot_id AND t.enabled AND t.kind = 'cron') AS next_run_at,
          (SELECT row_to_json(r) FROM (SELECT run_id, status, outcome, trigger_kind, created_at, finished_at
               FROM bots.runs WHERE bot_id = b.bot_id ORDER BY created_at DESC LIMIT 1) r) AS last_run
        FROM bots.bots b ORDER BY b.created_at""")).mappings()
    return [dict(r) for r in rows]


def get_bot(conn: Connection, bot_id: str) -> dict[str, Any]:
    row = conn.execute(text(f"SELECT {_BOT_COLS} FROM bots.bots WHERE bot_id = :b"), {"b": bot_id}).mappings().first()
    if row is None:
        raise KeyError(bot_id)
    bot = dict(row)
    bot["limits"] = {**DEFAULT_LIMITS, **(bot.get("limits") or {})}
    bot["triggers"] = list_triggers(conn, bot_id)
    bot["skills"] = list_skills(conn, bot_id)
    bot["run_tools"] = run_tools(bot)
    return bot


def run_tools(bot: dict[str, Any]) -> list[str]:
    """What a run may call: the bot's extra tools plus the tools of its enabled skills (D-257)."""
    return sorted({*(bot.get("tools") or []), *(t for k in bot.get("skills") or [] if k["enabled"] for t in k.get("tools") or [])})


def create_bot(conn: Connection, *, template: str, actor: str, name: str | None = None,
               role: str | None = None, instructions: str | None = None, brand_id: int = 20,
               scope: dict[str, Any] | None = None) -> dict[str, Any]:
    tpl = templates().get(template)
    if tpl is None:
        raise BotError(f"unknown template {template!r}")
    scope = check_scope(scope if scope is not None else tpl.get("pilot") or {})
    if "pilot" in tpl and not scope:  # a pilot with no campaigns would have no ownership guard at all
        raise BotError("a Campaign Pilot needs its campaigns and approved daily-budget ceiling (scope)")
    _scope_is_free(conn, scope, brand_id, None)
    bot_id = new_id("bot")
    name = unique_name(conn, (name or tpl["name"]).strip())
    role = (role if role is not None else str(tpl.get("role") or "")).strip()[:120]
    ins = (instructions if instructions is not None else str(tpl.get("instructions") or "")).strip()
    if not ins:
        raise BotError("goal is required")
    conn.execute(text("""
        INSERT INTO bots.bots(bot_id, brand_id, name, template, role, instructions, tools, limits, notify, scope, created_by, updated_by)
        VALUES (:b, :brand, :name, :tpl, :role, :ins, CAST(:tools AS jsonb), CAST(:limits AS jsonb), CAST(:notify AS jsonb),
                CAST(:scope AS jsonb), :a, :a)"""),
        {"b": bot_id, "brand": brand_id, "name": name, "tpl": template, "role": role,
         "ins": ins, "tools": _j(check_tools(tpl.get("tools") or [])), "limits": _j(DEFAULT_LIMITS),
         "notify": _j(check_notify(tpl.get("notify") or {})), "scope": _j(scope), "a": actor})
    conn.execute(text("INSERT INTO bots.instruction_versions(bot_id, version, body, author) VALUES (:b, 1, :body, :a)"),
                 {"b": bot_id, "body": ins, "a": actor})
    for trig in tpl.get("triggers") or []:
        add_trigger(conn, bot_id, kind=trig["kind"], config=trig.get("config") or {}, enabled=trig.get("enabled", True))
    for skill in tpl.get("skills") or []:  # a library key, or a skill written inline
        if isinstance(skill, str):
            add_library_skill(conn, bot_id, skill, author=actor)
        else:
            save_skill(conn, bot_id, name=skill["name"], body=skill["body"], author=actor, tools=skill.get("tools") or [])
    return get_bot(conn, bot_id)


def unique_name(conn: Connection, base: str) -> str:
    """Two bots from one template must be told apart in the list: the second "Marketing" becomes "Marketing 2"."""
    taken = {r[0] for r in conn.execute(text("SELECT name FROM bots.bots"))}
    name, n = base, 2
    while name in taken:
        name, n = f"{base} {n}", n + 1
    return name


def delete_bot(conn: Connection, bot_id: str) -> None:
    """Removes the bot with its triggers, runs, activity and skills (FK cascade). Its Hindsight memory bank is kept.
    Refused while a run is in progress: the worker would write activity for a run that no longer exists."""
    if conn.execute(text("SELECT 1 FROM bots.runs WHERE bot_id = :b AND status = 'running' LIMIT 1"), {"b": bot_id}).first():
        raise BotError("a run is in progress; delete the bot once it finishes")
    if conn.execute(text("DELETE FROM bots.bots WHERE bot_id = :b"), {"b": bot_id}).rowcount == 0:
        raise KeyError(bot_id)


def update_bot(conn: Connection, bot_id: str, *, expected_version: int, actor: str, changes: dict[str, Any]) -> dict[str, Any]:
    current = get_bot(conn, bot_id)
    if current["version"] != expected_version:
        raise VersionConflict(f"bot changed since you opened it (version {current['version']}, you had {expected_version})")
    sets, params = ["version = version + 1", "updated_by = :a", "updated_at = NOW()"], {"b": bot_id, "a": actor}
    for key in ("name", "role", "enabled"):
        if key in changes:
            sets.append(f"{key} = :{key}")
            params[key] = changes[key]
    if "tools" in changes:
        sets.append("tools = CAST(:tools AS jsonb)")
        params["tools"] = _j(check_tools(list(changes["tools"])))
    if "notify" in changes:
        sets.append("notify = CAST(:notify AS jsonb)")
        params["notify"] = _j(check_notify(changes["notify"] or {}))
    if "scope" in changes:  # a person on the Bots page only: bot_settings (chat) never passes it
        scope = check_scope(changes["scope"])
        if current.get("scope") and not scope:
            raise BotError("a Campaign Pilot keeps at least one campaign; pause the bot instead")
        _scope_is_free(conn, scope, current["brand_id"], bot_id)
        sets.append("scope = CAST(:scope AS jsonb)")
        params["scope"] = _j(scope)
    if "limits" in changes:
        limits = {k: int(v) for k, v in (changes["limits"] or {}).items() if k in DEFAULT_LIMITS and int(v) >= 0}
        sets.append("limits = CAST(:limits AS jsonb)")
        params["limits"] = _j({**current["limits"], **limits})
    if "instructions" in changes and changes["instructions"] != current["instructions"]:
        version = current["instructions_version"] + 1
        sets += ["instructions = :ins", "instructions_version = :iv"]
        params |= {"ins": changes["instructions"], "iv": version}
        conn.execute(text("INSERT INTO bots.instruction_versions(bot_id, version, body, author) VALUES (:b, :v, :body, :a)"),
                     {"b": bot_id, "v": version, "body": changes["instructions"], "a": actor})
    conn.execute(text(f"UPDATE bots.bots SET {', '.join(sets)} WHERE bot_id = :b"), params)
    return get_bot(conn, bot_id)


# ---------------------------------------------------------------- triggers

def list_triggers(conn: Connection, bot_id: str) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(text(
        f"SELECT {_TRIGGER_COLS} FROM bots.triggers WHERE bot_id = :b ORDER BY created_at"), {"b": bot_id}).mappings()]


def secret_hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def webhook_trigger(conn: Connection, trigger_id: str) -> dict[str, Any] | None:
    """The enabled webhook trigger of an enabled bot, with its secret hash (only the hook endpoint reads that)."""
    row = conn.execute(text("""SELECT t.trigger_id, t.bot_id, t.secret_hash FROM bots.triggers t
                               JOIN bots.bots b ON b.bot_id = t.bot_id
                               WHERE t.trigger_id = :t AND t.kind = 'webhook' AND t.enabled AND b.enabled"""),
                       {"t": trigger_id}).mappings().first()
    return dict(row) if row else None


def add_trigger(conn: Connection, bot_id: str, *, kind: str, config: dict[str, Any], enabled: bool = True) -> dict[str, Any]:

    config = check_trigger(kind, config)
    # cron: next slot; watch: first check right away (it records the baseline, it does not fire)
    next_run = next_cron(config["cron"], config["timezone"]) if kind == "cron" else datetime.now(UTC) if kind == "watch" else None
    # a new signal trigger starts at the newest finding event: it reacts to what happens from now on, not to history
    cursor = (conn.execute(text("SELECT COALESCE(MAX(id), 0) FROM monitor.finding_events")).scalar()
              if kind == "signal" else None)
    secret = secrets.token_urlsafe(32) if kind == "webhook" else None
    trigger_id = new_id("trg")
    conn.execute(text("""INSERT INTO bots.triggers(trigger_id, bot_id, kind, config, enabled, next_run_at, cursor, secret_hash)
                         VALUES (:t, :b, :k, CAST(:c AS jsonb), :e, :n, :cur, :sh)"""),
                 {"t": trigger_id, "b": bot_id, "k": kind, "c": _j(config), "e": enabled, "n": next_run, "cur": cursor,
                  "sh": secret_hash(secret) if secret else None})
    row = dict(conn.execute(text(f"SELECT {_TRIGGER_COLS} FROM bots.triggers WHERE trigger_id = :t"),
                            {"t": trigger_id}).mappings().one())
    return {**row, "secret": secret} if secret else row  # shown once; only its hash is kept


def set_trigger_enabled(conn: Connection, bot_id: str, trigger_id: str, enabled: bool) -> None:

    row = conn.execute(text("SELECT kind, config FROM bots.triggers WHERE trigger_id = :t AND bot_id = :b"),
                       {"t": trigger_id, "b": bot_id}).mappings().first()
    if row is None:
        raise KeyError(trigger_id)
    next_run = (None if not enabled else next_cron(row["config"]["cron"], row["config"]["timezone"]) if row["kind"] == "cron"
                else datetime.now(UTC) if row["kind"] == "watch" else None)
    conn.execute(text("UPDATE bots.triggers SET enabled = :e, next_run_at = :n WHERE trigger_id = :t"),
                 {"e": enabled, "n": next_run, "t": trigger_id})


def update_trigger(conn: Connection, bot_id: str, trigger_id: str, config: dict[str, Any]) -> dict[str, Any]:
    """Replace a trigger's settings (D-257: schedules are editable). Kind and webhook secret stay; a cron moves to its
    next slot under the new expression."""

    row = conn.execute(text("SELECT kind, enabled, config FROM bots.triggers WHERE trigger_id = :t AND bot_id = :b"),
                       {"t": trigger_id, "b": bot_id}).mappings().first()
    if row is None:
        raise KeyError(trigger_id)
    # D-268: the Schedules UI / save_schedule often omit snapshot; keep the live-tracking specs already on the cron
    for key in ("snapshot", "plan"):  # D-276: the plan config is kept the same way
        if row["kind"] == "cron" and key not in config and (row["config"] or {}).get(key):
            config = {**config, key: row["config"][key]}
    config = check_trigger(row["kind"], config)
    sets = "config = CAST(:c AS jsonb)"
    params: dict[str, Any] = {"c": _j(config), "t": trigger_id}
    if row["kind"] == "cron":
        sets += ", next_run_at = :n"
        params["n"] = next_cron(config["cron"], config["timezone"]) if row["enabled"] else None
    conn.execute(text(f"UPDATE bots.triggers SET {sets} WHERE trigger_id = :t"), params)
    return dict(conn.execute(text(f"SELECT {_TRIGGER_COLS} FROM bots.triggers WHERE trigger_id = :t"),
                             {"t": trigger_id}).mappings().one())


def delete_trigger(conn: Connection, bot_id: str, trigger_id: str) -> None:
    conn.execute(text("DELETE FROM bots.triggers WHERE trigger_id = :t AND bot_id = :b"), {"t": trigger_id, "b": bot_id})


# ---------------------------------------------------------------- runs

def enqueue_run(conn: Connection, bot_id: str, *, kind: str, reason: str, query: str = "", trigger_id: str | None = None,
                dedupe_key: str | None = None, requested_by: str = "", detail: dict[str, Any] | None = None) -> dict[str, Any]:
    """Queue a run, or fold this trigger into the bot's run that is still waiting to start.

    Returns ``{"run_id", "status": "queued" | "merged" | "duplicate"}``. A scheduled/signal trigger whose
    ``dedupe_key`` was already used is a no-op, so a second scheduler tick or a repeated signal never runs twice.
    """
    if dedupe_key:
        seen = conn.execute(text("SELECT run_id FROM bots.runs WHERE dedupe_key = :k UNION ALL "
                                 "SELECT run_id FROM bots.runs WHERE merged @> CAST(:m AS jsonb) LIMIT 1"),
                            {"k": dedupe_key, "m": _j([{"dedupe_key": dedupe_key}])}).first()
        if seen:
            return {"run_id": seen[0], "status": "duplicate"}
    entry = {"kind": kind, "reason": reason, "trigger_id": trigger_id, "dedupe_key": dedupe_key, **(detail or {})}
    # chat/manual always get their own run: the person is waiting for that answer. D-257: so does a schedule with its
    # own task (a report), and nothing merges into one: its task, format and recipients are its trigger's.
    waiting = waiting_run(conn, bot_id, trigger_id, kind)
    if waiting:
        conn.execute(text("UPDATE bots.runs SET merged = merged || CAST(:m AS jsonb) WHERE run_id = :r"),
                     {"m": _j([entry]), "r": waiting[0]})
        _activity(conn, waiting[0], bot_id, kind="trigger", outcome="completed",
                  summary=f"Merged {kind} trigger: {reason}", detail=entry)
        return {"run_id": waiting[0], "status": "merged"}
    run_id = new_id("run")
    conn.execute(text("""INSERT INTO bots.runs(run_id, bot_id, trigger_id, trigger_kind, reason, query, dedupe_key, requested_by)
                         VALUES (:r, :b, :t, :k, :reason, :q, :d, :by)"""),
                 {"r": run_id, "b": bot_id, "t": trigger_id, "k": kind, "reason": reason, "q": query, "d": dedupe_key,
                  "by": requested_by})
    _activity(conn, run_id, bot_id, kind="trigger", outcome="completed", summary=f"{kind.capitalize()}: {reason}", detail=entry)
    return {"run_id": run_id, "status": "queued"}


def waiting_run(conn: Connection, bot_id: str, trigger_id: str | None, kind: str) -> tuple[str] | None:
    """The bot's queued run this trigger would fold into, if any (only automatic kinds without their own task merge)."""
    if kind not in AUTO_KINDS or _has_task(conn, trigger_id):
        return None
    return conn.execute(text("""SELECT r.run_id FROM bots.runs r WHERE r.bot_id = :b AND r.status = 'queued'
                               AND r.trigger_kind = ANY(:auto)
                               AND NOT EXISTS (SELECT 1 FROM bots.triggers t WHERE t.trigger_id = r.trigger_id
                                               AND COALESCE(t.config->>'task', '') <> '')
                               ORDER BY r.created_at LIMIT 1 FOR UPDATE OF r"""),
                        {"b": bot_id, "auto": list(AUTO_KINDS)}).first()


def _has_task(conn: Connection, trigger_id: str | None) -> bool:
    return bool(trigger_id) and bool(conn.execute(text(
        "SELECT COALESCE(config->>'task', '') <> '' FROM bots.triggers WHERE trigger_id = :t"), {"t": trigger_id}).scalar())


def latest_schedule(conn: Connection, bot_id: str) -> str | None:
    """The bot's enabled schedule that fired last: a bare Run now repeats that report (its plan, tracking, format)."""
    return conn.execute(text("""SELECT trigger_id FROM bots.triggers WHERE bot_id = :b AND kind = 'cron' AND enabled
                               ORDER BY last_fired_at DESC NULLS LAST, created_at LIMIT 1"""), {"b": bot_id}).scalar()


def get_trigger(conn: Connection, trigger_id: str | None) -> dict[str, Any] | None:
    if not trigger_id:
        return None
    row = conn.execute(text(f"SELECT {_TRIGGER_COLS} FROM bots.triggers WHERE trigger_id = :t"), {"t": trigger_id}).mappings().first()
    return dict(row) if row else None


def skip_run(conn: Connection, bot_id: str, *, kind: str, reason: str, why: str, trigger_id: str | None,
             dedupe_key: str | None) -> None:
    """A trigger fired but a limit stopped it: keep a visible record instead of dropping it silently."""
    run_id = new_id("run")
    conn.execute(text("""INSERT INTO bots.runs(run_id, bot_id, trigger_id, trigger_kind, reason, status, dedupe_key, outcome,
                         finished_at) VALUES (:r, :b, :t, :k, :reason, 'skipped', :d, 'skipped', NOW())"""),
                 {"r": run_id, "b": bot_id, "t": trigger_id, "k": kind, "reason": reason, "d": dedupe_key})
    _activity(conn, run_id, bot_id, kind="note", outcome="skipped", summary=why)


def scheduled_runs_today(conn: Connection, bot_id: str, tz: str = "Asia/Kolkata") -> int:
    return int(conn.execute(text("""SELECT COUNT(*) FROM bots.runs WHERE bot_id = :b AND trigger_kind = ANY(:auto)
                                    AND status <> 'skipped'
                                    AND (created_at AT TIME ZONE :tz)::date = (NOW() AT TIME ZONE :tz)::date"""),
                            {"b": bot_id, "tz": tz, "auto": list(AUTO_KINDS)}).scalar() or 0)


def claim_run(conn: Connection) -> dict[str, Any] | None:
    """The oldest queued run of an enabled bot that has nothing running (one run at a time per bot).

    Honors ``next_retry_at`` so requeued LLM failures wait out their backoff.
    """
    row = conn.execute(text("""
        SELECT r.* FROM bots.runs r JOIN bots.bots b ON b.bot_id = r.bot_id
        WHERE r.status = 'queued' AND b.enabled
          AND (r.next_retry_at IS NULL OR r.next_retry_at <= NOW())
          AND NOT EXISTS (SELECT 1 FROM bots.runs x WHERE x.bot_id = r.bot_id AND x.status = 'running')
        ORDER BY r.created_at LIMIT 1 FOR UPDATE OF r SKIP LOCKED""")).mappings().first()
    if row is None:
        return None
    conn.execute(text("""UPDATE bots.runs SET status = 'running', started_at = NOW(),
                         next_retry_at = NULL WHERE run_id = :r"""), {"r": row["run_id"]})
    return dict(row)


def finish_run(conn: Connection, run_id: str, *, status: str, outcome: str | None, answer: str, error: str | None,
               mission_id: str | None, instructions_version: int | None, tool_calls: int,
               report: dict[str, Any] | None = None) -> None:
    conn.execute(text("""UPDATE bots.runs SET status = :s, outcome = :o, answer = :a, error = :e, mission_id = :m,
                         instructions_version = :iv, tool_calls = :tc, report = CAST(:rep AS jsonb), finished_at = NOW()
                         WHERE run_id = :r"""),
                 {"s": status, "o": outcome, "a": answer, "e": error, "m": mission_id, "iv": instructions_version,
                  "tc": tool_calls, "rep": None if report is None else _j(report), "r": run_id})


# Cap: attempt 0 + 2 requeues = 3 total tries (plan: "2 requeues").
BOT_LLM_MAX_REQUEUES = 2


def requeue_run(conn: Connection, run_id: str, *, delay_s: float, why: str) -> int:
    """Put a failed run back on the queue after a transient LLM failure. Returns the new attempt count."""
    row = conn.execute(text("SELECT attempt FROM bots.runs WHERE run_id = :r FOR UPDATE"), {"r": run_id}).mappings().first()
    attempt = int((row or {}).get("attempt") or 0) + 1
    conn.execute(text("""UPDATE bots.runs SET status = 'queued', attempt = :a, outcome = NULL, answer = NULL,
                         error = NULL, finished_at = NULL, started_at = NULL, mission_id = NULL, tool_calls = 0,
                         report = NULL, next_retry_at = NOW() + make_interval(secs => :d)
                         WHERE run_id = :r"""),
                 {"a": attempt, "d": max(0.0, delay_s), "r": run_id})
    return attempt



def previous_auto_outcome(conn: Connection, bot_id: str, run_id: str) -> str | None:
    """Outcome of the bot's last finished automatic run before this one (for the 'unverified twice' rule, B20)."""
    return conn.execute(text("""SELECT outcome FROM bots.runs WHERE bot_id = :b AND run_id <> :r AND trigger_kind = ANY(:auto)
                                AND status IN ('completed', 'partial', 'failed') ORDER BY finished_at DESC NULLS LAST LIMIT 1"""),
                        {"b": bot_id, "r": run_id, "auto": list(AUTO_KINDS)}).scalar()


def fail_stale_runs(conn: Connection, older_than_s: int) -> int:
    """A worker that died mid-run leaves 'running' rows; free the bot so its queue moves again."""
    return conn.execute(text("""UPDATE bots.runs SET status = 'failed', error = 'worker stopped during the run',
                                finished_at = NOW() WHERE status = 'running'
                                AND started_at < NOW() - make_interval(secs => :s)"""), {"s": older_than_s}).rowcount


def list_runs(conn: Connection, bot_id: str, *, kind: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
    where = "bot_id = :b" + (" AND trigger_kind = :k" if kind else "")
    return [dict(r) for r in conn.execute(text(
        f"SELECT * FROM bots.runs WHERE {where} ORDER BY created_at DESC LIMIT :n"),
        {"b": bot_id, "k": kind, "n": limit}).mappings()]


def get_run(conn: Connection, bot_id: str, run_id: str) -> dict[str, Any]:
    row = conn.execute(text("SELECT * FROM bots.runs WHERE bot_id = :b AND run_id = :r"),
                       {"b": bot_id, "r": run_id}).mappings().first()
    if row is None:
        raise KeyError(run_id)
    return dict(row)


def inbox(conn: Connection, *, days: int = 1, tz: str = "Asia/Kolkata", limit: int = 200) -> list[dict[str, Any]]:
    """D-253: every bot's non-chat runs since local midnight ``days - 1`` days ago, newest first, with the bot's name."""
    return [dict(r) for r in conn.execute(text("""
        SELECT r.*, b.name AS bot_name, b.brand_id FROM bots.runs r JOIN bots.bots b ON b.bot_id = r.bot_id
        WHERE r.trigger_kind <> 'chat'
          AND r.created_at >= (date_trunc('day', NOW() AT TIME ZONE :tz) - make_interval(days => :d - 1)) AT TIME ZONE :tz
        ORDER BY r.created_at DESC LIMIT :n"""), {"tz": tz, "d": days, "n": limit}).mappings()]


def dismiss_run(conn: Connection, run_id: str, *, actor: str, undo: bool = False) -> dict[str, Any]:
    row = conn.execute(text("""UPDATE bots.runs SET dismissed_at = CASE WHEN :u THEN NULL ELSE NOW() END,
                                dismissed_by = CASE WHEN :u THEN NULL ELSE :a END
                                WHERE run_id = :r RETURNING run_id, dismissed_at, dismissed_by"""),
                       {"u": undo, "a": actor, "r": run_id}).mappings().first()
    if row is None:
        raise KeyError(run_id)
    return dict(row)


def list_activity(conn: Connection, bot_id: str, *, limit: int = 200) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(text(
        "SELECT * FROM bots.activity WHERE bot_id = :b ORDER BY id DESC LIMIT :n"), {"b": bot_id, "n": limit}).mappings()]


def _activity(conn: Connection, run_id: str, bot_id: str, *, kind: str, outcome: str, summary: str = "",
              tool: str | None = None, target: str | None = None, scope: str | None = None, decision: str | None = None,
              detail: dict[str, Any] | None = None, at: datetime | None = None) -> None:
    conn.execute(text("""INSERT INTO bots.activity(run_id, bot_id, at, kind, tool, target, scope, decision, outcome, summary, detail)
                         VALUES (:r, :b, COALESCE(:at, NOW()), :k, :tool, :target, :scope, :d, :o, :s, CAST(:detail AS jsonb))"""),
                 {"r": run_id, "b": bot_id, "at": at, "k": kind, "tool": tool, "target": target, "scope": scope, "d": decision,
                  "o": outcome, "s": summary[:500], "detail": _j(detail or {})})


add_activity = _activity


# ---------------------------------------------------------------- skills

def list_skills(conn: Connection, bot_id: str) -> list[dict[str, Any]]:
    lib = skill_library()
    return [_with_library(dict(r), lib) for r in conn.execute(text(
        "SELECT * FROM bots.skills WHERE bot_id = :b ORDER BY name"), {"b": bot_id}).mappings()]


def _same_as_library(name: str, body: str, tools: list[str], lib: dict[str, Any]) -> bool:
    return (name.strip(), body.strip(), sorted(tools)) == (lib["name"].strip(), lib["body"].strip(), sorted(lib.get("tools") or []))


def _with_library(row: dict[str, Any], library: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """D-260: an unedited library skill is the library's current text and tools; an edited one is the bot's own copy,
    flagged ``library_differs`` when the library has changed since (Settings offers Update)."""
    lib = library.get(row.get("library") or "")
    row["library_differs"] = False
    if lib is None:  # own skill, or its library file was removed: the stored copy
        return row
    if not row.get("edited"):
        return {**row, "name": lib["name"], "body": lib["body"].strip(), "tools": sorted(lib.get("tools") or [])}
    row["library_differs"] = not _same_as_library(row["name"], row["body"], row.get("tools") or [], lib)
    return row


def save_skill(conn: Connection, bot_id: str, *, name: str, body: str, author: str, enabled: bool = True,
               skill_id: str | None = None, tools: list[str] | None = None, library: str | None = None) -> dict[str, Any]:
    """Create a skill, or replace one (by id). Names are unique per bot. ``tools=None`` keeps a replaced skill's tools."""
    name, body = name.strip(), body.strip()
    tools_json = None if tools is None else _j(check_tools(list(tools)))
    if not name or not body:
        raise BotError("a skill needs a name and a body")
    taken = conn.execute(text("SELECT skill_id FROM bots.skills WHERE bot_id = :b AND name = :n"), {"b": bot_id, "n": name}).first()
    if taken and taken[0] != skill_id:
        raise BotError(f"this bot already has a skill named {name!r}")
    if skill_id:
        library = conn.execute(text("SELECT library FROM bots.skills WHERE skill_id = :s AND bot_id = :b"),
                               {"s": skill_id, "b": bot_id}).scalar()
        lib = skill_library().get(library or "")
        if lib is not None and tools is None:  # a library skill reads with the library's current tools
            tools_json = _j(check_tools(list(lib.get("tools") or [])))
        # D-260: saved with the library's own text (e.g. only switched on/off) it keeps following the library
        edited = lib is None or not _same_as_library(name, body, json.loads(tools_json or "[]"), lib)
        done = conn.execute(text("""UPDATE bots.skills SET name = :n, body = :body, enabled = :e, author = :a, updated_at = NOW(),
                             tools = COALESCE(CAST(:tools AS jsonb), tools), edited = :ed
                             WHERE skill_id = :s AND bot_id = :b"""),
                     {"n": name, "body": body, "e": enabled, "a": author, "s": skill_id, "b": bot_id,
                      "tools": tools_json, "ed": edited})
        if not done.rowcount:
            raise KeyError(skill_id)
    else:
        skill_id = new_id("skl")
        conn.execute(text("""INSERT INTO bots.skills(skill_id, bot_id, name, body, enabled, author, tools, library, edited)
                             VALUES (:s, :b, :n, :body, :e, :a, CAST(:tools AS jsonb), :lib, :ed)"""),
                     {"s": skill_id, "b": bot_id, "n": name, "body": body, "e": enabled, "a": author,
                      "tools": tools_json or "[]", "lib": library, "ed": library is None})
    return _with_library(dict(conn.execute(text("SELECT * FROM bots.skills WHERE skill_id = :s"), {"s": skill_id}).mappings().one()),
                         skill_library())


def delete_skill(conn: Connection, bot_id: str, skill_id: str) -> None:
    conn.execute(text("DELETE FROM bots.skills WHERE skill_id = :s AND bot_id = :b"), {"s": skill_id, "b": bot_id})


def add_library_skill(conn: Connection, bot_id: str, key: str, *, author: str) -> dict[str, Any]:
    """Turn on a library skill for this bot: it follows the library until someone edits it for this bot (D-260).
    Already there: switched on again, the bot's own edits kept."""
    lib = skill_library().get(key)
    if lib is None:
        raise BotError(f"unknown skill {key!r}")
    have = conn.execute(text("SELECT skill_id FROM bots.skills WHERE bot_id = :b AND library = :k"),
                        {"b": bot_id, "k": key}).scalar()
    if have:
        conn.execute(text("UPDATE bots.skills SET enabled = TRUE, updated_at = NOW() WHERE skill_id = :s"), {"s": have})
        return _with_library(dict(conn.execute(text("SELECT * FROM bots.skills WHERE skill_id = :s"), {"s": have}).mappings().one()),
                             skill_library())
    return save_skill(conn, bot_id, name=lib["name"], body=lib["body"], author=author, tools=lib.get("tools") or [],
                      library=key)


def reset_skill_to_library(conn: Connection, bot_id: str, skill_id: str, *, author: str) -> dict[str, Any]:
    """D-260 Update: drop this bot's edits so the skill follows the library again."""
    done = conn.execute(text("""UPDATE bots.skills SET edited = FALSE, author = :a, updated_at = NOW()
                                WHERE skill_id = :s AND bot_id = :b AND library IS NOT NULL"""),
                        {"a": author, "s": skill_id, "b": bot_id}).rowcount
    if not done:
        raise KeyError(skill_id)
    return _with_library(dict(conn.execute(text("SELECT * FROM bots.skills WHERE skill_id = :s"), {"s": skill_id}).mappings().one()),
                         skill_library())
