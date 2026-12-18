"""serve.live_orders.as_of comes back as a naive UTC string; a fresh reading must not look stale."""

from datetime import datetime, timedelta, timezone

from seleric_swarm.services.bots import hot_attribution


def _as_of(minutes_ago: int, monkeypatch) -> dict:
    ts = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%d %H:%M:%S.%f")
    monkeypatch.setattr(hot_attribution, "ch_json_rows", lambda sql: [{"as_of": ts, "orders": 1, "live_rows": 1}])
    return hot_attribution.query_today("20")


def test_fresh_utc_as_of_is_not_stale(monkeypatch):
    assert _as_of(1, monkeypatch)["stale"] is False


def test_old_utc_as_of_is_stale(monkeypatch):
    assert _as_of(10, monkeypatch)["stale"] is True


def test_parse_window_presets_and_custom():
    assert hot_attribution.parse_window("today") is None
    lo, hi = hot_attribution.parse_window("30m")
    assert abs((hi - lo).total_seconds() - 1800) < 2
    lo, hi = hot_attribution.parse_window(
        since="2026-12-15T10:00:00+05:30", until="2026-12-15T11:00:00+05:30",
    )
    assert abs((hi - lo).total_seconds() - 3600) < 1
    try:
        hot_attribution.parse_window("99m")
        raise AssertionError("expected ValueError")
    except ValueError:
        pass
