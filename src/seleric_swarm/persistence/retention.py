"""Raw evidence retention: the fetched rows behind answers are kept ``ARTIFACT_RETENTION_DAYS`` (owner 2026-12-17: 30).

Evidence is the bulk of the store (v3_artifacts 3.4 GB, up to ~1M evidence rows a week; ``evidence_artifacts`` holds a
second, write-only copy). Old evidence only backs citations of old answers; answers, findings, charts, forecasts and turn
records stay. Runs once a day in the recovery worker (one process, so one deleter). ``0`` turns it off.
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Any

from sqlalchemy import create_engine, text

_log = logging.getLogger("seleric.persistence.retention")

DAYS = int(os.getenv("ARTIFACT_RETENTION_DAYS", "30"))
EVERY_S = 24 * 3600

STATEMENTS = (
    ("v3_artifacts",
     "DELETE FROM v3_artifacts WHERE artifact_type = 'evidence' AND created_at < now() - make_interval(days => :days)"),
    ("evidence_artifacts",
     "DELETE FROM evidence_artifacts WHERE retrieved_at < now() - make_interval(days => :days)"),
)


def prune(engine: Any, days: int = DAYS) -> dict[str, int]:
    """Delete evidence older than ``days``; rows deleted per table. Each table in its own transaction."""
    if days <= 0:
        return {}
    out: dict[str, int] = {}
    for table, sql in STATEMENTS:
        with engine.begin() as conn:
            out[table] = int(conn.execute(text(sql), {"days": days}).rowcount or 0)
    return out


def run_daily(database_url: str, stop: threading.Event, days: int = DAYS) -> threading.Thread | None:
    """Prune now and then every 24 h until ``stop`` is set (best effort: a failure waits for the next day)."""
    if days <= 0 or not database_url:
        return None

    def loop() -> None:
        engine = create_engine(database_url, pool_pre_ping=True)
        while not stop.is_set():
            try:
                _log.info("artifact_retention days=%d deleted=%s", days, prune(engine, days))
            except Exception:
                _log.warning("artifact_retention_failed", exc_info=True)
            stop.wait(EVERY_S)

    thread = threading.Thread(target=loop, name="artifact-retention", daemon=True)
    thread.start()
    return thread
