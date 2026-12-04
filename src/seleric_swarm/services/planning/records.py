"""Goals, agent objectives and planning policy, and the read-only client planning uses.

Agent Core owns the records (``catalogue_src/objectives.yaml``). This module only reads and validates them.
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Any, Literal, Protocol

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from seleric_swarm.protocols.mcp.servers.seleric_remote import SelericMCPTransport

# Everything planning may call. Nothing here changes an ad, a record or a setting.
READ_TOOLS = frozenset({"metrics_query", "catalogue_get_objectives", "meta_insights_live"})
ROW_LIMIT = 10_000
APPROVALS = ("start", "deadline", "measurement_window", "channel_scope", "accounting_basis")


class RecordsUnavailable(RuntimeError):
    """Agent Core does not serve the goal records (yet): nothing can be planned against them."""


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Goal(_Record):
    active: bool
    label: str
    period_days: int
    net_sales: float  # per day, like min_profit
    min_profit: float
    min_margin: float
    min_cash: float
    final_window_days: int
    marketplace_channels: list[str]
    approval: dict[str, Any]
    levers: dict[str, dict[str, Any]]


class InputSpec(_Record):
    label: str
    unit: str
    owner: str
    scope: str
    valid_days: int
    min: float
    dated: bool = False
    help: str | None = None


class Provider(_Record):
    write_scope: str
    max_raise_pct: float
    max_daily_budget: float
    verified_on: date
    valid_days: int


class Policy(_Record):
    test_days: int
    economics_days: int
    forecast_history_days: int
    return_lag_days: int
    safety_stock_days: int
    max_owners: int
    max_changes: int
    cooldown_hours: int
    prior_orders: float
    adverse_percentile: float
    min_sku_share: float
    raise_options: list[str]
    lower_options: list[str]
    provider: Provider


class Source(_Record):
    metrics: list[str]
    where: dict[str, str]
    levels: list[str]
    hourly: bool = False


class Metric(_Record):
    label: str
    unit: str
    lever: str
    owner: str
    control: Literal["controllable", "observable"]
    frequency: str
    date_basis: str
    freshness_days: int
    maturity_days: int
    min_sample: float
    version: int
    status: str
    better: Literal["higher", "lower"] | None = None
    denominator: str | None = None
    scale: float = 1
    top: list[list[str]] = []
    bottom: list[list[str]] = []
    compute: str | None = None
    missing: str | None = None


class Composite(_Record):
    label: str
    on_missing: Literal["null", "reweight"]
    inputs: list[dict[str, Any]]


class Agent(_Record):
    node_id: str
    node_type: str
    name: str
    parent: str
    parent_chain: list[str]
    objective: str
    objective_function: str
    owner: str
    share: dict[str, str]
    dependencies: list[str]
    hard_constraints: list[str]
    decision_space: list[str]
    authority: str
    escalation: list[str]
    reviewer: str | None
    reviewed_at: date | None
    version: int
    history_days: int
    activity: str  # zero over a period = nothing to score
    exclude: list[tuple[date, date]]
    sources: dict[str, Source]
    metrics: dict[str, Metric]
    composites: dict[str, Composite]

    @model_validator(mode="before")
    @classmethod
    def _defaults(cls, data: dict[str, Any]) -> dict[str, Any]:
        data = dict(data)
        defaults = data.pop("metric_defaults", {})
        return {**data, "metrics": {k: {**defaults, **m} for k, m in data["metrics"].items()}}


class Objectives(_Record):
    version: str
    goals: dict[str, Goal]
    inputs: dict[str, InputSpec]
    policy: Policy
    agents: dict[str, Agent]

    @property
    def active_goal(self) -> tuple[str, Goal]:
        return next((k, g) for k, g in self.goals.items() if g.active)


class Transport(Protocol):
    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]: ...


class Reader:
    """Calls the tools in ``READ_TOOLS`` and refuses every other one, whatever the server would allow."""

    def __init__(self, transport: Transport | None = None) -> None:
        if transport is None:
            url, token = os.getenv("SELERIC_MCP_URL", ""), os.getenv("SELERIC_MCP_TOKEN", "")
            if not url or not token:
                raise RuntimeError("SELERIC_MCP_URL and SELERIC_MCP_TOKEN are required")
            transport = SelericMCPTransport(url=url, token=token, timeout_s=60.0)
        self._transport = transport
        self.evidence: list[str] = []  # ids of the queries behind the figures

    async def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool not in READ_TOOLS:
            raise PermissionError(f"planning may not call {tool}")
        out = await self._transport.call_tool(tool, arguments)
        if not isinstance(out, dict) or out.get("success") is False or out.get("error"):
            raise RuntimeError(f"{tool}: {str(out)[:300]}")
        self.evidence += [str(out[k]) for k in ("query_id", "operation_id") if out.get(k)]
        return out

    async def rows(self, brand_id: int, metrics: list[str], start: date, end: date, *, by: tuple[str, ...] = (),
                   where: dict[str, Any] | None = None, granularity: str | None = None) -> list[dict[str, Any]]:
        filters = [{"dimension": "brand_id", "operator": "equals", "values": [str(brand_id)]}]
        filters += [{"dimension": k, "operator": "equals", "values": v if isinstance(v, list) else [v]} for k, v in (where or {}).items()]
        args: dict[str, Any] = {"measures": metrics, "filters": filters, "limit": ROW_LIMIT,
                                "time_range": {"start": start.isoformat(), "end": end.isoformat()}}
        if by:
            args["dimensions"] = list(by)
        if granularity:
            args["granularity"] = granularity
        env = await self.call("metrics_query", args)
        parts = env.get("parts") or [env]  # metrics from different views come back as separate parts
        if any(p.get("error") or p.get("rows") is None for p in parts):
            raise RuntimeError(f"metrics_query {metrics}: {str(parts)[:300]}")
        if any(len(p["rows"]) >= ROW_LIMIT for p in parts):
            raise RuntimeError(f"metrics_query {metrics}: more than {ROW_LIMIT} rows, so the totals would be short")
        return [r for p in parts for r in p["rows"]]

    async def aclose(self) -> None:
        close = getattr(self._transport, "aclose", None)
        if close:
            await close()


async def load(reader: Reader) -> Objectives:
    """The records Agent Core serves. ``PLANNING_OBJECTIVES_FILE`` reads an unreleased copy instead (local runs only)."""
    path = os.getenv("PLANNING_OBJECTIVES_FILE")
    if path:
        return Objectives.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))
    try:
        raw = await reader.call("catalogue_get_objectives", {})
    except RuntimeError as exc:
        raise RecordsUnavailable("Agent Core does not serve the goal records yet") from exc
    return Objectives.model_validate(raw)
