"""Plain-language narration of a finding's change (opened, reopened, severity changed, resolved).

Called only on a state change, never on a steady tick. Rule text only: analysis of open/reopened
findings goes through the Marketing bot signal path (finding_handoff), not a side LLM call.
"""

from __future__ import annotations

from typing import Any

PROMPT_ID = "live_monitor.narrate"
PROMPT_VERSION = "2"


def fallback(change: str, title: str, summary: str, path: list[str]) -> str:
    where = " › ".join(path) if path else "Account"
    if change == "resolved":
        return f"Resolved: {title} on {where}."
    return f"{where}: {summary}"


async def narrate(llm: Any, model: str, change: str, finding: dict[str, Any], guardrails: dict[str, Any]) -> tuple[str, str]:
    """(text, source) where source is always \"rule\" (LLM path removed: central-agent gaps)."""
    del llm, model, guardrails  # signature kept for the runner call site
    d = finding["diagnosis"]
    return fallback(change, finding["title"], finding["summary"], list(d.get("entity", {}).get("path") or [])), "rule"
