"""Evidence retention against a real database (SELERIC_TEST_DATABASE_URL): only old evidence goes, nothing else."""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import text
from test_v3_artifacts_postgres import (
    _engine,  # same skip-unless-configured engine (prepend import mode)
)

from seleric_swarm.persistence import retention


def test_only_evidence_older_than_the_window_is_deleted():
    engine = _engine()
    tag = uuid4().hex[:8]
    rows = [(f"{tag}-old-ev", "evidence", 40), (f"{tag}-new-ev", "evidence", 5), (f"{tag}-old-turn", "turn_record", 40),
            (f"{tag}-old-chart", "chart_spec", 40)]
    with engine.begin() as conn:
        for rid, kind, age in rows:
            conn.execute(text("INSERT INTO v3_artifacts (id, workspace_id, artifact_type, mission_id, thread_id, body, created_at) "
                              "VALUES (:id, 'w', :k, :m, 't', '{}', now() - make_interval(days => :a))"),
                         {"id": rid, "k": kind, "m": f"m-{tag}", "a": age})
    deleted = retention.prune(engine, 30)
    with engine.connect() as conn:
        left = set(conn.execute(text("SELECT id FROM v3_artifacts WHERE id LIKE :p"), {"p": f"{tag}-%"}).scalars())
    assert left == {f"{tag}-new-ev", f"{tag}-old-turn", f"{tag}-old-chart"}
    assert deleted["v3_artifacts"] >= 1 and "evidence_artifacts" in deleted
    assert retention.prune(engine, 0) == {}  # 0 turns it off
