"""The Marketing bot's reading of A06's meters: one read-only tool, and the table its report shows."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from pydantic_ai import RunContext

from seleric_swarm.agent.dependencies import SelericDeps
from seleric_swarm.agent.output import ToolResult
from seleric_swarm.services.bots import eda
from seleric_swarm.services.live_monitor.store import engine
from seleric_swarm.services.planning import meters, records, store

KEEP = ("id", "label", "unit", "value", "normal", "reason", "matures_on")


def _bad(m: dict[str, Any]) -> bool:
    return {m["vs_goal"]["band"], m["vs_normal"]["band"]} & {"Bad", "Critical"} != set()


def compact(view: dict[str, Any]) -> dict[str, Any]:
    """What the model and the report need: value, and the band against the goal and against history. Below the account
    only the metrics in trouble are listed, or twenty campaigns would fill the context."""
    return {"level": view["level"], "period": view["period"], "records_version": view["records_version"], "evidence": view["evidence"],
            "share_of_goal": view["share"], "worst_campaigns": view["worst_campaigns"],
            "entities": [{"id": e["id"], "name": e["name"], "composites": e["composites"],
                          "meters": [{k: m[k] for k in KEEP} | {"vs_goal": m["vs_goal"]["band"], "vs_normal": m["vs_normal"]["band"]}
                                     for m in e["meters"] if view["level"] == "account" or _bad(m)]} for e in view["entities"]]}


def build(bot: dict[str, Any], seen: list[dict[str, Any]]) -> list[Any]:
    """The run's ``a06_meters`` tool, for a bot that reads Meta ads. Account readings land in ``seen`` for the report."""
    if eda.TOOL not in bot["run_tools"]:
        return []

    async def a06_meters(ctx: RunContext[SelericDeps], level: str = "account", period: str = "last_7d") -> ToolResult:
        """Meta ads metrics, computed in code, each against its goal and against its own history. Read this first.
        ``level``: account, campaign, adset or ad. ``period``: today, yesterday, last_7d, mtd or last_30d.
        A missing band means there is no target or too little data (see ``reason``): never call it healthy."""
        if level not in meters.LEVELS or period not in meters.PERIODS:
            return ToolResult(success=False, error_code="bad_request", summary=f"level is one of {meters.LEVELS}, period one of {meters.PERIODS}")
        reader = records.Reader()
        try:
            objectives = await records.load(reader)
            with engine().connect() as conn:
                inputs = store.known(store.read_inputs(conn, int(bot["brand_id"]), objectives, datetime.now(meters.IST).date()))
            out = compact(await meters.read(reader, objectives, int(bot["brand_id"]), inputs=inputs, level=level, period=period))
        except Exception as exc:
            return ToolResult(success=False, error_code="unavailable", summary=str(exc)[:300])
        finally:
            await reader.aclose()
        if level == "account":
            seen.append(out)
        return ToolResult(success=True, summary=json.dumps(out, default=str))

    a06_meters.quotable = True  # type: ignore[attr-defined]  # its figures are evidence the answer may quote
    return [a06_meters]

