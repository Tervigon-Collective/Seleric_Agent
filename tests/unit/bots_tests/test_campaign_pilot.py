"""Campaign Pilot (owner 2026-12-11): one bot owns one campaign — its own limits, nobody else acts on it, stop rule in code."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from seleric_swarm.services.bots import delivery, proposals, store
from seleric_swarm.services.live_monitor.config import TenantActions

CID, OTHER = "120251808325050783", "999"
PILOT = {"bot_id": "pilot", "brand_id": 20, "template": "campaign_pilot",
         "scope": {"campaigns": {CID: "TH-554-AVOCATNIPTOY-9DEC-PMF"}, "max_daily_budget": 3600}}
CE = {"bot_id": "ce", "brand_id": 20, "template": "campaign_execution"}


@pytest.fixture
def live(monkeypatch):
    tenant = type("T", (), {"actions": TenantActions(budget_step_pct=20, min_daily_budget_minor=50000,
                                                       min_hours_between_changes=3, max_data_age_minutes={})})()
    monkeypatch.setattr("seleric_swarm.services.live_monitor.config.meta_tenant", lambda brand: tenant)
    old = (datetime.now(UTC) - timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%S%z")

    async def fresh_live(client, account_id):
        rows = {f"id={c}": {"daily_budget": 3000.0, "updated_time": old} for c in (CID, OTHER)}
        return {proposals.live_state.CAMPAIGNS: {"rows": rows, "names": {f"id={CID}": "TH-554-AVOCATNIPTOY-9DEC-PMF",
                                                                          f"id={OTHER}": "OTHER-CAMPAIGN"}},
                proposals.live_state.ADS: {"rows": {f"adset_id=1,campaign_id={CID},id=a1": {"campaign_id": CID},
                                                    f"adset_id=2,campaign_id={OTHER},id=a2": {"campaign_id": OTHER}}}}

    class Client:
        async def raw(self, tool, args):
            return {"sources": []}

    monkeypatch.setattr(proposals, "fresh_live", fresh_live)
    monkeypatch.setattr(proposals, "owned_elsewhere",
                        lambda bot: {} if bot["bot_id"] == "pilot" else {CID: "TH-554-AVOCATNIPTOY-9DEC-PMF"})
    return Client()


def budget(cid, rupees):
    return [{"tool": "meta_campaigns_update_budget", "arguments": {"campaign_id": cid, "daily_budget": int(rupees * 100)}}]


def test_scope_lives_on_the_bot_row_and_new_pilots_copy_the_template():
    p = proposals.pilot(PILOT)
    assert p["campaigns"] == {CID: "TH-554-AVOCATNIPTOY-9DEC-PMF"} and p["max_daily_budget"] == 3600
    assert proposals.pilot(CE) == {}
    tpl = store.templates()["campaign_pilot"]
    assert tpl["pilot"] == {} and not any(x in str(tpl) for x in (CID, "TH-554"))  # generic: scope comes at create
    assert store.check_scope({}) == {} and store.check_scope(None) == {}
    for bad in ({"campaigns": {}}, {"campaigns": {"abc": "x"}, "max_daily_budget": 100},
                {"campaigns": {CID: "x"}, "max_daily_budget": 0}, {"campaigns": {CID: "x"}, "max_daily_budget": 100, "x": 1}):
        with pytest.raises(store.BotError):
            store.check_scope(bad)


@pytest.mark.asyncio
async def test_pilot_limits_on_its_own_campaign(live):
    hold = lambda calls: proposals.auto_hold(live, PILOT, "act", calls)
    assert await hold(budget(CID, 2700)) is None                       # cut
    assert await hold(budget(CID, 3300)) is None                       # +10 %, under the ₹3,600 cap
    assert "over the 10% raise limit" in await hold(budget(CID, 3500))  # +17 %
    assert "not one this bot pilots" in await hold(budget(OTHER, 2700))
    pause_ad = lambda ad: [{"tool": "meta_ads_set_status", "arguments": {"ad_id": ad, "status": "PAUSED"}}]
    assert await hold(pause_ad("a1")) is None
    assert "not serving in a campaign this bot pilots" in await hold(pause_ad("a2"))
    resume = [{"tool": "meta_campaigns_set_status", "arguments": {"campaign_id": CID, "status": "ACTIVE"}}]
    assert "only budget changes and pauses" in await hold(resume)


@pytest.mark.asyncio
async def test_pilot_never_raises_above_its_cap(live, monkeypatch):
    monkeypatch.setattr(proposals, "pilot", lambda bot: {"campaigns": {CID: "x"}, "max_daily_budget": 3200})
    assert "above this bot's approved ₹3,200" in await proposals.auto_hold(live, PILOT, "act", budget(CID, 3300))


@pytest.mark.asyncio
async def test_other_bots_leave_a_piloted_campaign_alone(live):
    assert "piloted by another bot" in await proposals.auto_hold(live, CE, "act", budget(CID, 2700))
    assert await proposals.auto_hold(live, CE, "act", budget(OTHER, 2700)) is None
    report = [{"entity": "TH-554-AVOCATNIPTOY-9DEC-PMF"}, {"entity": "OTHER-CAMPAIGN"}]
    assert proposals.drop_owned(CE, report) == [{"entity": "OTHER-CAMPAIGN"}]


@pytest.mark.asyncio
async def test_stop_rule_pauses_in_code_without_the_freshness_check(monkeypatch):
    seen = {}

    async def propose(client, bot, run_id, account_id, calls, summary, reason, requested_by=None, **_):
        seen["calls"], seen["summary"] = calls, summary
        return {"status": "awaiting_approval", "request_id": "lar_1"}

    async def maybe(client, bot, run_id, filed, account_id, calls, fresh=True):
        seen["fresh"] = fresh
        return {**filed, "status": "executed"}

    monkeypatch.setattr(proposals, "propose", propose)
    monkeypatch.setattr(proposals, "maybe_auto_apply", maybe)
    out = await proposals.stop_campaign(PILOT, "run_1", "act", CID, "stop rule", client=object())
    assert out["status"] == "executed" and seen["fresh"] is False
    assert seen["calls"] == [{"tool": "meta_campaigns_set_status", "arguments": {"campaign_id": CID, "status": "PAUSED"}}]
    assert "TH-554-AVOCATNIPTOY-9DEC-PMF" in seen["summary"]


def test_triggers_keep_stop_and_quiet_flags():
    assert store.check_trigger("signal", {"detector_prefix": "live.meta.custom.th554_", "severities": ["critical"],
                                          "pause_on_hit": True})["pause_on_hit"] is True
    assert "pause_on_hit" not in store.check_trigger("signal", {"detector_prefix": "live.", "severities": ["critical"]})
    assert store.check_schedule({"quiet": True})["quiet"] is True


@pytest.mark.asyncio
async def test_quiet_hourly_check_emails_only_on_action(monkeypatch):
    sent = []

    async def email(*a, **k):
        sent.append(1)
        return {"tool": "email", "outcome": "completed", "summary": "sent"}

    monkeypatch.setattr(delivery, "email", email)
    bot, run, trig = {"bot_id": "pilot", "name": "Pilot"}, {"trigger_kind": "cron", "run_id": "r"}, {"config": {"quiet": True}}
    assert await delivery.deliver(bot, run, "all_clear", "fine", "ok", None, trig) == []
    assert await delivery.deliver(bot, run, "action_needed", "paused", "ok", None, trig) and sent == [1]


def test_applied_query_binds_only_its_parameters(monkeypatch):
    from seleric_swarm.services.bots import worker

    seen = {}

    class Conn:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def execute(self, stmt, params):
            stmt.bindparams(**params)  # raises if the SQL names a parameter we do not pass (the ':auto' crash)
            seen["binds"] = set(stmt._bindparams)
            return type("R", (), {"scalars": lambda self: type("S", (), {"all": lambda self: ["Pause X: executed"]})()})()

    monkeypatch.setattr(store, "engine", lambda: type("E", (), {"begin": lambda self: Conn()})())
    assert worker._applied("run_1") == "Pause X: executed" and seen["binds"] == {"r", "a", "b"}


@pytest.mark.asyncio
async def test_quiet_check_does_not_repeat_the_same_action_needed(monkeypatch):
    sent = []

    async def email(*a, **k):
        sent.append(1)
        return {"tool": "email", "outcome": "completed", "summary": "sent"}

    monkeypatch.setattr(delivery, "email", email)
    bot, trig = {"bot_id": "pilot", "name": "Pilot"}, {"config": {"quiet": True}}
    run = {"trigger_kind": "cron", "run_id": "r"}
    assert await delivery.deliver(bot, run, "action_needed", "still paused", "ok", "action_needed", trig) == []
    assert await delivery.deliver(bot, {**run, "changed": "Cut budget"}, "action_needed", "cut", "ok", "action_needed", trig)
    assert sent == [1]


@pytest.mark.asyncio
async def test_a_raise_follows_the_tenants_max_raise(live, monkeypatch):
    tenant = type("T", (), {"actions": TenantActions(budget_step_pct=20, max_raise_pct=5, min_daily_budget_minor=50000,
                                                       min_hours_between_changes=3, max_data_age_minutes={})})()
    monkeypatch.setattr("seleric_swarm.services.live_monitor.config.meta_tenant", lambda brand: tenant)
    assert "over the 5% raise limit" in await proposals.auto_hold(live, PILOT, "act", budget(CID, 3200))  # live ₹3,000
    with pytest.raises(ValueError):
        TenantActions(max_raise_pct=11)  # the Seleric MCP refuses more than +10 %; config can only be stricter


def test_limits_are_rendered_from_config_not_written_in_instructions():
    tenant = type("T", (), {"actions": TenantActions(budget_step_pct=20, max_raise_pct=10, min_daily_budget_minor=50000,
                                                       min_hours_between_changes=3)})()
    text = proposals.policy_text({**PILOT, "limits": {"auto_apply": 0}}, tenant, {"777": "OTHER-PILOTED"})
    assert "filed for a person to approve" in text and "at most 20% per change (a raise at most 10%" in text
    assert "never below ₹500 a day" in text and "3 hours apart" in text
    assert f"TH-554-AVOCATNIPTOY-9DEC-PMF (id {CID}); approved daily-budget ceiling ₹3,600" in text
    assert "leave them alone: OTHER-PILOTED" in text
    assert "may apply without a person" in proposals.policy_text({**CE, "limits": {"auto_apply": 1}}, tenant, {})
    assert "You pilot" not in proposals.policy_text(CE, tenant, {}) and proposals.policy_text(CE, None, {}) == ""
    tpl = store.templates()["campaign_pilot"]["instructions"]
    assert not any(n in tpl for n in ("₹3,600", "₹500", "+10%", "20% per change")), "limits belong in config, not prose"
