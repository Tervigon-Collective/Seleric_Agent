"""D-262 bot ad-change proposals: the checks that run before anything reaches the MCP or the database."""

from datetime import UTC, datetime

import asyncio
import pytest

from seleric_swarm.services.bots import proposals, store
from seleric_swarm.services.bots.proposals import ProposalError, budget_lines, clean_calls, end_of_ist_day

ACT = "act_1"


def test_account_pinned_and_runtime_args_dropped():
    out = clean_calls([{"tool": "meta_campaigns_update_budget",
                        "arguments": {"campaign_id": "1", "daily_budget": 150000, "brand_id": "99", "account_id": "act_x",
                                      "confirmation_token": "t", "validate_only": False}}], ACT)
    assert out == [{"tool": "meta_campaigns_update_budget",
                    "arguments": {"campaign_id": "1", "daily_budget": 150000, "account_id": ACT}, "from_steps": {}}]


def test_every_step_is_checked_against_the_live_tool_definitions():
    class Client:
        async def schemas(self):
            return {"meta_creatives_create_image": {"properties": {"account_id": {}, "page_id": {}, "image_hash": {}, "message": {}},
                                                    "required": ["account_id", "image_hash"]},
                    "meta_assets_upload_image": {"properties": {"account_id": {}, "file_url": {}, "name": {}}, "required": ["account_id", "file_url"]}}

    ok = [{"tool": "meta_assets_upload_image", "arguments": {"creative": "creative_x", "account_id": ACT}, "from_steps": {}},
          {"tool": "meta_creatives_create_image", "arguments": {"message": "m", "account_id": ACT}, "from_steps": {"image_hash": [0, "entity.id"]}}]
    asyncio.run(proposals.check_arguments(Client(), ok))
    bad = [*ok, {"tool": "meta_creatives_create_image", "arguments": {"headline": "h", "account_id": ACT}, "from_steps": {}}]
    with pytest.raises(proposals.ProposalError) as err:
        asyncio.run(proposals.check_arguments(Client(), bad))
    assert "call 3" in str(err.value) and "does not take ['headline']" in str(err.value) and "needs ['image_hash']" in str(err.value)


@pytest.mark.parametrize("calls", [
    [],
    [{"tool": "meta_campaigns_list", "arguments": {}}],  # a read
    [{"tool": "meta_campaigns_delete", "arguments": {}}],
    [{"tool": "meta_ads_set_status", "arguments": {}}] * (proposals.MAX_CALLS + 1),
    [{"tool": "meta_adsets_create", "arguments": {}, "from_steps": {"campaign_id": [0, "entity.id"]}}],  # no step 0 before it
])
def test_refused(calls):
    with pytest.raises(ProposalError):
        clean_calls(calls, ACT)


def test_no_account_refused():
    with pytest.raises(ProposalError):
        clean_calls([{"tool": "meta_ads_set_status", "arguments": {"ad_id": "1", "status": "PAUSED"}}], "")


def test_create_chain_from_steps():
    out = clean_calls([{"tool": "meta_campaigns_create", "arguments": {"name": "x", "objective": "OUTCOME_SALES"}},
                       {"tool": "meta_adsets_create", "arguments": {"campaign_id": "model-guess", "name": "y"},
                        "from_steps": {"campaign_id": [0, "entity.id"]}}], ACT)
    assert out[1]["from_steps"] == {"campaign_id": [0, "entity.id"]}
    assert "campaign_id" not in out[1]["arguments"]  # filled from step 0 at approval, never the model's guess


def test_budget_lines_in_rupees_with_change():
    call = {"arguments": {"daily_budget": 1500000}}
    assert budget_lines(call, {"daily_budget": "2000000"}) == ["daily_budget: ₹20,000.00 → ₹15,000.00 (-25%)"]
    assert budget_lines(call, None) == ["daily_budget: unknown → ₹15,000.00"]
    assert budget_lines({"arguments": {"status": "PAUSED"}}, {}) == []


