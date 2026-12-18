"""Short-lived proof that a voice worker may act as the person who joined the room.

The browser never sees the signing key. The grant rides in the room metadata the
worker already reads, and it is not an admin session and not the shared API key.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from hmac import compare_digest

from seleric_swarm.conversations.contracts import Principal, PrincipalAuthMethod


def grant_secret() -> str:
    try:
        from seleric_swarm.config.settings import get_settings

        return (get_settings().livekit_api_secret or "").strip()
    except Exception:
        return ""


def mint_voice_grant(
    *,
    secret: str,
    workspace_id: str,
    user_id: str,
    thread_id: str,
    ttl_s: int,
) -> str:
    exp = int(time.time()) + max(1, int(ttl_s))
    body = f"{workspace_id}\n{user_id}\n{thread_id}\n{exp}".encode()
    sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    token = base64.urlsafe_b64encode(body).decode().rstrip("=")
    return f"{token}.{sig}"


def _allows(path: str, method: str, thread_id: str) -> bool:
    """Conversation calls the worker makes for this room's thread. Nothing else."""
    normalized = path.rstrip("/") or "/"
    verb = method.upper()
    prefix = f"/v1/threads/{thread_id}"
    if normalized == prefix or normalized.startswith(prefix + "/"):
        return verb in {"GET", "POST"}
    if normalized == "/v1/memories" and verb == "GET":
        return True
    parts = normalized.split("/")
    if len(parts) >= 5 and parts[1] == "v1" and parts[2] == "runs" and parts[3]:
        tail = "/".join(parts[4:])
        if tail == "cancel" and verb == "POST":
            return True
        if tail == "events/stream" and verb == "GET":
            return True
    return False


def principal_from_grant(
    token: str,
    *,
    secret: str,
    path: str,
    method: str,
    now: float | None = None,
) -> Principal | None:
    if not secret or not token or "." not in token:
        return None
    raw, sig = token.rsplit(".", 1)
    try:
        pad = "=" * (-len(raw) % 4)
        body = base64.urlsafe_b64decode(raw + pad)
        expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        if not compare_digest(expected, sig):
            return None
        workspace_id, user_id, thread_id, exp_s = body.decode().split("\n")
        exp = int(exp_s)
    except (ValueError, UnicodeDecodeError):
        return None
    if not (workspace_id.strip() and user_id.strip() and thread_id.strip()):
        return None
    if int(now if now is not None else time.time()) >= exp:
        return None
    if not _allows(path, method, thread_id.strip()):
        return None
    user_id = user_id.strip()
    return Principal(
        principal_id=user_id,
        workspace_id=workspace_id.strip(),
        user_id=user_id,
        authenticated=True,
        auth_method=PrincipalAuthMethod.VOICE,
        roles=set(),
    )
