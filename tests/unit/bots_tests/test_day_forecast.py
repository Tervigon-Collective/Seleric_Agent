"""Shared day forecast helpers (no live Chronos / MCP)."""

from datetime import date, datetime, timezone

from seleric_swarm.services.bots import day_forecast


def test_public_and_tool_fc_use_p50():
    row = {
        "brand_id": "20",
        "day": date(2026, 12, 9),
        "p50": 80_000.0,
        "p10": 50_000.0,
        "p90": 1_10_000.0,
        "return_rate": 0.10,
        "estimated_returns": 80_000.0 / 0.9 - 80_000.0,
        "sales_before_returns": 80_000.0 / 0.9,
        "margin": 0.55,
        "engine": "chronos-2",
        "model_id": "chronos-2",
        "source": "forecast_metrics",
        "computed_at": datetime.now(timezone.utc),
        "payload": {},
    }
    pub = day_forecast.public(row)
    assert pub["p50"] == pub["forecast"] == pub["net_sales"] == 80_000.0
    assert pub["gross_sales"] == pub["sales_before_returns"] == 80_000.0 / 0.9
    assert pub["downside"] == 50_000.0 and pub["strong"] == 1_10_000.0
    assert pub["fresh"] is True and pub["ttl_s"] == day_forecast.TTL_S
    assert abs(pub["estimated_returns"] - (80_000.0 / 0.9 - 80_000.0)) < 1e-6

    fc = day_forecast.as_tool_fc(row)
    assert fc["p50"] == fc["net"] == 80_000.0
    assert abs(fc["sales_before_returns"] - 80_000.0 / 0.9) < 1e-6
    assert abs(fc["estimated_returns"] - (80_000.0 / 0.9 - 80_000.0)) < 1e-6
    assert fc["source"] == "forecast_metrics"

    basis = day_forecast.meter_basis(row)
    assert basis and basis["margin"] == 0.55 and basis["return_rate"] == 0.10 and basis["brand_id"] == 20


def test_is_fresh_respects_ttl():
    old = {
        "computed_at": datetime(2020, 1, 1, tzinfo=timezone.utc),
        "p50": 1.0,
        "brand_id": "20",
        "day": date(2026, 12, 9),
    }
    assert day_forecast.is_fresh(old) is False
    assert day_forecast.is_fresh(None) is False
