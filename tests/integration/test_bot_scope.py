"""Campaign Pilot scope on the bot row (migration 036) against a real database (SELERIC_TEST_DATABASE_URL)."""

from __future__ import annotations

import contextlib
import os

import pytest

from seleric_swarm.persistence.migrate import run_migrations
from seleric_swarm.services.bots import proposals, store
from tests.integration.test_v3_artifacts_postgres import _engine


@pytest.fixture
def conn():
    engine = _engine()
    run_migrations(os.environ["SELERIC_TEST_DATABASE_URL"])
    with engine.connect() as c:
        tx = c.begin()
        yield c
        tx.rollback()  # every bot this test creates goes with it


def test_a_new_pilot_copies_its_template_scope_and_a_person_edits_it(conn, monkeypatch):
    monkeypatch.setattr(store, "engine", lambda: type("E", (), {"begin": lambda self: contextlib.nullcontext(conn)})())
    pilot = store.create_bot(conn, template="campaign_pilot", actor="test", name="Scope test pilot")
    assert proposals.pilot(pilot) == store.check_scope(store.templates()["campaign_pilot"]["pilot"])
    other = store.create_bot(conn, template="campaign_execution", actor="test", name="Scope test CE")
    assert other["scope"] == {} and proposals.pilot(other) == {}
    owned = proposals.owned_elsewhere(store.get_bot(conn, other["bot_id"]))
    assert set(pilot["scope"]["campaigns"]) <= set(owned)  # CE now leaves the piloted campaign alone

    moved = store.update_bot(conn, pilot["bot_id"], expected_version=pilot["version"], actor="asha",
                             changes={"scope": {"campaigns": {"123456": "NEW-PMF"}, "max_daily_budget": 2000}})
    assert moved["scope"] == {"campaigns": {"123456": "NEW-PMF"}, "max_daily_budget": 2000}
    assert moved["version"] == pilot["version"] + 1 and moved["updated_by"] == "asha"
    assert store.get_bot(conn, pilot["bot_id"])["scope"] == moved["scope"]
    with pytest.raises(store.BotError):
        store.update_bot(conn, pilot["bot_id"], expected_version=moved["version"], actor="asha",
                         changes={"scope": {"campaigns": {"123456": "x"}, "max_daily_budget": -5}})
