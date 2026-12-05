"""D-274: when a bot's Meta change runs without a person — Claude Code's permission model, adapted to bots.

A bot has a mode and three rule lists, like Claude Code's ``defaultMode`` and ``permissions.allow / ask / deny``:

* ``ask``        a person approves every change (default)
* ``auto_edits`` changes to existing campaigns, ad sets and ads run at once; anything that creates or uploads waits
* ``auto_all``   every change runs at once, launches included
* ``plan``       the bot files nothing; it writes the plan in its answer

A rule is a tool name, optionally narrowed by arguments: ``meta_campaigns_set_status(status=PAUSED)``.
Precedence is Claude Code's: deny, then ask, then allow, then the mode. Managed rules in
``config/bots/permissions.yaml`` apply to every bot and a bot's own rules cannot loosen them.
A proposal runs on its own only when every step is allowed. ADS_ACTIONS_ENABLED and the MCP guardrails still apply.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

import yaml

from seleric_swarm.services.bots import store

MODES = ("ask", "auto_edits", "auto_all", "plan")
LISTS = ("allow", "ask", "deny")
MAX_RULES = 50
DEFAULT: dict[str, Any] = {"mode": "ask", "allow": [], "ask": [], "deny": []}
MANAGED_FILE = store.TEMPLATES_DIR / "permissions.yaml"


class RuleError(ValueError):
    pass


def write_tools() -> frozenset[str]:
    from seleric_swarm.services.bots.proposals import META_WRITE_TOOLS  # proposals imports this module

    return META_WRITE_TOOLS


def creates() -> frozenset[str]:
    """Steps that make something new: they wait in auto_edits."""
    from seleric_swarm.services.bots import creatives

    return frozenset({*(t for t in write_tools() if t.endswith("_create") or "_create_" in t), *creatives.UPLOAD_TOOLS})


def parse(rule: str) -> tuple[str, dict[str, str]]:
    """``tool`` or ``tool(key=value, key=value)`` -> (tool, {key: value})."""
    head, paren, rest = str(rule).strip().partition("(")
    tool, args = head.strip(), {}
    if paren:
        if not rest.endswith(")"):
            raise RuleError(f"rule {rule!r}: missing ')'")
        for part in filter(None, (p.strip() for p in rest[:-1].split(","))):
            key, eq, value = part.partition("=")
            if not eq or not key.strip() or not value.strip():
                raise RuleError(f"rule {rule!r}: write each condition as key=value")
            args[key.strip()] = value.strip()
    if tool not in write_tools():
        raise RuleError(f"rule {rule!r}: {tool!r} is not a Meta write tool ({', '.join(sorted(write_tools()))})")
    return tool, args


def check(perms: dict[str, Any]) -> dict[str, Any]:
    """The bot's settings as stored; refuses an unknown mode, list or rule (trust boundary: the API body)."""
    unknown = set(perms) - {"mode", *LISTS}
    if unknown:
        raise RuleError(f"unknown permission settings: {sorted(unknown)}")
    mode = perms.get("mode", "ask")
    if mode not in MODES:
        raise RuleError(f"mode must be one of {MODES}")
    out: dict[str, Any] = {"mode": mode}
    for name in LISTS:
        rules = [str(r).strip() for r in perms.get(name) or [] if str(r).strip()]
        if len(rules) > MAX_RULES:
            raise RuleError(f"{name}: at most {MAX_RULES} rules")
        for r in rules:
            parse(r)
        out[name] = list(dict.fromkeys(rules))
    return out


@lru_cache(maxsize=1)
def managed() -> dict[str, list[str]]:
    """Rules every bot gets (deny / ask only: a managed allow would loosen a bot's own ask)."""
    if not MANAGED_FILE.exists():
        return {"deny": [], "ask": []}
    raw = yaml.safe_load(MANAGED_FILE.read_text()) or {}
    return {k: check({k: raw.get(k) or []})[k] for k in ("deny", "ask")}


def effective(bot: dict[str, Any]) -> dict[str, Any]:
    return {**DEFAULT, **(bot.get("permissions") or {})}


def _matches(rule: str, call: dict[str, Any]) -> bool:
    tool, args = parse(rule)
    given = call.get("arguments") or {}
    return tool == call.get("tool") and all(k in given and str(given[k]).casefold() == v.casefold() for k, v in args.items())


def step(perms: dict[str, Any], call: dict[str, Any]) -> tuple[str, str]:
    """('deny' | 'ask' | 'allow', why) for one planned call."""
    held = managed()
    for name, rules, why in (("deny", held["deny"], "managed rule"), ("deny", perms["deny"], "rule"),
                             ("ask", held["ask"], "managed rule"), ("ask", perms["ask"], "rule"),
                             ("allow", perms["allow"], "rule")):
        hit = next((r for r in rules if _matches(r, call)), None)
        if hit:
            return name, f"{why} {name}: {hit}"
    mode = perms["mode"]
    if mode == "plan":
        return "deny", "plan mode: this bot files no changes"
    if mode == "auto_all" or (mode == "auto_edits" and call.get("tool") not in creates()):
        return "allow", f"mode {mode}"
    return "ask", f"mode {mode}"


def decide(bot: dict[str, Any], calls: list[dict[str, Any]]) -> tuple[str, str]:
    """The whole proposal: denied if any step is, runs on its own only if every step is allowed."""
    perms = effective(bot)
    results = [(i, *step(perms, c)) for i, c in enumerate(calls)]
    for verdict in ("deny", "ask"):
        hit = next(((i, why) for i, v, why in results if v == verdict), None)
        if hit:
            return verdict, f"step {hit[0] + 1} ({calls[hit[0]].get('tool')}): {hit[1]}"
    return "allow", "; ".join(sorted({why for _, _, why in results}))