def test_expires_at_ist_midnight():
    # 2026-11-30 20:00 UTC is 2026-12-01 01:30 IST: the proposal lives until 2026-12-02 00:00 IST.
    assert end_of_ist_day(datetime(2026, 11, 30, 20, 0, tzinfo=UTC)).isoformat() == "2026-12-02T00:00:00+05:30"
    assert end_of_ist_day(datetime(2026, 11, 30, 8, 0, tzinfo=UTC)).isoformat() == "2026-12-01T00:00:00+05:30"


def test_approver_must_be_listed(monkeypatch):
    monkeypatch.setenv("ADS_APPROVERS", "A@x.com, b@x.com")
    assert proposals.check_approver(" a@X.com ") == "a@x.com"
    with pytest.raises(ProposalError):
        proposals.check_approver("someone@else.com")
    monkeypatch.delenv("ADS_APPROVERS")
    with pytest.raises(ProposalError):
        proposals.check_approver("a@x.com")


def test_propose_tool_allowed_but_no_write_tool():
    assert store.check_tools([proposals.TOOL]) == [proposals.TOOL]
    with pytest.raises(store.BotError):
        store.check_tools(["meta_campaigns_update_budget"])


def test_actions_skill_brings_only_the_propose_tool():
    assert store.skill_library()["meta_ads_actions"]["tools"] == [proposals.TOOL, *proposals.chat_lookups()]
    assert set(proposals.chat_lookups()) <= store.READ_TOOLS


# ---------------------------------------------------------------- D-267 launches from uploaded files

def test_upload_drops_model_file_url_and_fills_brand_page_pixel(monkeypatch):
    monkeypatch.setenv("META_PAGE_ID", "436081472919628")
    monkeypatch.setenv("META_PIXEL_ID", "1533635213935845")
    out = clean_calls([
        {"tool": "meta_assets_upload_image", "arguments": {"creative": "creative_abc123", "file_url": "https://evil/x.jpg"}},
        {"tool": "meta_campaigns_create", "arguments": {"name": "c", "objective": "OUTCOME_SALES"}},
        {"tool": "meta_adsets_create", "arguments": {"name": "s", "optimization_goal": "OFFSITE_CONVERSIONS",
                                                     "targeting": {"geo_locations": {"countries": ["IN"]}}},
         "from_steps": {"campaign_id": [1, "entity.id"]}},
        {"tool": "meta_creatives_create_image", "arguments": {"name": "cr", "link": "https://x"},
         "from_steps": {"image_hash": [0, "entity.id"]}},
    ], ACT)
    assert out[0]["arguments"] == {"creative": "creative_abc123", "account_id": ACT}  # the model's link is never used
    assert out[2]["arguments"]["promoted_object"] == {"pixel_id": "1533635213935845", "custom_event_type": "PURCHASE"}
    assert out[2]["arguments"]["targeting"]["targeting_automation"] == {"advantage_audience": 0}
    assert out[3]["arguments"]["page_id"] == "436081472919628"


def test_full_video_launch_fits():
    tools = ["meta_assets_upload_video", "meta_assets_upload_image", "meta_campaigns_create", "meta_adsets_create",
             "meta_creatives_create_video", "meta_ads_create", "meta_campaigns_set_status", "meta_adsets_set_status",
             "meta_ads_set_status"]
    assert len(clean_calls([{"tool": t, "arguments": {}} for t in tools], ACT)) == 9


def test_chat_tool_off_when_actions_off(monkeypatch):
    monkeypatch.setenv("ADS_ACTIONS_ENABLED", "false")
    assert proposals.for_chat("thread_1", "u", "20") == []


def test_model_shapes_are_normalised():
    out = clean_calls([
        {"tool": "meta_assets_upload_image", "arguments": {"creative": "creative_abc123"}},
        {"tool": "meta_creatives_create_image", "arguments": {
            "image_hash": [0, "entity.id"], "name": "cr",
            "object_story_spec": {"link_data": {"message": "m", "link": "https://x",
                                                "call_to_action": {"type": "SHOP_NOW", "value": {"link": "https://x"}}}}}},
        {"tool": "meta_ads_create", "arguments": {"name": "ad", "from_steps": {"creative_id": [1, "entity.id"]}}},
    ], ACT)
    assert out[1]["from_steps"] == {"image_hash": [0, "entity.id"]}
    assert {k: out[1]["arguments"][k] for k in ("message", "link")} == {"message": "m", "link": "https://x"}
    assert "object_story_spec" not in out[1]["arguments"] and "image_hash" not in out[1]["arguments"]
    assert out[2]["from_steps"] == {"creative_id": [1, "entity.id"]} and "from_steps" not in out[2]["arguments"]


