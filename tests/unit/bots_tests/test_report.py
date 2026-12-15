import asyncio

from seleric_swarm.services import eda
from seleric_swarm.services.bots import report


def _steps(bands):
    return [{"kind": "tool_return", "tool": eda.TOOL, "bands": {"ad_spend": {"today_so_far": 1.0, "p10": 9.0, "p50": 9.5, "p90": 10.0}}},
            {"kind": "tool_return", "tool": eda.TOOL, "bands": bands}]


def test_code_checks_use_latest_eda_and_read_band():
    checks = report.code_checks(_steps({
        "ad_spend": {"today_so_far": 19242.0, "p10": 15568.0, "p50": 20000.0, "p90": 27755.0},
        "ctr_link": {"today_so_far": 0.02, "p10": 0.005, "p50": 0.008, "p90": 0.01},
        "link_clicks": {"today_so_far": None, "p10": 1.0, "p50": 2.0, "p90": 3.0},
    }))
    assert [(c["metric"], c["read"]) for c in checks] == [("ad_spend", "Normal"), ("ctr_link", "High")]
    assert checks[0]["unit"] == "inr" and checks[0]["p50"] == 20000.0


def test_read_of_edges_are_normal():
    assert report.read_of(10, 10, 20) == "Normal" and report.read_of(20, 10, 20) == "Normal"
    assert report.read_of(9.9, 10, 20) == "Low"


CAMPS = [{"name": "TH-1", "channel": "Meta", "signal": "Reduce", "budget": "₹3,000/day"},
         {"name": "TH-2", "channel": "Meta", "signal": "Fund first", "budget": "₹5,000/day"},
         {"name": "G-1", "channel": "Google", "signal": "Reduce", "budget": "—"}]


def _res(*decisions, outcome="action_needed"):
    return report.RunResult(outcome=outcome, reason="x", headline="Hold.", decisions=[report.Proposal(**d) for d in decisions])


def test_every_meta_reduce_campaign_must_be_decided():
    # owner 2026-12-07: the model skipped Reduce campaigns; Google campaigns are reported, not decided
    errs = report.check_result(_res({"entity": "TH-2", "action": "keep", "current": 5000}), CAMPS)
    assert len(errs) == 1 and errs[0].startswith("TH-1:") and "Reduce" in errs[0]
    assert report.check_result(_res({"entity": "TH-1", "action": "pause"}), CAMPS) == []


def test_a_cut_is_at_most_one_approvable_step():
    # owner 2026-12-08: the model cut ₹4,200 → ₹2,500, past the 20% limit
    camps = [{"name": "A", "channel": "Meta", "signal": "Reduce", "budget": "₹3,600/day"}]
    errs = report.check_result(_res({"entity": "A", "action": "reduce", "current": 3600, "proposed": 2500}), camps)
    assert len(errs) == 1 and "₹2,900" in errs[0]
    assert report.check_result(_res({"entity": "A", "action": "reduce", "current": 3600, "proposed": 2900}), camps) == []
    assert "give the proposed" in report.check_result(_res({"entity": "A", "action": "reduce"}), camps)[0]
    assert report.cut_to(3000, 20, 2800) == 2800 and report.cut_to(100, 20, 100) == 100  # the floor holds
    at_floor = [{"name": "F", "channel": "Meta", "signal": "Reduce", "budget": "₹500/day"}]
    assert report.check_result(_res({"entity": "F", "action": "reduce", "current": 500}), at_floor, floor=500) == []


def test_a_budget_already_live_is_not_a_change_and_piloted_campaigns_are_refused():
    errs = report.check_result(_res({"entity": "TH-1", "action": "pause"},
                                    {"entity": "TH-2", "action": "increase", "current": 4000, "proposed": 5000}), CAMPS)
    assert errs == ["TH-2: ₹5,000 is already its live daily budget; that is keep, not increase"]
    errs = report.check_result(_res({"entity": "TH-554-AVOCATNIPTOY-9DEC-PMF", "action": "pause"}), [],
                               owned=["TH-554-AVOCATNIPTOY-9DEC-PMF"])
    assert len(errs) == 1 and "another bot pilots" in errs[0]
    assert report.check_result(_res(outcome="no_action"), []) == []  # no plan, no decisions: fine


def test_the_tool_records_only_a_clean_result():
    held: dict = {}
    tool = report.result_tool(held, CAMPS)
    bad = asyncio.run(tool(None, _res({"entity": "TH-2", "action": "keep"})))
    assert not bad.success and "TH-1" in bad.summary and "result" not in held
    ok = asyncio.run(tool(None, {"outcome": "action_needed", "reason": "cut TH-1",
                                 "decisions": [{"entity": "TH-1", "action": "reduce", "current": 3000, "proposed": 2400}]}))
    assert ok.success and held["result"].decisions[0].proposed == 2400


def test_report_is_built_from_the_typed_result():
    assert report.build({"trigger_kind": "chat"}, None, []) is None
    assert report.build({"trigger_kind": "cron"}, None, []) == {"version": 2, "eda_checks": [], "result_missing": True}
    out = report.build({"trigger_kind": "cron"}, _res({"entity": "TH-1", "action": "pause", "current": 3000, "reason": "losing money"},
                                                    {"entity": "TH-2", "action": "reduce", "current": 5000, "proposed": 4000},
                                                    {"entity": "Account", "action": "keep"}), [])
    p = out["proposals"]
    # D-274: pause/resume are status changes, never budget moves
    assert (p[0]["field"], p[0]["proposed"]) == ("status", "PAUSED") and p[1]["field"] == "daily budget"
    assert out["headline"] == "Hold." and p[2]["action"] == "keep"


def test_decision_lines_and_answer_are_written_by_code():
    lines = report.decision_lines([{"entity": "A", "action": "reduce", "current": 3600, "proposed": 2900, "reason": "₹1,083 loss"},
                                   {"entity": "B", "action": "keep", "current": 5000, "reason": ""},
                                   {"entity": "C", "action": "pause", "current": 3000, "proposed": "PAUSED", "reason": "no ad"}])
    assert lines.splitlines() == ["- A — reduce — daily budget ₹3,600 → ₹2,900 — ₹1,083 loss", "- B — keep at ₹5,000",
                                  "- C — pause — no ad"]
    answer = report.final_answer("**Hold.**", ["**Decisions this hour**\n\n" + lines, "", "Changes this run: none"],
                                 "action_needed", "cut A")
    assert answer.splitlines()[-1] == "OUTCOME: action_needed — cut A" and answer.startswith("**Hold.**")
    assert answer.index("Decisions this hour") < answer.index("Changes this run")
    assert report.final_answer("hi", [], None, "") == "hi"  # chat: no OUTCOME line
