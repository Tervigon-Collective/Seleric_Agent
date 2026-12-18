"""D-278 Reject against a real database (SELERIC_TEST_DATABASE_URL): a rejected change stays down for the IST day."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import text

from seleric_swarm.services.bots import decisions, live_state
from tests.integration.test_v3_artifacts_postgres import _engine

MIGRATION = Path(__file__).parents[2] / "migrations/032_bot_decisions.sql"
NOW = datetime(2026, 12, 8, 6, 0, tzinfo=UTC)  # 11:30 IST
NAMES = {"id=1": "TH-284-CRABDASH TOY-1DEC"}
REPORT = {"proposals": [{"entity": "TH-284-CRABDASH TOY-1DEC", "field": "daily budget", "current": 3000, "proposed": 2500, "reason": "r"}]}


@pytest.fixture
def engine(monkeypatch):
    engine = _engine()
    monkeypatch.setattr(live_state, "latest", lambda conn, brand: {live_state.CAMPAIGNS: {"rows": {}, "names": NAMES}})
    with engine.begin() as conn:
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS bots"))
        conn.exec_driver_sql(MIGRATION.read_text())
        conn.execute(text("TRUNCATE bots.decisions"))
    return engine


def _open(conn) -> list[str]:
    return [r[0] for r in conn.execute(text("SELECT decision_id FROM bots.decisions WHERE state = 'recommended'"))]


def test_a_rejected_change_is_not_reopened_by_later_briefs_that_day(engine):
    with engine.begin() as conn:
        assert decisions.recommend(conn, brand_id=20, bot_name="Campaign Execution", run_id="r1", report=REPORT, now=NOW) == 1
        did = _open(conn)[0]
        assert decisions.reject(conn, did, "asha", now=NOW + timedelta(minutes=5)) == {"decision_id": did, "state": "dropped"}
        assert decisions.reject(conn, did, "asha", now=NOW)["already"] is True
        # The next hourly brief repeats it: held for the rest of the day.
        assert decisions.recommend(conn, brand_id=20, bot_name="Campaign Execution", run_id="r2", report=REPORT, now=NOW + timedelta(hours=1)) == 0
        assert _open(conn) == []
        # Another kind of change to the same campaign is still recommended.
        raise_ = {"proposals": [{**REPORT["proposals"][0], "proposed": 3600}]}
        assert decisions.recommend(conn, brand_id=20, bot_name="Campaign Execution", run_id="r3", report=raise_, now=NOW + timedelta(hours=1)) == 1
        # Tomorrow (IST) a brief may propose the cut again.
        assert decisions.recommend(conn, brand_id=20, bot_name="Campaign Execution", run_id="r4", report=REPORT, now=NOW + timedelta(hours=19)) == 1
        events = conn.execute(text("SELECT events FROM bots.decisions WHERE decision_id = :d"), {"d": did}).scalar_one()
        assert events[-1]["rejected_by"] == "asha" and events[-1]["text"].startswith("**Rejected** by asha")


def test_a_campaign_has_one_open_recommendation_and_keeps_the_earlier_ones_in_history(engine):
    pause = {"proposals": [{"entity": "TH-284-CRABDASH TOY-1DEC", "field": "status", "action": "pause", "proposed": "PAUSED",
                            "reason": "No active ad"}]}
    with engine.begin() as conn:
        decisions.recommend(conn, brand_id=20, bot_name="Campaign Execution", run_id="r1", report=pause, now=NOW)
        decisions.recommend(conn, brand_id=20, bot_name="Campaign Execution", run_id="r2", report=REPORT, now=NOW + timedelta(hours=1))
        rows = {r["change"]: r for r in conn.execute(text("SELECT change, state, events FROM bots.decisions")).mappings()}
        assert rows["cut"]["state"] == "recommended" and rows["pause"]["state"] == "dropped"
        assert rows["pause"]["events"][0]["text"].startswith("**Recommended**")
        assert rows["pause"]["events"][-1]["text"].startswith("**Replaced** by the Campaign Execution bot")
        assert len(_open(conn)) == 1


def test_ads_switching_off_and_on_are_recorded_but_not_followed_up(engine):
    """D-280: the ads watch's delivery events stay on the campaign; only real changes get 3/24/72 h readings."""
    with engine.begin() as conn:
        decisions.taken(conn, brand_id=20, key="id=1", name="TH-284-CRABDASH TOY-1DEC", change="raise", by="asha",
                        line="**Approved**", before=3000, after=3600, now=NOW)
        decisions.taken(conn, brand_id=20, key="id=2", name="DOG JACKET", change="pause", by="Meta (Ads Manager or API)",
                        line="**Stopped delivering**: its last active ad was paused.", now=NOW, extra={"delivery": True})
        later = NOW + timedelta(hours=5)
        assert [d["campaign_key"] for d in decisions.due(conn, later)] == ["id=1"]
        # Rows recorded before the flag existed are marked by the backfill.
        conn.execute(text("""UPDATE bots.decisions SET events = jsonb_build_array((events->0) - 'delivery')
                             WHERE campaign_key = 'id=2'"""))
        assert len(decisions.due(conn, later)) == 2
        # as seleric-migrate runs it: straight to the driver, no parameters
        conn.connection.driver_connection.execute((MIGRATION.parent / "033_decision_delivery_events.sql").read_text())
        assert [d["campaign_key"] for d in decisions.due(conn, later)] == ["id=1"]
        # The 3 h reading is due only once the orders for those hours can be in (90 min later).
        assert decisions.due(conn, NOW + timedelta(hours=3, minutes=30)) == []
