"""D-281 meter settings against a real database (SELERIC_TEST_DATABASE_URL): versioned, validated, conflict-safe."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import text

from seleric_swarm.services.bots import peer_meter
from tests.integration.test_v3_artifacts_postgres import _engine

MIGRATIONS = Path(__file__).parents[2] / "migrations"


@pytest.fixture
def engine():
    engine = _engine()
    with engine.begin() as conn:
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS bots"))
        conn.exec_driver_sql((MIGRATIONS / "034_bot_settings.sql").read_text())
        conn.execute(text("TRUNCATE bots.settings"))
    return engine


def test_settings_start_at_the_defaults_and_save_with_a_version(engine):
    with engine.begin() as conn:
        assert peer_meter.settings(conn) == (peer_meter.DEFAULTS, 0)
        value, version = peer_meter.save(conn, {"days": 21, "bad_below": -0.3, "good_at": 0.1, "min_spend": 500}, 0, "asha")
        assert version == 1 and peer_meter.settings(conn) == (value, 1)
        with pytest.raises(peer_meter.Conflict):  # someone else saved since this page read version 0
            peer_meter.save(conn, {"days": 7, "bad_below": -0.5, "good_at": 0, "min_spend": 0}, 0, "ravi")
        with pytest.raises(peer_meter.SettingsError):
            peer_meter.save(conn, {"days": 90, "bad_below": -0.5, "good_at": 0, "min_spend": 0}, 1, "ravi")
        assert peer_meter.save(conn, {"days": 7, "bad_below": -0.5, "good_at": 0, "min_spend": 0}, 1, "ravi")[1] == 2
        # a row saved in the D-281 shape (low/high) reads as today's defaults for the missing lines
        conn.execute(text("UPDATE bots.settings SET value = '{\"days\": 10, \"low\": 0.3, \"high\": 0.6, \"min_spend\": 0}'"))
        assert peer_meter.settings(conn)[0] == {"days": 10, "bad_below": -0.5, "good_at": 0.0, "min_spend": 0}
