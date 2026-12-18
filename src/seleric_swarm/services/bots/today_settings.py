"""Today page pace settings: daily net-sales goal and the rolling-average window.

Stored in ``bots.settings`` (key ``today``), same pattern as the campaign meter (D-281).
Defaults come from ``config/hot_path.yaml`` ``today:`` (then ``bar_days``), not from code alone.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

KEY = "today"
# Fallback only when hot_path.yaml is missing; prefer load_defaults().
_FALLBACK = {"daily_goal_net_sales": 300_000.0, "avg_days": 28}


class SettingsError(ValueError):
    pass


class Conflict(SettingsError):
    pass


def load_defaults() -> dict[str, Any]:
    """Operator defaults from hot_path.yaml; code fallbacks only if the file is absent."""
    try:
        from seleric_swarm.services.bots import hot_config

        cfg = hot_config.load()
        today = cfg.get("today") if isinstance(cfg.get("today"), dict) else {}
        goal = today.get("daily_goal_net_sales", _FALLBACK["daily_goal_net_sales"])
        days = today.get("avg_days", cfg.get("bar_days", _FALLBACK["avg_days"]))
        return {"daily_goal_net_sales": float(goal), "avg_days": int(days)}
    except Exception:
        return dict(_FALLBACK)


def check(value: dict[str, Any]) -> dict[str, Any]:
    """Daily goal > 0 INR; average window 7–90 complete days."""
    try:
        goal, days = float(value["daily_goal_net_sales"]), int(value["avg_days"])
    except (KeyError, TypeError, ValueError) as exc:
        raise SettingsError("daily_goal_net_sales and avg_days are required numbers") from exc
    if goal <= 0:
        raise SettingsError("daily_goal_net_sales must be greater than 0")
    if not 7 <= days <= 90:
        raise SettingsError("avg_days must be 7 to 90")
    return {"daily_goal_net_sales": goal, "avg_days": days}


def settings(conn: Connection) -> tuple[dict[str, Any], int]:
    defaults = load_defaults()
    row = conn.execute(text("SELECT value, version FROM bots.settings WHERE key = :k"), {"k": KEY}).first()
    if not row:
        return dict(defaults), 0
    return {k: row[0].get(k, v) for k, v in defaults.items()}, int(row[1])


def save(conn: Connection, value: dict[str, Any], expected_version: int, by: str) -> tuple[dict[str, Any], int]:
    clean = check(value)
    current = conn.execute(text("SELECT version FROM bots.settings WHERE key = :k FOR UPDATE"), {"k": KEY}).scalar()
    if (current or 0) != expected_version:
        raise Conflict(f"the Today settings changed since you opened them (version {current or 0}, you had {expected_version})")
    conn.execute(text("""INSERT INTO bots.settings(key, value, version, updated_by, updated_at)
                         VALUES (:k, CAST(:v AS jsonb), 1, :by, NOW())
                         ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, version = bots.settings.version + 1,
                                                         updated_by = EXCLUDED.updated_by, updated_at = NOW()"""),
                 {"k": KEY, "v": json.dumps(clean), "by": by})
    return clean, (current or 0) + 1
