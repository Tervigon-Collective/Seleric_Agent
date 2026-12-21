"""Today so far for the Today tab: live figures against today's forecast, and the exact chain behind the gap."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from seleric_swarm.api.mission_access import request_principal
from seleric_swarm.causal import today

router = APIRouter(dependencies=[Depends(request_principal)])  # brand sales and profit: signed-in only


@router.get("/v1/causal/today")
async def causal_today() -> dict[str, Any]:
    """Today only: today's figures against today's forecast, the exact chain behind the gap, and today's sources."""
    try:
        return await today.snapshot()
    except (LookupError, FileNotFoundError, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
