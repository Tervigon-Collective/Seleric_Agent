"""Hot refresher: campaign grade math and refresh_brand write path with fake MCP."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from seleric_swarm.services.bots import hot_refresher, hot_store, peer_meter


def test_grade_live_bands() -> None:
    cfg = {"min_spend": 1000.0, "bad_below": -0.5, "good_at": 0.0}
    spend = {
        "1": {"campaign_id": "1", "name": "Good", "spend": 1000},
        "2": {"campaign_id": "2", "name": "Bad", "spend": 1000},
        "3": {"campaign_id": "3", "name": "Tiny", "spend": 100},
    }
    # margin 0.5, rate 0 → profit = 0.5 * sales - spend
    sales = {
        "1": {"lt_campaign_id": "1", "lt_campaign_name": "Good", "net_sales": 5000},  # profit 1500 → good
        "2": {"lt_campaign_id": "2", "lt_campaign_name": "Bad", "net_sales": 500},    # profit -750 → bad
        "3": {"lt_campaign_id": "3", "lt_campaign_name": "Tiny", "net_sales": 500},
    }
    rows = hot_refresher._grade_live(
        spend_by_campaign=spend, sales_by_campaign=sales, margin=0.5, rate=0.0, cfg=cfg,
    )
    by_id = {r["id"]: r for r in rows}
    assert by_id["1"]["band"] == "good"
    assert by_id["2"]["band"] == "bad"
    assert by_id["3"]["band"] is None and by_id["3"]["reason"] == "low_spend"


class _FakeMcp:
    def __init__(self, responses: dict[str, Any]) -> None:
        self.responses = responses

    async def raw(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        key = tool
        if tool == "live_attribution_breakdown":
            dims = (args.get("dimensions") or ["lt_channel"])[0]
            key = f"{tool}:{dims}"
        if key not in self.responses:
            return {"success": False, "error": {"code": "MISSING", "message": key}}
        body = self.responses[key]
        if isinstance(body, Exception):
            raise body
        return {"success": True, "operation": tool, **body}

    async def aclose(self) -> None:
        return None


@pytest.mark.asyncio
async def test_refresh_brand_writes_sqlite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOT_SQLITE_DIR", str(tmp_path))
    day = date.today().isoformat()
    client = _FakeMcp({
        "live_attribution_today": {
            "day": day, "net_sales": 82000, "gross": 90000, "orders": 40, "new_customers": 12,
            "as_of": f"{day}T10:00:00+05:30", "data_source": "live", "avg_confidence": 0.9,
            "stale": False,
        },
        "live_attribution_breakdown:lt_channel": {
            "rows": [{"lt_channel": "meta", "net_sales": 50000, "orders": 20, "as_of": f"{day}T10:00:00Z"}],
        },
        "live_attribution_breakdown:lt_campaign_id": {
            "rows": [{"lt_campaign_id": "111", "lt_campaign_name": "TH-1", "net_sales": 40000,
                      "orders": 15, "as_of": f"{day}T10:00:00Z"}],
        },
        "live_attribution_bars": {
            "rows": [{"day": day, "net_sales": 82000, "orders": 40, "as_of": f"{day}T10:00:00Z"}],
        },
        "meta_insights_live": {
            "as_of": f"{day}T10:05:00Z",
            "data": [{"spend": "1000", "impressions": "10", "clicks": "2",
                      "campaign_id": "111", "campaign_name": "TH-1"}],
        },
    })

    # Skip Postgres day_forecast / metrics_query noise
    class _FakeConn:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def execute(self, *a, **k):
            class R:
                def mappings(self):
                    return self
                def first(self):
                    return None
            return R()

    class _FakeBegin:
        def __enter__(self):
            return _FakeConn()
        def __exit__(self, *a):
            return False

    class _FakeEngine:
        def begin(self):
            return _FakeBegin()

    monkeypatch.setattr(hot_refresher.store, "engine", lambda: _FakeEngine())

    # First meta call = account, second = campaigns — fake returns same shape for both
    result = await hot_refresher.refresh_brand(
        client,
        {"brand_id": "20", "meta_account_id": "act_1", "enabled": True},
        {"bar_days": 7, "retention_days": 30, "meter": peer_meter.DEFAULTS, "stale_after_s": 300},
    )
    assert result["brand_id"] == "20"
    assert (tmp_path / "20.sqlite").is_file()
    hot = hot_store.read_hot("20")
    assert hot["sales"]["net_sales"] == 82000
    assert hot["sales"]["new_customers"] == 12
    assert hot["ad_spend"]["spend"] == 1000
    assert hot["channels"][0]["lt_channel"] == "meta"
    assert hot.get("bot_pack") is None


@pytest.mark.asyncio
async def test_maybe_refresh_bot_pack_respects_interval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HOT_SQLITE_DIR", str(tmp_path))
    hot_refresher._bot_pack_last.clear()
    calls: list[str] = []

    async def fake_pack(client: Any, brand_id: str, *, day=None) -> dict[str, Any]:
        calls.append(brand_id)
        return {"brand_id": brand_id, "campaigns": 0}

    monkeypatch.setattr(hot_refresher.hot_bot_pack, "refresh_bot_pack", fake_pack)
    cfg = {"bot_pack_interval_s": 300}
    first = await hot_refresher._maybe_refresh_bot_pack(object(), "20", cfg)
    second = await hot_refresher._maybe_refresh_bot_pack(object(), "20", cfg)
    assert first == {"brand_id": "20", "campaigns": 0}
    assert second is None
    assert calls == ["20"]