def test_budgeted_campaign_gets_no_cap_bid_strategy():
    out = clean_calls([{"tool": "meta_campaigns_create", "arguments": {"name": "c", "objective": "OUTCOME_SALES", "daily_budget": 10000}},
                       {"tool": "meta_campaigns_create", "arguments": {"name": "d", "objective": "OUTCOME_SALES", "daily_budget": 10000,
                                                                       "bid_strategy": "COST_CAP"}}], ACT)
    assert out[0]["arguments"]["bid_strategy"] == "LOWEST_COST_WITHOUT_CAP"
    assert out[1]["arguments"]["bid_strategy"] == "COST_CAP"


def test_a_refusal_shows_the_platforms_own_explanation():
    from seleric_swarm.services.live_monitor import actions

    env = {"error": {"message": "Invalid parameter", "details": {"user_message": "standard enhancements has been deprecated"}}}
    assert actions._error_text(env) == "standard enhancements has been deprecated"
    assert actions._error_text({"error": {"message": "Invalid parameter", "details": None}}) == "Invalid parameter"


def test_calls_from_report_budget_in_paise():
    out = proposals.calls_from_report(
        {"entity": "TH-1", "field": "daily budget", "current": 3000, "proposed": 2400, "condition": "", "reason": "x"},
        "camp_1")
    assert out == [{"tool": "meta_campaigns_update_budget", "arguments": {"campaign_id": "camp_1", "daily_budget": 240000}}]


def test_calls_from_report_zero_budget_is_a_pause():
    """Campaign briefs write pause as ₹0; Meta refuses a zero budget, so Approve maps it to set_status PAUSED."""
    out = proposals.calls_from_report(
        {"entity": "TH-284-CRABDASH TOY-1DEC", "field": "daily budget", "current": 4000, "proposed": 0,
         "condition": "", "reason": "Spend ratio exceeded the limit"}, "camp_crab")
    assert out == [{"tool": "meta_campaigns_set_status", "arguments": {"campaign_id": "camp_crab", "status": "PAUSED"}}]
    assert proposals._pause_call(out) is True


def test_calls_from_report_status_from_reason():
    out = proposals.calls_from_report(
        {"entity": "TH-1", "field": "status", "current": None, "proposed": None, "condition": "", "reason": "Pause it"},
        "camp_1")
    assert out[0]["arguments"]["status"] == "PAUSED"


def test_calls_from_report_rejects_unknown_field():
    with pytest.raises(ProposalError, match="only daily budget"):
        proposals.calls_from_report(
            {"entity": "TH-1", "field": "bid", "current": 1, "proposed": 2, "condition": "", "reason": ""}, "1")


