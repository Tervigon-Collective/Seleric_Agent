"""Planning against a real database (SELERIC_TEST_DATABASE_URL): its records cannot be rewritten, and it makes only reads."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from seleric_swarm.services.live_monitor import store as live_store
from seleric_swarm.services.live_monitor.core.model import Entity
from seleric_swarm.services.planning import decide, records, run, store
from seleric_swarm.services.planning.meters import IST
from tests.integration.test_v3_artifacts_postgres import _engine

FIXTURE = Path(__file__).parents[1] / "fixtures/planning/objectives.yaml"
TODAY = date(2026, 12, 3)
BRAND = 20


@pytest.fixture
def engine(monkeypatch):
    engine = _engine()
    monkeypatch.setattr(live_store, "engine", lambda: engine)
    monkeypatch.setenv("PLANNING_OBJECTIVES_FILE", str(FIXTURE))
    monkeypatch.setenv("PLAN_INPUT_OWNERS", "Finance=Asha;Warehouse=Meena")
    with engine.begin() as conn:  # append-only tables can still be emptied between tests
        conn.execute(text("TRUNCATE monitor.plans, monitor.plan_inputs, monitor.findings CASCADE"))
        at = datetime.now(IST)
        campaign = Entity("meta", "th-meta", "campaign", "c1", "STRONG", effective_status="ACTIVE", created_at=at - timedelta(days=30), attrs={"daily_budget": "80000"})
        live_store.put_state(conn, "th-meta", "snapshot", {"tenant_id": "th-meta", "platform": "meta", "fetched_at": at.isoformat(), "entities": [campaign.to_json()]})
    return engine


class Server:
    """Answers any metrics query with plausible rows and records what was called."""

    def __init__(self):
        self.calls = []

    async def call_tool(self, name, arguments):
        self.calls.append(name)
        row = {m: 100.0 for m in arguments["measures"]} | {d: "meta" for d in arguments.get("dimensions", [])}
        start = date.fromisoformat(arguments["time_range"]["start"])
        days = [start + timedelta(days=i) for i in range((date.fromisoformat(arguments["time_range"]["end"]) - start).days + 1)]
        rows = [row | {"v.report_date.day": d.isoformat()} for d in days] if arguments.get("granularity") else [row]
        return {"query_id": f"q{len(self.calls)}", "rows": rows}


def contents(engine):
    """Every row of every table in the database, hashed per table."""
    with engine.connect() as conn:
        tables = conn.execute(text("SELECT schemaname, tablename FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema')")).all()
        return {t: conn.execute(text(f'SELECT md5(coalesce(string_agg(t::text, chr(10) ORDER BY t::text), chr(32))) FROM "{t[0]}"."{t[1]}" t')).scalar() for t in tables}


async def test_a_run_makes_only_reads_with_ad_writes_on_and_a_dry_run_stores_nothing(engine, monkeypatch):
    monkeypatch.setenv("ADS_ACTIONS_ENABLED", "true")
    server, before = Server(), contents(engine)
    plan = await run.run(BRAND, True, reader=records.Reader(server), as_of=TODAY)
    assert set(server.calls) == {"metrics_query"} and plan["applied"] is False
    assert contents(engine) == before
    for _ in range(2):  # an hourly rerun on the same facts stores one plan
        await run.run(BRAND, False, reader=records.Reader(Server()), as_of=TODAY)
    with engine.connect() as conn:
        row = conn.execute(text("SELECT snapshot, body, evidence FROM monitor.plans")).one()
        assert decide.decide(row.snapshot) == row.body and row.evidence["queries"]


def test_stored_plans_and_figures_cannot_be_rewritten_or_marked_applied(engine):
    objectives = records.Objectives.model_validate(yaml.safe_load(FIXTURE.read_text()))
    with engine.begin() as conn:
        for value, when in ((900_000, TODAY), (800_000, TODAY + timedelta(days=7)), (850_000, TODAY)):  # the last corrects the first
            store.add_input(conn, BRAND, objectives, TODAY, key="cash_balance", value=value, as_of=None, entered_by="Asha", source="bank", for_date=when)
        store.add_input(conn, BRAND, objectives, TODAY, key="dispatch_capacity_per_day", value=90, as_of=TODAY - timedelta(days=8), entered_by="Meena", source="warehouse", for_date=None)
        with pytest.raises(PermissionError):
            store.add_input(conn, BRAND, objectives, TODAY, key="accepted_loss", value=1, as_of=None, entered_by="Meena", source="x", for_date=None)
    with engine.connect() as conn:
        inputs = store.read_inputs(conn, BRAND, objectives, TODAY)
    assert store.dated(inputs, "cash_balance") == {TODAY: 850_000, TODAY + timedelta(days=7): 800_000}
    assert store.known(inputs)["dispatch_capacity_per_day"] is None  # expired
    insert = "INSERT INTO monitor.plans(plan_id, brand_id, goal_id, verdict, body{}) VALUES ('{}', 20, 'G1', 'act', '{{}}'{})"
    with engine.begin() as conn:
        conn.execute(text(insert.format("", "p", "")))
    for sql in ("UPDATE monitor.plans SET verdict = 'x'", "DELETE FROM monitor.plans", "UPDATE monitor.plan_inputs SET value = 1",
                insert.format(", applied", "a", ", true"), insert.format(", realised_incremental_profit", "b", ", 5")):
        with pytest.raises(SQLAlchemyError), engine.begin() as conn:
            conn.execute(text(sql))


@pytest.mark.parametrize(("level", "waits"), [("CAMPAIGN", True), ("ADSET", True), ("AD", False)])
async def test_a_campaign_edited_in_the_last_72_hours_waits_like_a_new_one(engine, level, waits):
    with engine.begin() as conn:
        conn.execute(text("""INSERT INTO monitor.findings(finding_id, brand_id, entity_type, entity_id, detector, state, severity, summary, diagnosis)
                             VALUES ('f1', 20, 'campaign', 'c1', 'live', 'open', 'warning', 'test',
                                     CAST('{"live": true, "entity": {"campaign_id": "c1"}, "actions": [{"id": "budget_up"}]}' AS jsonb))"""))

    class Edited(Server):
        async def call_tool(self, name, arguments):
            out = await super().call_tool(name, arguments)
            if "campaign_id" in arguments.get("dimensions", []):  # every campaign row, the edits included, is c1
                out["rows"] = [dict(r, campaign_id="c1", entity_type=level) for r in out["rows"]]
            return out

    plan = await run.run(BRAND, True, reader=records.Reader(Edited()), as_of=TODAY)
    assert ({"name": "STRONG", "why": "edited in the last 72 hours"} in plan["omitted"]) is waits  # pausing an ad leaves the budget alone
