"""Shadow business planner API. Nothing here can change an ad.

``GET  /v1/monitoring/meters``        an agent's metrics against its goal and its own history
``GET  /v1/monitoring/plan``          latest plan and the hand-entered figures it needs
``POST /v1/monitoring/plan/inputs``   enter one of those figures, with the date it was true
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from seleric_swarm.api.mission_access import request_principal
from seleric_swarm.exploration.space import default_brand_id
from seleric_swarm.services.live_monitor.store import engine
from seleric_swarm.services.planning import meters, records, store
from seleric_swarm.services.planning.meters import IST

router = APIRouter(prefix="/v1/monitoring")


@router.get("/meters")
async def agent_meters(request: Request, level: Literal["account", "campaign", "adset", "ad"] = "account",
                       period: Literal["today", "yesterday", "last_7d", "mtd", "last_30d"] = "last_7d") -> dict[str, Any]:
    """A06's metrics against its goal and its own history: the same rows the Marketing bot reads."""
    request_principal(request)

    async def read(reader: Any, objectives: Any) -> dict[str, Any]:
        brand, inputs = await asyncio.to_thread(_plan_inputs, objectives)
        return await meters.read(reader, objectives, brand, inputs=inputs, level=level, period=period)

    return await _with_records(read)


async def _with_records(use: Callable[[Any, Any], Awaitable[dict[str, Any]]]) -> dict[str, Any]:
    reader = records.Reader()
    try:
        return await use(reader, await records.load(reader))
    except records.RecordsUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    finally:
        await reader.aclose()


def _plan_inputs(objectives: Any) -> tuple[int, dict[str, float | None]]:
    brand = int(default_brand_id())
    with engine().connect() as conn:
        return brand, store.known(store.read_inputs(conn, brand, objectives, datetime.now(IST).date()))


@router.get("/plan")
async def plan(request: Request) -> dict[str, Any]:
    """The latest shadow plan and the figures it needs. Nothing here can change an ad."""
    request_principal(request)
    return await _with_records(lambda _, objectives: asyncio.to_thread(_plan_view, objectives))


def _plan_view(objectives: Any) -> dict[str, Any]:
    brand = int(default_brand_id())
    with engine().connect() as conn:
        return {"brand_id": brand, "plan": store.latest_plan(conn, brand),
                "inputs": store.read_inputs(conn, brand, objectives, datetime.now(IST).date())}


class PlanInput(BaseModel):
    key: str
    value: float = Field(allow_inf_nan=False)
    entered_by: str = Field(min_length=2, max_length=120)
    source: str = Field(min_length=3, max_length=200)
    as_of: date | None = None
    for_date: date | None = None


@router.post("/plan/inputs")
async def add_plan_input(body: PlanInput, request: Request) -> dict[str, Any]:
    """``entered_by`` is a name from PLAN_INPUT_OWNERS. There is no login yet (B9): it is recorded, not verified."""
    request_principal(request)

    def _save(objectives: Any) -> dict[str, Any]:
        try:
            with engine().begin() as conn:
                store.add_input(conn, int(default_brand_id()), objectives, datetime.now(IST).date(), **body.model_dump())
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _plan_view(objectives)

    return await _with_records(lambda _, objectives: asyncio.to_thread(_save, objectives))