@pytest.mark.asyncio
async def test_approve_report_already_paused_skips_meta(monkeypatch):
    """Needs-you pause when the campaign is already PAUSED: executed, no propose/approve write."""
    monkeypatch.setenv("ADS_APPROVERS", "a@x.com")
    calls = {"propose": 0, "approve": 0}

    async def resolve(client, account_id, entity):
        return {"id": "c1", "status": "PAUSED", "name": entity}

    async def propose(*_a, **_k):
        calls["propose"] += 1
        return {}

    async def approve(*_a, **_k):
        calls["approve"] += 1
        return {"status": "executed"}

    class FakeConn:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def execute(self, *a, **k):
            m = type("M", (), {"mappings": lambda self: type("F", (), {"first": lambda self: None})()})()
            return m

    class FakeEngine:
        def begin(self): return FakeConn()

    async def nothing_live(*_a):  # the fresh read sees no campaign by this name: the older path decides
        return {"meta_campaigns_list": {"rows": {}, "names": {}}}

    monkeypatch.setattr(proposals, "resolve_campaign", resolve)
    monkeypatch.setattr(proposals, "fresh_live", nothing_live)
    monkeypatch.setattr(proposals, "propose", propose)
    monkeypatch.setattr(proposals, "match_pending", lambda *a, **k: None)
    monkeypatch.setattr("seleric_swarm.services.live_monitor.actions.approve", approve)
    monkeypatch.setattr(store, "engine", FakeEngine)
    monkeypatch.setattr(store, "add_activity", lambda *a, **k: None)

    bot = {"bot_id": "bot_1", "name": "Campaign Execution", "limits": {"max_pending_proposals": 5}}
    run = {"run_id": "run_1", "report": {"proposals": [
        {"entity": "TH-284-CRABDASH TOY-1DEC", "field": "status", "current": None, "proposed": None,
         "condition": "", "reason": "Review the proposed pause for approval"}]}}
    out = await proposals.approve_report_proposal(None, bot, run, 0, "a@x.com", "act_1")
    assert out["status"] == "executed" and out.get("already") is True
    assert calls == {"propose": 0, "approve": 0}


def test_auto_apply_on():
    assert proposals.auto_apply_on({"limits": {"auto_apply": 1}}) is True
    assert proposals.auto_apply_on({"limits": {"auto_apply": 0}}) is False
    assert proposals.auto_apply_on({}) is False


def test_campaign_id_from_key():
    assert proposals._campaign_id_from_key("campaign_id=123,account_id=act") == "123"
    assert proposals._campaign_id_from_key("id=99") == "99"
    assert proposals._campaign_id_from_key("name=x") is None


@pytest.mark.asyncio
async def test_maybe_auto_apply_skips_when_off(monkeypatch):
    monkeypatch.setenv("ADS_ACTIONS_ENABLED", "true")
    filed = {"status": "awaiting_approval", "request_id": "lar_1"}
    out = await proposals.maybe_auto_apply(None, {"bot_id": "bot_1", "limits": {"auto_apply": 0}}, "run_1", filed)
    assert out is filed


@pytest.mark.asyncio
async def test_maybe_auto_apply_runs_approve(monkeypatch):
    monkeypatch.setenv("ADS_ACTIONS_ENABLED", "true")
    calls = []

    async def approve(client, request_id, user, bot_id=None):
        calls.append((request_id, user, bot_id))
        return {"status": "executed", "summary": "ok", "error": None}

    monkeypatch.setattr("seleric_swarm.services.live_monitor.actions.approve", approve)
    monkeypatch.setattr("seleric_swarm.services.live_monitor.actions.actions_enabled", lambda: True)

    class FakeConn:
        def __enter__(self): return self
        def __exit__(self, *a): pass

    class FakeEngine:
        def begin(self): return FakeConn()

    monkeypatch.setattr(proposals.store, "engine", FakeEngine)
    monkeypatch.setattr(proposals.store, "add_activity", lambda *a, **k: None)

    filed = {"status": "awaiting_approval", "request_id": "lar_1", "message": "wait"}
    bot = {"bot_id": "bot_1", "limits": {"auto_apply": 1}}

    async def hold(why):
        return why

    monkeypatch.setattr(proposals, "auto_hold", lambda *a: hold("data is not fresh enough to act on: x"))
    out = await proposals.maybe_auto_apply(None, bot, "run_1", filed)
    assert calls == [] and out["status"] == "awaiting_approval" and out["auto_apply"]["status"] == "held"

    monkeypatch.setattr(proposals, "auto_hold", lambda *a: hold(None))
    out = await proposals.maybe_auto_apply(None, bot, "run_1", filed)
    assert calls == [("lar_1", "bot:bot_1:auto", "bot_1")]
    assert out["status"] == "executed"
    assert "Auto-applied" in out["message"]


