"""Replay recorded bot runs through the whole worker (worker.execute) against a real database.

Each fixture in tests/unit/bots_tests/fixtures/replay is a run the live bots made: its trigger, scope, the model's text
and the result it handed over. Only the model, Meta and email are stubbed. The replay checks what code adds around the
model: the result tool accepts the recorded result under today's limits, the code-written blocks and OUTCOME line match
what was sent, and only the plan context opens ledger decisions and auto-execution. A change that breaks a past run fails here first.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from seleric_swarm.persistence.migrate import run_migrations
from seleric_swarm.services.bots import (
    contexts,
    delivery,
    hindsight,
    pilot_state,
    plan,
    proposals,
    store,
    worker,
)
from tests.integration.test_v3_artifacts_postgres import _engine

FIXTURES = Path(__file__).parents[1] / "unit" / "bots_tests" / "fixtures" / "replay"


def _load(run_id: str) -> dict:
    return json.loads((FIXTURES / f"{run_id}.json").read_text())


@pytest.fixture
def engine(monkeypatch):
    eng = _engine()
    run_migrations(os.environ["SELERIC_TEST_DATABASE_URL"])
    monkeypatch.setattr(store, "engine", lambda: eng)
    made: list[str] = []
    yield eng, made
    with eng.begin() as conn:  # runs, activity and triggers go with their bot
        for bot_id in made:
            conn.execute(text("DELETE FROM bots.bots WHERE bot_id = :b"), {"b": bot_id})


def _stub_outside(monkeypatch, rec: dict, sent: list, executed: list, ledgered: list) -> None:
    """The model hands over the recorded result through the real tool; Meta, memory and email never get called."""

    async def mission(runtime, *, query, local_tools, **_kw):
        tool = next(t for t in local_tools if getattr(t, "__name__", "") == "submit_run_result")
        out = await tool(None, rec["result"])
        assert out.success, out.summary  # the recorded result still passes today's checks
        pdf = {"name": "replay.pdf", "mime": "application/pdf", "content_b64": "JVBERi0xLjQK"}  # a schedule may require one
        return {"result": {"status": "completed", "final_response": rec["model_text"], "trace": {"steps": []}},
                "attachments": [pdf]}

    async def deliver(bot, run, outcome, why, answer, *a, **k):
        sent.append({"outcome": outcome, "why": why, "answer": answer})
        return []

    def recommend(conn, *, run_id, **_kw):  # the ledger itself needs the snapshot's live names, left out of fixtures
        ledgered.append(run_id)
        return 0

    async def auto_execute(bot, run, account_id, client=None):
        executed.append(run["run_id"])
        return []

    class NoMeta:
        async def aclose(self):
            return None

    async def block(client, bot, account, cid, name, cap):
        return f"LIVE STATE of {name}: replayed"

    monkeypatch.setattr("seleric_swarm.agent.runner.run_v3_mission", mission)
    monkeypatch.setattr("seleric_swarm.services.live_monitor.mcp.McpClient", NoMeta)
    monkeypatch.setattr(hindsight, "memory", lambda: None)
    monkeypatch.setattr(delivery, "deliver", deliver)
    monkeypatch.setattr(proposals, "auto_execute", auto_execute)
    monkeypatch.setattr(contexts.ledger, "recommend", recommend)
    monkeypatch.setattr(pilot_state, "block", block)


def _plan_figs(rec: dict) -> dict:
    """The plan's campaign rows the recorded decisions were made on: live budget, and Reduce where it cut or paused."""
    rows = [{"name": d["entity"], "channel": "Meta", "budget": f"₹{d['current']:,.0f}" if d.get("current") else "₹—",
             "signal": "Reduce" if d["action"] in ("reduce", "pause") else "Hold"}
            for d in rec["result"]["decisions"] if d["entity"] != "Account"]
    return {"day": rec["plan_day"], "today": {"cut": 15}, "campaigns": rows, "forecast_source": "forecast_metrics"}


async def _replay(eng, made: list, rec: dict) -> dict:
    with eng.begin() as conn:
        bot = store.create_bot(conn, template=rec["template"], actor="test:replay", name=f"Replay {rec['run_id']}",
                               scope=rec["scope"] or None)
        made.append(bot["bot_id"])
        for t in store.list_triggers(conn, bot["bot_id"]):  # only the recorded trigger fires
            conn.execute(text("UPDATE bots.triggers SET enabled = false WHERE trigger_id = :t"), {"t": t["trigger_id"]})
        trig = store.add_trigger(conn, bot["bot_id"], kind=rec["trigger_kind"], config=rec["trigger_config"])
        queued = store.enqueue_run(conn, bot["bot_id"], kind=rec["trigger_kind"], reason="replay",
                                   trigger_id=trig["trigger_id"])
        conn.execute(text("UPDATE bots.runs SET status = 'running', started_at = now() WHERE run_id = :r"),
                     {"r": queued["run_id"]})
        run = dict(conn.execute(text("SELECT * FROM bots.runs WHERE run_id = :r"), {"r": queued["run_id"]}).mappings().one())
    await worker.execute(SimpleNamespace(mcp=None, settings=None), run)
    with eng.begin() as conn:
        done = store.get_run(conn, bot["bot_id"], run["run_id"])
    return {"bot": bot, "run": done}


@pytest.mark.asyncio
async def test_campaign_execution_run_replays(engine, monkeypatch):
    eng, made = engine
    rec, sent, executed, ledgered = _load("run_e0c18a7d666a"), [], [], []
    _stub_outside(monkeypatch, rec, sent, executed, ledgered)

    async def build(mcp, brand, cfg, live=None, tool_fc=None):
        return {}, _plan_figs(rec)

    async def shared(runtime, brand_id):
        return {}

    monkeypatch.setattr(plan, "build", build)
    monkeypatch.setattr("seleric_swarm.services.bots.day_forecast.get_or_refresh", shared)
    monkeypatch.setattr("seleric_swarm.services.bots.day_forecast.as_tool_fc", lambda s: None)
    assert [c.name for c, _ in contexts.declared({"scope": rec["scope"]}, {"config": rec["trigger_config"]})] == ["plan_figures"]

    out = await _replay(eng, made, rec)
    answer = out["run"]["answer"]
    assert out["run"]["outcome"] == rec["outcome"]
    assert rec["code_blocks"] in answer and answer.endswith(rec["outcome_line"])  # the email reads as it did
    assert out["run"]["report"]["plan"]["day"] == rec["plan_day"]
    assert ledgered == executed == [out["run"]["run_id"]]  # the plan's brief opens decisions, may auto-apply
    assert sent and sent[0]["outcome"] == rec["outcome"]


@pytest.mark.asyncio
async def test_campaign_pilot_run_replays(engine, monkeypatch):
    eng, made = engine
    rec, sent, executed, ledgered = _load("run_400557a8d7a0"), [], [], []
    _stub_outside(monkeypatch, rec, sent, executed, ledgered)
    rec["scope"] = {**rec["scope"], "campaigns": {"990000000000001": "REPLAY-PMF"}}  # never the live campaign's id

    out = await _replay(eng, made, rec)
    answer = out["run"]["answer"]
    assert out["run"]["outcome"] == rec["outcome"]
    assert rec["code_blocks"] in answer and answer.endswith(rec["outcome_line"])
    assert "plan" not in out["run"]["report"]
    assert ledgered == executed == []  # a pilot's brief is advice to the ledger; nothing auto-applies here
