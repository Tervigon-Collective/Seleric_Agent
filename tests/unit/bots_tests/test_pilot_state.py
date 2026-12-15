"""Campaign Pilot live state (2026-12-12): figures read in code, and the answer states what really changed."""

from __future__ import annotations

from datetime import datetime

import pytest

from seleric_swarm.services.bots import pilot_state
from seleric_swarm.services.bots.tracking import IST
from seleric_swarm.services.live_monitor.config import TenantActions

CID = "120251808325050783"


class Conn:
    def __init__(self, rows):
        self.rows = rows

    def __enter__(self): return self
    def __exit__(self, *a): pass

    def execute(self, stmt, params):
        rows = self.rows
        return type("R", (), {"scalars": lambda s: type("S", (), {"all": lambda s: rows})(),
                              "mappings": lambda s: type("M", (), {"all": lambda s: rows})()})()


def engine(rows):
    return lambda: type("E", (), {"begin": lambda self: Conn(rows)})()


class Meta:
    async def call(self, tool, args):
        if tool == "meta_campaigns_get":
            return {"entity": {"status": "PAUSED", "effective_status": "PAUSED", "daily_budget": "300000",
                               "updated_time": "2026-12-12T12:40:15+0530", "created_time": "2026-12-09T18:05:39+0530"}}
        if tool == "meta_adsets_list":
            return {"data": [{"id": "s1", "effective_status": "CAMPAIGN_PAUSED"}]}
        if tool == "meta_ads_list":
            return {"data": [{"name": "TH-554-CV", "effective_status": "CAMPAIGN_PAUSED"}]}
        row = {"spend": "526.17", "impressions": "900", "inline_link_click_ctr": "0.5", "cpm": "584.6", "frequency": "1.1",
               "actions": [{"action_type": "purchase", "value": "0"}], "adset_id": "s1", "adset_name": "ICP Pet Parent",
               "ad_name": "TH-554-CV"}
        if args.get("date_preset") == "yesterday":
            row = {**row, "spend": "1720.01", "inline_link_click_ctr": "1.05", "actions": [{"action_type": "purchase", "value": "1"}]}
        return {"data": [row]}


@pytest.mark.asyncio
async def test_block_states_status_budget_ceiling_and_stop_rule(monkeypatch):
    tenant = type("T", (), {"actions": TenantActions(min_daily_budget_minor=50000, min_hours_between_changes=3)})()
    monkeypatch.setattr("seleric_swarm.services.live_monitor.config.meta_tenant", lambda brand: tenant)
    monkeypatch.setattr(pilot_state.store, "engine", engine([]))
    out = await pilot_state.block(Meta(), {"bot_id": "p", "brand_id": 20}, "act", CID, "TH-554-AVOCATNIPTOY-9DEC-PMF",
                                  3600, now=datetime(2026, 12, 12, 13, 30, tzinfo=IST))
    assert "Status: PAUSED (delivery PAUSED)" in out
    assert "Daily budget: ₹3,000; approved ceiling ₹3,600" in out and "floor ₹500" in out
    assert "next budget change allowed from 12 Dec 15:40 IST" in out
    assert "Stop rule (Live monitoring): not met" in out
    assert "Today so far (campaign): spend ₹526" in out and "link CTR 0.50%" in out
    assert "Yesterday (campaign, full day): spend ₹1,720" in out and "Meta purchases 1" in out
    assert "ad set ICP Pet Parent [CAMPAIGN_PAUSED]" in out
    assert "Waiting for a person's approval: nothing" in out


@pytest.mark.asyncio
async def test_block_reports_the_stop_rules_own_finding(monkeypatch):
    monkeypatch.setattr("seleric_swarm.services.live_monitor.config.meta_tenant", lambda brand: None)
    monkeypatch.setattr(pilot_state.store, "engine", engine(["PMF test stop rule: spend ₹526, link CTR 0.50%"]))
    out = await pilot_state.block(Meta(), {"bot_id": "p", "brand_id": 20}, "act", CID, "TH-554", 3600,
                                  now=datetime(2026, 12, 12, 13, 30, tzinfo=IST))
    assert "Stop rule (Live monitoring): MET — PMF test stop rule: spend ₹526, link CTR 0.50%. The campaign is paused" in out
    seen = []
    rec = Conn(["hit"])
    rec.execute = lambda stmt, params, _run=Conn.execute: (seen.append(str(stmt)), _run(rec, stmt, params))[1]
    monkeypatch.setattr(pilot_state.store, "engine", lambda: type("E", (), {"begin": lambda self: rec})())
    await pilot_state.block(Meta(), {"bot_id": "p", "brand_id": 20}, "act", CID, "TH-554", 3600,
                            now=datetime(2026, 12, 12, 13, 30, tzinfo=IST))
    stop_sql = next(q for q in seen if "monitor.findings" in q)
    assert "'ongoing'" in stop_sql  # a finding is 'open' for one cycle only, then 'ongoing' until it resolves


def test_changes_line_reports_only_what_the_log_shows(monkeypatch):
    monkeypatch.setattr(pilot_state.store, "engine", engine([]))
    assert pilot_state.changes("r").endswith("none — nothing was changed or filed.")
    rows = [{"tool": "propose_ad_change", "outcome": "completed", "decision": "awaiting approval", "summary": "Proposed: Cut X"},
            {"tool": "approve_ad_change", "outcome": "completed", "decision": "auto-approved by bot:p:auto", "summary": "Cut X: executed"}]
    monkeypatch.setattr(pilot_state.store, "engine", engine(rows))
    assert pilot_state.changes("r") == "Changes this run (recorded by the system): applied: Cut X: executed"
    rows = [{"tool": "propose_ad_change", "outcome": "completed", "decision": "awaiting approval", "summary": "Proposed: Pause Y"}]
    monkeypatch.setattr(pilot_state.store, "engine", engine(rows))
    assert "filed for approval: Proposed: Pause Y" in pilot_state.changes("r")
