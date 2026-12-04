"""Agent-built PDF/xlsx must become downloadable chat attachments, not just prose claims."""

from __future__ import annotations

import base64
from pathlib import Path

from seleric_swarm.api import conversations as conversations_api
from seleric_swarm.conversations.blobs import LocalBlobStore
from seleric_swarm.conversations.contracts import (
    AttachmentStatus,
    MessagePartType,
    Thread,
)
from seleric_swarm.conversations.memory import build_in_memory_repositories


class _Runtime:
    def __init__(self, blob_store: LocalBlobStore) -> None:
        self.blob_store = blob_store


def test_materialize_agent_files_creates_ready_attachment_and_file_part(tmp_path: Path) -> None:
    repos = build_in_memory_repositories()
    thread = repos.threads.create(
        Thread(workspace_id="w1", owner_user_id="u1", title="t")
    )
    pdf = b"%PDF-1.4 agent-built"
    raw = {
        "attachments": [
            {
                "name": "brief.pdf",
                "mime": "application/pdf",
                "content_b64": base64.b64encode(pdf).decode("ascii"),
            }
        ]
    }
    store = LocalBlobStore(tmp_path / "blobs", max_size_bytes=1024 * 1024)
    parts = conversations_api._materialize_agent_files(
        _Runtime(store),
        repos,
        thread=thread,
        message_id="message_assistant_1",
        raw=raw,
    )
    assert len(parts) == 1
    assert parts[0].type is MessagePartType.FILE
    att_id = parts[0].content["attachment_id"]
    att = repos.attachments.get(att_id, thread.workspace_id, thread.owner_user_id)
    assert att is not None
    assert att.status is AttachmentStatus.READY
    assert att.filename == "brief.pdf"
    assert att.message_id == "message_assistant_1"
    assert store.get(att_id).read() == pdf


def test_materialize_skips_metadata_only_attachments(tmp_path: Path) -> None:
    repos = build_in_memory_repositories()
    thread = repos.threads.create(
        Thread(workspace_id="w1", owner_user_id="u1", title="t")
    )
    store = LocalBlobStore(tmp_path / "blobs", max_size_bytes=1024 * 1024)
    parts = conversations_api._materialize_agent_files(
        _Runtime(store),
        repos,
        thread=thread,
        message_id="message_assistant_1",
        raw={"attachments": [{"name": "brief.pdf", "mime": "application/pdf", "size_bytes": 10}]},
    )
    assert parts == []
