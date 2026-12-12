"""D-262 bot ad-change proposals: the checks that run before anything reaches the MCP or the database."""

from datetime import UTC, datetime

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


@pytest.mark.parametrize("calls", [
    [],
    [{"tool": "meta_campaigns_list", "arguments": {}}],  # a read
    [{"tool": "meta_assets_upload_image", "arguments": {}}],  # needs a file
    [{"tool": "meta_campaigns_delete", "arguments": {}}],
    [{"tool": "meta_ads_set_status", "arguments": {}}] * 7,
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
    assert store.skill_library()["meta_ads_actions"]["tools"] == [proposals.TOOL]
