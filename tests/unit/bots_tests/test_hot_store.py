"""Per-brand SQLite hot store: schema, isolation, upserts, read_hot, stale flag."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from seleric_swarm.services.bots import hot_store


@pytest.fixture()
def hot_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOT_SQLITE_DIR", str(tmp_path))
    return tmp_path


def test_brand_isolation(hot_dir: Path) -> None:
    with hot_store.open_brand("20", write=True) as conn:
        hot_store.upsert_sales_day(conn, {
            "day": "2026-03-10", "net_sales": 100, "gross": 110, "orders": 2,
            "new_customers": 1, "as_of": "2026-03-10T10:00:00Z",
        })
        hot_store.set_snapshot(conn, sources_ok=True)
    with hot_store.open_brand("24", write=True) as conn:
        hot_store.upsert_sales_day(conn, {
            "day": "2026-03-10", "net_sales": 999, "gross": 999, "orders": 9,
            "new_customers": 9, "as_of": "2026-03-10T10:00:00Z",
        })
        hot_store.set_snapshot(conn, sources_ok=True)

    a = hot_store.read_hot("20", today=date(2026, 3, 10))
    b = hot_store.read_hot("24", today=date(2026, 3, 10))
    assert a["sales"]["net_sales"] == 100
    assert b["sales"]["net_sales"] == 999
    assert (hot_dir / "20.sqlite").is_file()
    assert (hot_dir / "24.sqlite").is_file()


def test_rejects_non_numeric_brand(hot_dir: Path) -> None:
    with pytest.raises(ValueError):
        hot_store.brand_path("../evil")


def test_read_hot_composes_contribution_and_ads_share(hot_dir: Path) -> None:
    day = "2026-03-10"
    with hot_store.open_brand("20", write=True) as conn:
        hot_store.upsert_sales_day(conn, {
            "day": day, "net_sales": 100_000, "gross": 110_000, "orders": 50,
            "new_customers": 10, "as_of": "2026-03-10T12:00:00Z", "provisional": True,
        })
        hot_store.upsert_meta_spend(conn, {
            "day": day, "spend": 40_000, "impressions": 1, "clicks": 1,
            "as_of": "2026-03-10T12:00:00Z",
        })
        hot_store.upsert_rates(conn, margin=0.5, return_rate=0.1, source="test",
                               as_of=datetime(2026, 3, 10, tzinfo=timezone.utc))
        hot_store.replace_campaign_grades(conn, "campaign", [
            {"id": "c1", "name": "Camp", "campaign": "Camp", "spend": 1000,
             "sales_br": 2000, "profit": 0, "per_rupee": 0, "band": "good", "reason": None},
        ], window_days=14)
        hot_store.set_snapshot(conn, sources_ok=True,
                               refreshed_at=datetime.now(timezone.utc))

    out = hot_store.read_hot("20", today=date(2026, 3, 10))
    assert out["contribution_before_ads"] == 50_000.0
    assert out["ads_share_of_sales"] == pytest.approx(0.4)
    assert out["campaign_grades"]["counts"]["good"] == 1
    assert out["attribution_engine"] == "live_tier_a"
    assert out["provisional"] is True


def test_stale_when_refresh_old(hot_dir: Path) -> None:
    with hot_store.open_brand("20", write=True) as conn:
        hot_store.set_snapshot(
            conn, sources_ok=True,
            refreshed_at=datetime(2020, 1, 1, tzinfo=timezone.utc),
        )
        assert hot_store.mark_stale_if_needed(conn, max_age_s=60) is True
        row = conn.execute("SELECT stale FROM meta_snapshot WHERE id = 1").fetchone()
        assert row["stale"] == 1


def test_missing_store_raises(hot_dir: Path) -> None:
    with pytest.raises(FileNotFoundError):
        hot_store.read_hot("99")


def test_bot_pack_roundtrip(hot_dir: Path) -> None:
    day = date(2026, 3, 10)
    data = {
        "daily": {"2026-03-09": {"net_sales": 1.0, "sessions": 10.0}},
        "hourly": {("2026-03-10", 9): (100.0, 2.0)},
        "sessions_h": {("2026-03-10", 9): 50.0},
        "spend_h": {9: 20.0},
        "campaigns": [{"day": "2026-03-09", "name": "A", "channel": "meta",
                       "profit": 1.0, "spend": 2.0, "orders": 3.0, "sales_br": 4.0}],
        "sku": [("sku1", 1.0, 2.0)],
        "settled": {"return_revenue": 5.0},
        "sales_platform": "shopify",
    }
    with hot_store.open_brand("20", write=True) as conn:
        hot_store.save_bot_pack(conn, day.isoformat(), data, source="test")
        n_camps = conn.execute("SELECT COUNT(*) AS n FROM bot_campaigns").fetchone()["n"]
        n_sess = conn.execute("SELECT COUNT(*) AS n FROM bot_sessions_h").fetchone()["n"]
    assert n_camps == 1 and n_sess == 1

    loaded = hot_store.load_bot_pack("20", day)
    assert loaded is not None
    assert loaded["hourly"][("2026-03-10", 9)] == (100.0, 2.0)
    assert loaded["sessions_h"][("2026-03-10", 9)] == 50.0
    assert loaded["spend_h"][9] == 20.0
    assert loaded["campaigns"][0]["name"] == "A"
    assert loaded["sku"][0] == ("sku1", 1.0, 2.0)
    assert hot_store.load_bot_pack("20", date(2026, 3, 11)) is None  # wrong plan day


@pytest.mark.asyncio
async def test_plan_fetch_prefers_sqlite(hot_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from seleric_swarm.services.bots import plan

    day = date(2026, 3, 10)
    packed = {
        "daily": {}, "hourly": {}, "sessions_h": {}, "spend_h": {},
        "campaigns": [{"day": day.isoformat(), "name": "from-sqlite", "channel": "meta",
                       "profit": 0, "spend": 0, "orders": 0, "sales_br": 0}],
        "sku": [], "settled": {}, "sales_platform": "shopify",
    }
    with hot_store.open_brand("20", write=True) as conn:
        hot_store.save_bot_pack(conn, day.isoformat(), packed, source="test")

    async def boom(*_a, **_k):
        raise AssertionError("fetch_mcp must not run when SQLite pack is fresh")

    monkeypatch.setattr(plan, "fetch_mcp", boom)
    out = await plan.fetch(object(), "20", day, {**plan.DEFAULTS})
    assert out["campaigns"][0]["name"] == "from-sqlite"
