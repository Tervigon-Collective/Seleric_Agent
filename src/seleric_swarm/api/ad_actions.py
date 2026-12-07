"""Shared by the routes that run Meta ad actions (alert actions, bot proposals): one MCP client per request,
and an action's refusal turned into its HTTP status."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from seleric_swarm.services.live_monitor.actions import ActionError
from seleric_swarm.services.live_monitor.mcp import McpClient


async def with_mcp_client(fn: Any) -> Any:
    """Runs ``fn(client)``; client is None when the MCP is not configured (link actions still work)."""
    try:
        client = McpClient()
    except RuntimeError:
        client = None
    try:
        return await fn(client)
    except ActionError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    finally:
        if client is not None:
            await client.aclose()