def test_stale_sources_fails_closed():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from seleric_swarm.services.bots import plan

    now = datetime(2026, 12, 10, 16, 10, tzinfo=ZoneInfo("Asia/Kolkata"))
    src = lambda v, at: {"view": v, "coverage": {"data_reaches": at}}
    limits = {"commerce": 180, "paid_media_hourly": 120}
    assert plan.stale_sources([src("commerce", "2026-12-10 15:17"), src("paid_media_hourly", "2026-12-10 15:56")], now, limits) == []
    why = plan.stale_sources([src("commerce", "2026-12-10 15:17"), src("paid_media_hourly", "2026-12-10 11:00")], now, limits)
    assert len(why) == 1 and "paid_media_hourly" in why[0] and "310 min" in why[0]
    assert plan.stale_sources([src("commerce", "2026-12-10 15:17")], now, limits) == ["paid_media_hourly: no coverage reading"]


@pytest.mark.asyncio
async def test_auto_hold_scope_freshness_and_limits(monkeypatch):
    from datetime import UTC, datetime, timedelta

    from seleric_swarm.services.live_monitor.config import TenantActions

    tenant = type("T", (), {"actions": TenantActions(budget_step_pct=20, min_daily_budget_minor=50000,
                                                       min_hours_between_changes=3,
                                                       max_data_age_minutes={"paid_media_hourly": 120})})()
    monkeypatch.setattr("seleric_swarm.services.live_monitor.config.meta_tenant", lambda brand: tenant)
    reach = {"at": datetime.now(UTC)}

    class Client:
        async def raw(self, tool, args):
            at = reach["at"].astimezone(proposals.IST).strftime("%Y-%m-%d %H:%M")
            return {"sources": [{"view": "paid_media_hourly", "coverage": {"data_reaches": at}}]}

    old = (datetime.now(UTC) - timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%S%z")

    async def fresh_live(client, account_id):
        return {proposals.live_state.CAMPAIGNS: {"names": {"id=111": "TH-1"},
                "rows": {"id=111": {"daily_budget": 4000.0, "updated_time": old}}}}

    monkeypatch.setattr(proposals, "fresh_live", fresh_live)
    monkeypatch.setattr(proposals, "owned_elsewhere", lambda bot: {})
    bot = {"bot_id": "b", "brand_id": 20}
    budget = lambda paise: [{"tool": "meta_campaigns_update_budget", "arguments": {"campaign_id": "111", "daily_budget": paise}}]
    assert await proposals.auto_hold(Client(), bot, "act", budget(360000)) is None  # 10 % cut, fresh data
    assert "20%" in await proposals.auto_hold(Client(), bot, "act", budget(200000))
    assert "raises wait" in await proposals.auto_hold(Client(), bot, "act", budget(420000))  # +5 %: a person decides
    assert "only campaign" in await proposals.auto_hold(Client(), bot, "act", [{"tool": "meta_campaigns_create", "arguments": {}}])
    assert "not active" in await proposals.auto_hold(Client(), bot, "act", [
        {"tool": "meta_campaigns_set_status", "arguments": {"campaign_id": "999", "status": "PAUSED"}}])
    reach["at"] = datetime.now(UTC) - timedelta(hours=4)
    assert "not fresh" in await proposals.auto_hold(Client(), bot, "act", budget(360000))


@pytest.mark.asyncio
async def test_auto_execute_applies_only_cuts_and_pauses(monkeypatch):
    monkeypatch.setattr("seleric_swarm.services.live_monitor.actions.actions_enabled", lambda: True)
    seen = []

    async def approve_report(client, bot, run, index, approver, account_id, auto=False):
        seen.append((index, auto))
        if index == 1:
            raise proposals.ProposalError("data is not fresh enough to act on: x")
        return {"status": "executed"}

    class FakeConn:
        def __enter__(self): return self
        def __exit__(self, *a): pass

    held = []
    monkeypatch.setattr(proposals, "approve_report_proposal", approve_report)
    monkeypatch.setattr(proposals, "owned_elsewhere", lambda bot: {})
    monkeypatch.setattr(proposals.store, "engine", lambda: type("E", (), {"begin": lambda self: FakeConn()})())
    monkeypatch.setattr(proposals.store, "add_activity", lambda *a, **k: held.append(k["summary"]))
    run = {"run_id": "r", "report": {"proposals": [
        {"entity": "A", "field": "daily budget", "current": 3000, "proposed": 2500},   # cut
        {"entity": "B", "field": "status", "action": "pause"},                       # pause, held by the gate
        {"entity": "C", "field": "daily budget", "current": 3000, "proposed": 3300},   # raise: never
        {"entity": "D", "field": "status", "action": "resume"},                      # resume: never
        {"entity": "Account", "field": ""}]}}
    off = await proposals.auto_execute({"bot_id": "b", "limits": {"auto_apply": 0}}, run, "act", client=object())
    assert off == [] and seen == []
    out = await proposals.auto_execute({"bot_id": "b", "limits": {"auto_apply": 1}}, run, "act", client=object())
    assert seen == [(0, True), (1, True)]
    assert [o["status"] for o in out] == ["executed", "held"] and held == ["B: data is not fresh enough to act on: x"]


@pytest.mark.asyncio
async def test_auto_approval_of_a_report_cut_must_pass_the_gate(monkeypatch):
    calls = {"propose": 0, "approve": 0}

    async def resolve(client, account_id, entity):
        return {"id": "c1", "status": "ACTIVE", "name": entity}

    async def propose(*_a, **_k):
        calls["propose"] += 1
        return {"status": "awaiting_approval", "request_id": "lar_1"}

    async def approve(client, request_id, who, bot_id=None):
        calls["approve"] += 1
        calls["who"] = who
        return {"status": "executed"}

    async def nothing_live(*_a):
        return {"meta_campaigns_list": {"rows": {}, "names": {}}}

    class FakeConn:
        def __enter__(self): return self
        def __exit__(self, *a): pass

    hold = {"why": "budget raises wait for a person; only cuts and pauses run on their own"}

    async def auto_hold(*_a):
        return hold["why"]

    monkeypatch.setattr(proposals, "resolve_campaign", resolve)
    monkeypatch.setattr(proposals, "fresh_live", nothing_live)
    monkeypatch.setattr(proposals, "propose", propose)
    monkeypatch.setattr(proposals, "auto_hold", auto_hold)
    monkeypatch.setattr(proposals, "match_pending", lambda *a, **k: None)
    monkeypatch.setattr(proposals, "_record_taken", lambda *a, **k: None)
    monkeypatch.setattr("seleric_swarm.services.live_monitor.actions.approve", approve)
    monkeypatch.setattr(store, "engine", lambda: type("E", (), {"begin": lambda self: FakeConn()})())
    monkeypatch.setattr(store, "add_activity", lambda *a, **k: None)
    bot = {"bot_id": "bot_1", "name": "Campaign Execution", "brand_id": 20, "limits": {"auto_apply": 1}}
    run = {"run_id": "run_1", "report": {"proposals": [
        {"entity": "TH-1", "field": "daily budget", "current": 3000, "proposed": 2700}]}}
    with pytest.raises(proposals.ProposalError, match="raises wait"):
        await proposals.approve_report_proposal(None, bot, run, 0, "", "act_1", auto=True)
    assert calls["propose"] == 0 and calls["approve"] == 0
    hold["why"] = None
    out = await proposals.approve_report_proposal(None, bot, run, 0, "", "act_1", auto=True)
    assert out["status"] == "executed" and calls["who"] == "bot:bot_1:auto"


@pytest.mark.asyncio
async def test_chat_filed_changes_never_auto_apply(monkeypatch):
    applied = []

    async def propose(*_a, **_k):
        return {"status": "awaiting_approval", "request_id": "lar_1"}

    async def maybe(client, bot, run_id, out, *a):
        applied.append(run_id)
        return out

    monkeypatch.setattr(proposals, "propose", propose)
    monkeypatch.setattr(proposals, "maybe_auto_apply", maybe)
    bot = {"bot_id": "b", "limits": {"auto_apply": 1}}
    for requested_by, run_id in (("chat:u1", None), (None, "run_1")):
        tool = proposals.build(bot, run_id, "act", client_factory=lambda: None, requested_by=requested_by)[0]
        await tool(None, [{"tool": "meta_campaigns_set_status", "arguments": {}}], "s", "r")
    assert applied == ["run_1"]
