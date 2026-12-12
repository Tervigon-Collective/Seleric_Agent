"""GET /v1/bots/hot reads SQLite only."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from seleric_swarm.api import bots as bots_api
from seleric_swarm.conversations.contracts import Principal
from seleric_swarm.services.bots import hot_store


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("HOT_SQLITE_DIR", str(tmp_path))
    day = date.today().isoformat()
    with hot_store.open_brand("20", write=True) as conn:
        hot_store.upsert_sales_day(conn, {
            "day": day, "net_sales": 1234, "gross": 1300, "orders": 3,
            "new_customers": 1, "as_of": f"{day}T10:00:00Z",
        })
        hot_store.set_snapshot(conn, sources_ok=True, refreshed_at=datetime.now(timezone.utc))

    app = FastAPI()
    app.include_router(bots_api.router)
    app.dependency_overrides[bots_api.request_principal] = lambda: Principal(
        user_id="test", roles=["admin"],
    ) if False else MagicMock()
    # request_principal is imported into bots module
    from seleric_swarm.api import mission_access

    app.dependency_overrides[mission_access.request_principal] = lambda: MagicMock(
        user_id="t", roles=["admin"],
    )
    # bots.py uses request_principal from mission_access at decoration time
    monkeypatch.setattr(bots_api, "request_principal", lambda: MagicMock(user_id="t"))
    # FastAPI Depends needs override on the actual callable used in the route
    app.dependency_overrides.clear()

    # Rebuild with proper override on the Depends dependency object
    from seleric_swarm.api.mission_access import request_principal as rp

    app = FastAPI()
    app.include_router(bots_api.router)
    app.dependency_overrides[rp] = lambda: MagicMock(user_id="t", roles=["admin"])
    return TestClient(app)


def test_get_hot(client: TestClient) -> None:
    r = client.get("/v1/bots/hot?brand_id=20")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["brand_id"] == "20"
    assert body["sales"]["net_sales"] == 1234
    assert body["attribution_engine"] == "live_tier_a"


def test_get_hot_missing(client: TestClient) -> None:
    r = client.get("/v1/bots/hot?brand_id=99")
    assert r.status_code == 503
