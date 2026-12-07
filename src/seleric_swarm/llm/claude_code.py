"""Claude subscription via the signed-in Claude.ai OAuth credential.

``claude auth login`` stores an OAuth access token under ``~/.claude/.credentials.json``.
Seleric uses that token against the Anthropic Messages API so tool calls are native
(the CLI print-mode JSON hack cannot drive a multi-tool bot brief).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from pydantic_ai.exceptions import ModelAPIError
from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    SystemPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import Model, ModelRequestParameters

from seleric_swarm.agent.model_health import ReplayedStreamedResponse
from seleric_swarm.llm.models_store import ModelsError

# Aliases the Claude Code CLI documents for `--model` → Messages API ids.
MODEL_ALIASES = ("sonnet", "opus", "haiku", "fable")
_MODEL_IDS = {
    "sonnet": "claude-sonnet-5-5",
    "opus": "claude-opus-4-5-20251101",
    "haiku": "claude-haiku-4-5-20251001",
    "fable": "claude-sonnet-5-5",
}
_API = "https://api.anthropic.com/v1/messages"
_KEEP_ENV = {
    "PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TERM", "TMPDIR", "TMP", "TEMP",
    "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
}


def binary() -> str:
    found = shutil.which("claude")
    if not found:
        raise ModelsError("Claude Code is not installed on this machine")
    return found


def _env() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if key in _KEEP_ENV}


def _credentials_path() -> Path:
    return Path(os.environ.get("HOME") or "/home/seleric") / ".claude" / ".credentials.json"


def _oauth_token() -> str:
    path = _credentials_path()
    try:
        body = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise ModelsError("Sign in first, in a terminal on this machine: claude auth login") from exc
    token = ((body.get("claudeAiOauth") or {}) if isinstance(body, dict) else {}).get("accessToken")
    if not isinstance(token, str) or not token.strip():
        raise ModelsError("Sign in first, in a terminal on this machine: claude auth login")
    return token.strip()


def run(model: str, prompt: str, *, system: str = "", timeout_s: float = 120) -> str:
    """One-shot text completion via Messages API (used by the subscription LLM helper)."""
    import asyncio

    async def _once() -> str:
        parts: list[Any] = []
        if system:
            parts.append(SystemPromptPart(content=system))
        parts.append(UserPromptPart(content=prompt))
        params = ModelRequestParameters(function_tools=[], allow_text_output=True)
        response = await _messages_request(model, [ModelRequest(parts=parts)], params)
        texts = [p.content for p in response.parts if isinstance(p, TextPart)]
        return "\n".join(t for t in texts if t).strip()

    try:
        return asyncio.run(_once())
    except ModelAPIError as exc:
        raise ModelsError(str(exc)) from exc


def _as_response(model_name: str, text: str, parameters: ModelRequestParameters) -> ModelResponse:
    """Test helper: parse a CLI-style tool JSON blob into a ModelResponse."""
    names = {tool.name for tool in parameters.function_tools}
    raw = text.strip()
    if raw.startswith("{") and names:
        try:
            body = json.loads(raw)
        except ValueError:
            body = None
        if isinstance(body, dict) and body.get("tool") in names:
            return ModelResponse(
                parts=[ToolCallPart(tool_name=str(body["tool"]), args=body.get("arguments") or {})],
                model_name=model_name,
            )
    return ModelResponse(parts=[TextPart(content=text)], model_name=model_name)


def status() -> dict[str, str]:
    """Confirm the CLI is signed in. The account email is not kept."""
    try:
        completed = subprocess.run(
            [binary(), "auth", "status", "--json"],
            capture_output=True, text=True, timeout=20, env=_env(), check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ModelsError("Could not ask Claude Code whether it is signed in") from exc
    try:
        body = json.loads(completed.stdout or "{}")
    except ValueError as exc:
        raise ModelsError("Claude Code did not report its sign-in") from exc
    if completed.returncode != 0 or not body.get("loggedIn"):
        raise ModelsError("Sign in first, in a terminal on this machine: claude auth login")
    # Also require the OAuth token file Seleric uses for Messages API tool calls.
    _oauth_token()
    plan = str(body.get("subscriptionType") or body.get("planTier") or "plan")
    return {"plan": plan, "method": str(body.get("authMethod") or "")}


def _api_model(alias: str) -> str:
    return _MODEL_IDS.get(alias, alias)


def _tool_schema(tool: Any) -> dict[str, Any]:
    schema = getattr(tool, "parameters_json_schema", None) or {"type": "object", "properties": {}}
    return {
        "name": tool.name,
        "description": (tool.description or "")[:8000],
        "input_schema": schema,
    }


def _args(part: ToolCallPart) -> dict[str, Any]:
    raw = part.args
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {"value": parsed}
        except ValueError:
            return {"raw": raw}
    return {}


def _anthropic_messages(messages: list[Any]) -> tuple[str, list[dict[str, Any]]]:
    """Fold pydantic-ai messages into Anthropic system + messages."""
    system_chunks: list[str] = []
    out: list[dict[str, Any]] = []

    def _flush_user(blocks: list[dict[str, Any]]) -> None:
        if blocks:
            out.append({"role": "user", "content": blocks})

    def _flush_assistant(blocks: list[dict[str, Any]]) -> None:
        if blocks:
            out.append({"role": "assistant", "content": blocks})

    for message in messages:
        if isinstance(message, ModelRequest) or getattr(message, "kind", None) == "request":
            user_blocks: list[dict[str, Any]] = []
            for part in getattr(message, "parts", []):
                if isinstance(part, SystemPromptPart) or getattr(part, "part_kind", None) == "system-prompt":
                    text = str(getattr(part, "content", "") or "").strip()
                    if text:
                        system_chunks.append(text)
                elif isinstance(part, UserPromptPart) or getattr(part, "part_kind", None) == "user-prompt":
                    text = str(getattr(part, "content", "") or "")
                    if text:
                        user_blocks.append({"type": "text", "text": text})
                elif isinstance(part, ToolReturnPart) or getattr(part, "part_kind", None) == "tool-return":
                    content = getattr(part, "content", "")
                    if not isinstance(content, str):
                        content = json.dumps(content, default=str)
                    user_blocks.append({
                        "type": "tool_result",
                        "tool_use_id": getattr(part, "tool_call_id", None) or "tool",
                        "content": content[:120_000],
                    })
                elif isinstance(part, TextPart):
                    text = str(getattr(part, "content", "") or "")
                    if text:
                        user_blocks.append({"type": "text", "text": text})
            _flush_user(user_blocks)
        else:
            asst_blocks: list[dict[str, Any]] = []
            for part in getattr(message, "parts", []):
                if isinstance(part, ToolCallPart) or getattr(part, "part_kind", None) == "tool-call":
                    asst_blocks.append({
                        "type": "tool_use",
                        "id": getattr(part, "tool_call_id", None) or getattr(part, "id", None) or "tool",
                        "name": part.tool_name,
                        "input": _args(part),
                    })
                elif isinstance(part, TextPart) or getattr(part, "part_kind", None) == "text":
                    text = str(getattr(part, "content", "") or "")
                    if text:
                        asst_blocks.append({"type": "text", "text": text})
            _flush_assistant(asst_blocks)

    # Anthropic requires alternating roles; merge consecutive same-role messages.
    merged: list[dict[str, Any]] = []
    for msg in out:
        if merged and merged[-1]["role"] == msg["role"]:
            merged[-1]["content"] = list(merged[-1]["content"]) + list(msg["content"])
        else:
            merged.append(msg)
    if merged and merged[0]["role"] != "user":
        merged.insert(0, {"role": "user", "content": [{"type": "text", "text": "(continue)"}]})
    return "\n\n".join(system_chunks), merged


async def _messages_request(model: str, messages: list[Any], parameters: ModelRequestParameters) -> ModelResponse:
    token = _oauth_token()
    system, api_messages = _anthropic_messages(messages)
    if not api_messages:
        api_messages = [{"role": "user", "content": [{"type": "text", "text": "Continue."}]}]
    tools = [_tool_schema(t) for t in parameters.function_tools]
    payload: dict[str, Any] = {
        "model": _api_model(model),
        "max_tokens": 8192,
        "messages": api_messages,
    }
    if system:
        payload["system"] = system[:200_000]
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = {"type": "auto"}

    headers = {
        "content-type": "application/json",
        "anthropic-version": "2023-06-01",
        "authorization": f"Bearer {token}",
        "anthropic-beta": "oauth-2025-04-20",
    }
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(_API, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        raise ModelAPIError(model, f"Claude Messages API transport error: {exc}") from exc

    if resp.status_code >= 400:
        detail = resp.text[:300]
        # Rate limits / auth must raise ModelAPIError so FallbackModel can try Azure.
        raise ModelAPIError(model, f"Claude Messages API {resp.status_code}: {detail}")

    try:
        body = resp.json()
    except ValueError as exc:
        raise ModelAPIError(model, "Claude Messages API returned non-JSON") from exc

    parts: list[Any] = []
    for block in body.get("content") or []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text" and block.get("text"):
            parts.append(TextPart(content=str(block["text"])))
        elif block.get("type") == "tool_use":
            parts.append(ToolCallPart(
                tool_name=str(block.get("name") or ""),
                args=block.get("input") if isinstance(block.get("input"), dict) else {},
                tool_call_id=str(block.get("id") or "tool"),
            ))
    if not parts:
        parts = [TextPart(content="")]
    return ModelResponse(parts=parts, model_name=model)


class ClaudeCodeModel(Model):
    """pydantic-ai model that uses the Claude.ai OAuth token on the Messages API."""

    def __init__(self, model_name: str) -> None:
        self._model_name = model_name
        super().__init__()

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def system(self) -> str:
        return "claude-code"

    async def request(
        self, messages: list[Any], model_settings: Any, model_request_parameters: ModelRequestParameters
    ) -> ModelResponse:
        try:
            return await _messages_request(self._model_name, messages, model_request_parameters)
        except ModelsError as exc:
            raise ModelAPIError(self._model_name, str(exc)) from exc

    @asynccontextmanager
    async def request_stream(
        self, messages: list[Any], model_settings: Any, model_request_parameters: ModelRequestParameters, run_context: Any = None
    ) -> AsyncIterator[Any]:
        response = await self.request(messages, model_settings, model_request_parameters)
        yield ReplayedStreamedResponse(model_request_parameters=model_request_parameters, response=response)
