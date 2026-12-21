from datetime import date, datetime, timedelta

import pytest

from seleric_swarm.causal.live import COUNTS, DAILY, DETAIL, IST, SOURCES, assemble, fetch_history, fetch_today

TODAY = date(2026, 12, 16)
NOW = datetime(2026, 12, 16, 13, 30, tzinfo=IST)
START = TODAY - timedelta(days=3)


def _rows(by_table: dict[str, list[dict]]):
    def rows(sql: str) -> list[dict]:
        return next((v for k, v in by_table.items() if k in sql), [])
    return rows


def _empty() -> dict:
    return {m: {} for m in (*COUNTS, *SOURCES, *DETAIL, *DAILY, "net")}


def test_today_reads_the_live_tables_with_the_hot_paths_own_filter() -> None:
    seen: list[str] = []

    def rows(sql: str) -> list[dict]:
        seen.append(sql)
        if "live_orders" in sql:
            return [{"d": "2026-12-16", "h": 9, "sales": 1000.0, "net": 600.0, "orders": 2}]
        if "live_funnel_hourly" in sql:
            return [{"d": "2026-12-16", "h": 9, "visits": 40, "carts": 4}]
        if "meta_ads_hourly" in sql:
            return [{"d": "2026-12-16", "h": 9, "spend": 100.0, "meta": 100.0}]
        return [{"d": "2026-12-16", "h": 9, "spend": 50.0}]

    out = fetch_today(20, TODAY, rows=rows)
    assert any("is_superseded_order" in s for s in seen)  # the hot path's filter, imported, not copied
    assert out["sales"][(TODAY, 9)] == 1000 and out["spend"][(TODAY, 9)] == 150 and out["meta"][(TODAY, 9)] == 100


def test_history_reads_the_source_tables_in_ist_with_exchanges_at_their_charged_total() -> None:
    seen: list[str] = []

    def rows(sql: str) -> list[dict]:
        seen.append(sql)
        if "commerce_orders" in sql:
            return [{"d": "2026-12-15", "h": 13, "sales": 2000.0, "orders": 1}]
        if "fct_web_session" in sql:
            return [{"d": "2026-12-15", "h": 13, "visits": 30, "carts": 3}]
        return []

    out = fetch_history(20, START, TODAY - timedelta(1), rows=rows)
    orders_sql = next(s for s in seen if "commerce_orders" in s)
    assert "startsWith(order_name, 'Ex-')" in orders_sql and "toDateTime('2026-12-13 00:00:00', 'Asia/Kolkata')" in orders_sql
    assert "toTimeZone(session_start, 'Asia/Kolkata')" in next(s for s in seen if "fct_web_session" in s)  # not session_hour (UTC)
    assert out["visits"][(date(2026, 12, 15), 13)] == 30


def _history() -> dict:
    h = _empty()
    for k in (1, 2, 3):
        d = TODAY - timedelta(k)
        for x in range(24):
            h["sales"][(d, x)], h["orders"][(d, x)], h["visits"][(d, x)], h["carts"][(d, x)], h["spend"][(d, x)] = 1000, 1, 50, 5, 300
    return h


def _today() -> dict:
    t = _empty()
    for x in range(14):
        t["sales"][(TODAY, x)], t["net"][(TODAY, x)], t["orders"][(TODAY, x)] = 2000, 1500, 1
        t["visits"][(TODAY, x)], t["carts"][(TODAY, x)], t["spend"][(TODAY, x)], t["meta"][(TODAY, x)] = 50, 4, 300, 200
    return t


def test_the_payload_is_every_day_by_the_hour_newest_first_with_today_only_net_figures() -> None:
    r = assemble(_today(), _history(), now=NOW, start=START, margin=0.6, meta_live=200 * 14 + 90, yesterday_live=24000)
    assert r["counts"] == ["sales", "orders", "visits", "carts", "spend"]
    assert [d["day"] for d in r["history"]] == ["2026-12-15", "2026-12-14", "2026-12-13"]
    assert r["today"]["hours"][9] == [2000, 1, 50, 4, 300] and r["today"]["hours"][13][4] == 300 + 90  # Meta's top-up
    assert r["today"]["hours"][20] == [0, 0, 0, 0, 0]
    once = {t["id"]: t["value"] for t in r["today_only"]}
    assert once["profit"] == pytest.approx(0.6 * 1500 * 14 - (300 * 14 + 90))
    assert r["check"] == {"day": "2026-12-15", "history": 24000, "live": 24000, "agrees": True}
    assert r["starts"] == {"sales": "2026-12-13", "visits": "2026-12-13", "spend": "2026-12-13"}
    assert r["ad_gaps"] == {"meta": [], "google": []}


