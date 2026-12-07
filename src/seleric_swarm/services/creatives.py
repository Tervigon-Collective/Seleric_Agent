"""D-267: an image or video uploaded in a chat becomes a Meta ad creative.

The file sits in the attachment blob store (virus-scanned). A proposal names it by its blob key only; the model never
sees a link. When a person approves, ``signed_url`` makes a short-lived public link on agent.seleric.com that the
Seleric MCP (image upload) and Meta's servers (video upload) fetch. ``verify`` guards that public route.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import time
import uuid
from typing import Any

from sqlalchemy import text

LINK_TTL_S = 3600  # long enough for Meta to fetch a large video, short enough that a leaked link soon dies
KEY_RE = re.compile(r"^(creative|attachment)_[0-9a-zA-Z_-]{6,64}$")
UPLOAD_TOOLS = {"meta_assets_upload_image": "image/", "meta_assets_upload_video": "video/"}


UPLOADS = "[Uploaded creative files in this chat"  # starts the line describe() adds to a turn


class CreativeError(ValueError):
    pass


def _secret() -> bytes:
    secret = os.getenv("CREATIVE_LINK_SECRET", "")
    if len(secret) < 32:
        raise CreativeError("CREATIVE_LINK_SECRET (32+ characters) is not set; creative links are off")
    return secret.encode()


def _sig(key: str, exp: int) -> str:
    return hmac.new(_secret(), f"{key}:{exp}".encode(), hashlib.sha256).hexdigest()


def new_key() -> str:
    return f"creative_{uuid.uuid4().hex}"


def signed_url(key: str, now: float | None = None) -> str:
    if not KEY_RE.match(key):
        raise CreativeError(f"not a creative id: {key}")
    exp = int((now or time.time()) + LINK_TTL_S)
    base = os.getenv("CREATIVE_PUBLIC_BASE_URL", "https://agent.seleric.com").rstrip("/")
    return f"{base}/public/creatives/{exp}/{_sig(key, exp)}/{key}"


def verify(key: str, exp: int, sig: str, now: float | None = None) -> bool:
    if not KEY_RE.match(key) or exp < (now or time.time()):
        return False
    try:
        return hmac.compare_digest(_sig(key, exp), sig)
    except CreativeError:
        return False


def remember(conn: Any, key: str, bot_id: str, filename: str, content_type: str, size_bytes: int, sha256: str,
             uploaded_by: str) -> None:
    conn.execute(text("""INSERT INTO bots.creatives(key, bot_id, filename, content_type, size_bytes, sha256, uploaded_by)
                         VALUES (:k, :b, :f, :c, :s, :h, :u)"""),
                 {"k": key, "b": bot_id, "f": filename, "c": content_type, "s": size_bytes, "h": sha256, "u": uploaded_by})


def lookup(conn: Any, key: str, *, bot_id: str | None = None, thread_id: str | None = None) -> dict[str, Any] | None:
    """A clean, stored upload this bot chat (``bot_id``) or main-chat thread (``thread_id``) may use."""
    if bot_id:
        row = conn.execute(text("SELECT filename, content_type, size_bytes FROM bots.creatives WHERE key = :k AND bot_id = :b"),
                           {"k": key, "b": bot_id}).mappings().first()
        if row:
            return dict(row)
    if thread_id:
        row = conn.execute(text("""SELECT filename, content_type, size_bytes FROM attachments
                                   WHERE id = :k AND thread_id = :t AND status = 'READY'"""),
                           {"k": key, "t": thread_id}).mappings().first()
        if row:
            return dict(row)
    return None


def recent(conn: Any, bot_id: str, days: int = 7, limit: int = 10) -> list[dict[str, Any]]:
    """This bot chat's uploads the model may still use (newest first)."""
    rows = conn.execute(text("""SELECT key, filename, content_type FROM bots.creatives
                                WHERE bot_id = :b AND created_at > NOW() - make_interval(days => :d)
                                ORDER BY created_at DESC LIMIT :n"""), {"b": bot_id, "d": days, "n": limit}).mappings().all()
    return [dict(r) for r in rows]


def any_stored(conn: Any, key: str) -> dict[str, Any] | None:
    """For the public route: the file behind a signed key, from either chat."""
    row = conn.execute(text("""SELECT filename, content_type, size_bytes FROM bots.creatives WHERE key = :k
                               UNION ALL
                               SELECT filename, content_type, size_bytes FROM attachments WHERE id = :k AND status = 'READY'
                               LIMIT 1"""), {"k": key}).mappings().first()
    return dict(row) if row else None


def check_call(conn: Any, tool: str, args: dict[str, Any], *, bot_id: str | None, thread_id: str | None) -> dict[str, Any]:
    """An upload step must name an uploaded file of the right kind; ``file_url`` from the model is never accepted."""
    key = str(args.get("creative") or "")
    found = lookup(conn, key, bot_id=bot_id, thread_id=thread_id) if KEY_RE.match(key) else None
    if found is None:
        raise CreativeError(f"{tool}: 'creative' must be the id of a file uploaded in this chat (got {key or 'nothing'})")
    if not str(found["content_type"]).startswith(UPLOAD_TOOLS[tool]):
        raise CreativeError(f"{tool}: {found['filename']} is {found['content_type']}, not {UPLOAD_TOOLS[tool]}*")
    return found


def describe(files: list[dict[str, Any]]) -> str:
    """The line added to a chat turn so the model knows which uploaded files it can use as creatives."""
    usable = [f for f in files if str(f["content_type"]).startswith(("image/", "video/"))]
    if not usable:
        return ""
    names = "; ".join(f"{f['key']} ({f['content_type']}, {f['filename']})" for f in usable)
    return (f"\n\n{UPLOADS} — pass the id as 'creative' to meta_assets_upload_image / "
            f"meta_assets_upload_video inside propose_ad_change: {names}]")
