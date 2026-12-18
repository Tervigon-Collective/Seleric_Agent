"""Today pace settings: daily goal and average window."""

from __future__ import annotations

import pytest

from seleric_swarm.services.bots import today_settings as T


def test_check_accepts_goal_and_days():
    assert T.check({"daily_goal_net_sales": "250000", "avg_days": "21"}) == {
        "daily_goal_net_sales": 250_000.0, "avg_days": 21,
    }


@pytest.mark.parametrize("bad", [
    {"daily_goal_net_sales": 0, "avg_days": 28},
    {"daily_goal_net_sales": -1, "avg_days": 28},
    {"daily_goal_net_sales": 300_000, "avg_days": 3},
    {"daily_goal_net_sales": 300_000, "avg_days": 100},
    {"avg_days": 28},
])
def test_check_rejects_bad(bad):
    with pytest.raises(T.SettingsError):
        T.check(bad)


def test_defaults_come_from_hot_path(tmp_path, monkeypatch):
    path = tmp_path / "hot_path.yaml"
    path.write_text("today:\n  daily_goal_net_sales: 150000\n  avg_days: 21\n", encoding="utf-8")
    monkeypatch.setenv("HOT_PATH_CONFIG", str(path))
    from seleric_swarm.services.bots import hot_config
    hot_config.load.cache_clear()
    assert T.load_defaults() == {"daily_goal_net_sales": 150_000.0, "avg_days": 21}
    hot_config.load.cache_clear()