def test_a_day_the_hourly_ad_table_missed_is_named_against_the_daily_table() -> None:
    # 16 Nov 2026 happened: Meta's hourly table held ₹0 while its daily table had ₹37,639
    h = _history()
    for k in (1, 2, 3):
        d = TODAY - timedelta(k)
        h["meta"].update({(d, x): 100.0 for x in range(24)})
        h["m_day"][(d, 0)] = 2400.0
        h["google"].update({(d, x): 50.0 for x in range(24)})
        h["g_day"][(d, 0)] = 1200.0
    h["meta"].update({(TODAY - timedelta(2), x): 0.0 for x in range(24)})  # nothing hourly that day
    h["google"].update({(TODAY - timedelta(3), x): 45.0 for x in range(24)})  # 10% short: within reach of late rows, kept
    r = assemble(_today(), h, now=NOW, start=START, margin=0.6, meta_live=None, yesterday_live=None)
    assert r["ad_gaps"] == {"meta": ["2026-12-14"], "google": []}


def test_visits_and_orders_split_by_who_paid_for_the_click_on_both_tables() -> None:
    seen: list[str] = []

    def rows(sql: str) -> list[dict]:
        seen.append(sql)
        if "live_funnel_hourly" in sql:
            return [{"d": "2026-12-16", "h": 9, "visits": 40, "carts": 4, "v_meta": 20, "v_google": 12, "v_unpaid": 8}]
        if "google_ads_hourly" in sql:
            return [{"d": "2026-12-16", "h": 9, "spend": 50.0, "google": 50.0}]
        return []

    t = fetch_today(20, TODAY, rows=rows)
    assert t["v_unpaid"][(TODAY, 9)] == 8 and t["google"][(TODAY, 9)] == 50
    fetch_history(20, START, TODAY - timedelta(1), rows=rows)
    for table in ("live_funnel_hourly", "live_orders", "fct_web_session", "commerce_orders"):
        q = next(s for s in seen if table in s)
        assert "google_free_listing" in q and "'exchange'" in q  # free listings are unpaid; exchanges in no group
    today = _today()
    today["v_meta"][(TODAY, 9)] = 20
    r = assemble(today, _history(), now=NOW, start=START, margin=0.6, meta_live=200 * 14 + 90, yesterday_live=None)
    src = r["sources"]
    assert src["counts"] == list(SOURCES) and len(src["history"]) == 3
    assert src["today"]["hours"][9][0] == 20 and src["today"]["hours"][13][6] == 200 + 90  # Meta's top-up reaches meta too


def test_no_earlier_day_says_so() -> None:
    with pytest.raises(LookupError):
        assemble(_today(), _empty(), now=NOW, start=START, margin=None, meta_live=None, yesterday_live=None)


def test_the_causal_routes_need_a_signed_in_user() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from seleric_swarm.api.causal_graph import router

    app = FastAPI()
    app.include_router(router)
    for path in ("/v1/causal/today",):
        assert TestClient(app).get(path).status_code == 401


def test_todays_sales_need_a_marketing_page_like_the_other_business_reads() -> None:
    from seleric_swarm.api.security import _forbidden
    from seleric_swarm.api.access_scope import SCREEN_MODULES
    from seleric_swarm.conversations.contracts import Principal

    nobody = Principal(principal_id="u", workspace_id="w", user_id="u", authenticated=True)
    marketer = Principal(principal_id="u", workspace_id="w", user_id="u", authenticated=True, scopes=frozenset({next(iter(SCREEN_MODULES))}))
    assert _forbidden(nobody, "/v1/causal/today", "GET") and not _forbidden(marketer, "/v1/causal/today", "GET")
