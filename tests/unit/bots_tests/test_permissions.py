"""D-274 bot permission settings: modes, allow/ask/deny rules, managed rules, precedence."""

import pytest

from seleric_swarm.services.bots import permissions

PAUSE = {"tool": "meta_campaigns_set_status", "arguments": {"campaign_id": "1", "status": "PAUSED"}}
ACTIVE = {"tool": "meta_campaigns_set_status", "arguments": {"campaign_id": "1", "status": "ACTIVE"}}
BUDGET = {"tool": "meta_campaigns_update_budget", "arguments": {"campaign_id": "1", "daily_budget": 150000}}
LAUNCH = [{"tool": "meta_assets_upload_image", "arguments": {"creative": "k"}},
          {"tool": "meta_campaigns_create", "arguments": {"name": "x"}}, ACTIVE]


@pytest.fixture(autouse=True)
def no_managed(monkeypatch, tmp_path):
    monkeypatch.setattr(permissions, "MANAGED_FILE", tmp_path / "permissions.yaml")
    permissions.managed.cache_clear()
    yield
    permissions.managed.cache_clear()


def bot(**perms):
    return {"permissions": perms}


def test_default_is_ask():
    assert permissions.decide({}, [PAUSE])[0] == "ask"


def test_auto_edits_runs_changes_but_not_launches():
    b = bot(mode="auto_edits")
    assert permissions.decide(b, [PAUSE, BUDGET])[0] == "allow"
    verdict, why = permissions.decide(b, LAUNCH)
    assert verdict == "ask" and "meta_assets_upload_image" in why


def test_auto_all_and_plan():
    assert permissions.decide(bot(mode="auto_all"), LAUNCH)[0] == "allow"
    assert permissions.decide(bot(mode="plan"), [PAUSE])[0] == "deny"


def test_rules_narrow_by_argument_and_deny_wins():
    b = bot(mode="ask", allow=["meta_campaigns_set_status(status=PAUSED)"])
    assert permissions.decide(b, [PAUSE])[0] == "allow"
    assert permissions.decide(b, [ACTIVE])[0] == "ask"
    assert permissions.decide(b, [{**PAUSE, "arguments": {"status": "paused"}}])[0] == "allow"  # model-written case
    b = bot(mode="auto_all", ask=["meta_campaigns_update_budget"], deny=["meta_campaigns_set_status(status=ACTIVE)"])
    assert permissions.decide(b, [BUDGET])[0] == "ask"
    assert permissions.decide(b, [PAUSE, ACTIVE]) == ("deny", "step 2 (meta_campaigns_set_status): rule deny: "
                                                               "meta_campaigns_set_status(status=ACTIVE)")


def test_managed_rules_cannot_be_loosened():
    permissions.MANAGED_FILE.write_text("deny:\n  - meta_campaigns_create\n")
    permissions.managed.cache_clear()
    b = bot(mode="auto_all", allow=["meta_campaigns_create"])
    assert permissions.decide(b, LAUNCH)[1].endswith("managed rule deny: meta_campaigns_create")


@pytest.mark.parametrize("bad", [{"mode": "yolo"}, {"allow": ["not_a_tool"]}, {"deny": ["meta_ads_create(status)"]},
                                 {"ask": ["meta_ads_create(status=PAUSED"]}, {"extra": []}])
def test_check_refuses_bad_settings(bad):
    with pytest.raises(permissions.RuleError):
        permissions.check(bad)


def test_check_normalises():
    assert permissions.check({"mode": "auto_edits", "allow": [" meta_ads_set_status ", "", "meta_ads_set_status"]}) == {
        "mode": "auto_edits", "allow": ["meta_ads_set_status"], "ask": [], "deny": []}


@pytest.mark.asyncio
async def test_plan_mode_refuses_the_bot_but_not_a_persons_click():
    from seleric_swarm.services.bots import proposals

    class Reached(Exception):
        pass

    def engine():
        raise Reached
    b = {"bot_id": "bot_1", "permissions": {"mode": "plan"}, "limits": {"max_pending_proposals": 5}}
    call = [{"tool": "meta_campaigns_set_status", "arguments": {"campaign_id": "1", "status": "PAUSED"}}]
    with pytest.raises(proposals.ProposalError, match="plan mode"):
        await proposals.propose(object(), b, "run_1", "act_1", call, "Pause", "why", engine=engine)
    with pytest.raises(Reached):  # past the permission gate
        await proposals.propose(object(), b, "run_1", "act_1", call, "Pause", "why", engine=engine, by_person=True)
