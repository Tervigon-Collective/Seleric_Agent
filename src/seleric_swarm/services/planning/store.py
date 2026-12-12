"""Planning's own records: hand-entered figures and shadow plans. Both are append-only, and nothing else is written."""

from __future__ import annotations

import json
import os
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Connection, text

from seleric_swarm.services.planning.records import Objectives


def people() -> dict[str, list[str]]:
    """Who may enter each department's figures: ``PLAN_INPUT_OWNERS="Finance=Asha,Ravi;Warehouse=Meena"``.

    There is no login yet (B9), so a name is chosen from this list and recorded, not verified."""
    pairs = (part.partition("=") for part in os.getenv("PLAN_INPUT_OWNERS", "").split(";") if part.strip())
    return {owner.strip(): [n.strip() for n in names.split(",") if n.strip()] for owner, _, names in pairs}


def read_inputs(conn: Connection, brand_id: int, objectives: Objectives, day: date) -> list[dict[str, Any]]:
    """Every figure the records ask for, with its newest entry (one per date for dated figures). An entry counts only from
    the day it was true until it expires."""
    rows = [dict(r) for r in conn.execute(text(
        """SELECT DISTINCT ON (key, for_date) id, key, value, as_of, valid_until, entered_by, source, for_date FROM monitor.plan_inputs
           WHERE brand_id = :b ORDER BY key, for_date, id DESC"""), {"b": brand_id}).mappings()]
    out = []
    for key, spec in objectives.inputs.items():
        mine = [{**r, "current": r["as_of"] <= day <= r["valid_until"]} for r in rows if r["key"] == key and (r["for_date"] is not None) == spec.dated]
        one = mine[0] if mine and not spec.dated else {}
        out.append({"key": key, **spec.model_dump(), "entries": mine if spec.dated else [], "people": people().get(spec.owner, []),
                    **{k: one.get(k) for k in ("id", "value", "as_of", "valid_until", "entered_by", "source")},
                    "current": any(r["current"] for r in mine)})
    return out


def known(inputs: list[dict[str, Any]]) -> dict[str, float | None]:
    return {i["key"]: i["value"] if i["current"] else None for i in inputs if not i["dated"]}


def dated(inputs: list[dict[str, Any]], key: str) -> dict[date, float]:
    return {e["for_date"]: e["value"] for i in inputs if i["key"] == key for e in i["entries"] if e["current"]}


def add_input(conn: Connection, brand_id: int, objectives: Objectives, today: date, *, key: str, value: float, as_of: date | None,
              entered_by: str, source: str, for_date: date | None) -> None:
    """Raises ``ValueError`` with a reason the form can show."""
    spec, as_of = objectives.inputs.get(key), as_of or today
    if spec is None:
        raise ValueError("no such figure")
    if entered_by not in people().get(spec.owner, []):
        raise PermissionError(f"choose a person allowed to enter {spec.owner} figures (PLAN_INPUT_OWNERS)")
    if value < spec.min:
        raise ValueError(f"must be at least {spec.min:,.0f}")
    if as_of > today:
        raise ValueError("the date it was true is in the future")
    if spec.dated != (for_date is not None):
        raise ValueError("choose the date this figure is for" if spec.dated else "this figure has no date of its own")
    conn.execute(text("""INSERT INTO monitor.plan_inputs(brand_id, key, value, as_of, valid_until, entered_by, scope, unit, source, for_date)
                         VALUES (:b, :k, :v, :a, :u, :e, :sc, :un, :so, :f)"""),
                 {"b": brand_id, "k": key, "v": value, "a": as_of, "u": as_of + timedelta(days=spec.valid_days), "e": entered_by,
                  "sc": spec.scope, "un": spec.unit, "so": source, "f": for_date})


def latest_plan(conn: Connection, brand_id: int) -> dict[str, Any] | None:
    row = conn.execute(text("""SELECT plan_id, verdict, body, evidence, applied, realised_incremental_profit, created_at FROM monitor.plans
                               WHERE brand_id = :b AND snapshot IS NOT NULL ORDER BY created_at DESC LIMIT 1"""), {"b": brand_id}).mappings().first()
    return dict(row) if row else None


def save_plan(conn: Connection, brand_id: int, plan: dict[str, Any], snapshot: dict[str, Any], evidence: dict[str, Any]) -> bool:
    """False when the same facts were already decided on."""
    return bool(conn.execute(text("""INSERT INTO monitor.plans(plan_id, brand_id, goal_id, verdict, body, snapshot, evidence)
                                     VALUES (:p, :b, :g, :v, CAST(:j AS jsonb), CAST(:s AS jsonb), CAST(:e AS jsonb)) ON CONFLICT (plan_id) DO NOTHING"""),
                             {"p": plan["plan_id"], "b": brand_id, "g": plan["goal"]["id"], "v": plan["verdict"],
                              "j": json.dumps(plan), "s": json.dumps(snapshot), "e": json.dumps(evidence)}).rowcount)
