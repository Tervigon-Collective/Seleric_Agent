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


def test_build_skips_chat_and_keeps_code_checks_when_extraction_fails():
    class RT:
        settings = None
    assert asyncio.run(report.build(RT(), {"trigger_kind": "chat"}, "hi", [])) is None
    report_ = asyncio.run(report.build(RT(), {"trigger_kind": "cron"}, "**x**", []))
    assert report_ == {"version": 1, "eda_checks": [], "extract_failed": True}


def test_extraction_is_retried_once_after_a_timeout():
    from types import SimpleNamespace

    calls = []

    class LLM:
        async def complete_structured(self, req, schema):
            calls.append(1)
            if len(calls) == 1:
                raise TimeoutError("Request timed out.")
            return SimpleNamespace(value=schema(headline="ok", proposals=[{"entity": "A", "action": "pause"}]))

    rt = SimpleNamespace(settings=None, llm=LLM())
    got = asyncio.run(report.build(rt, {"trigger_kind": "cron"}, "**ok**", []))
    assert len(calls) == 2 and got["proposals"][0]["action"] == "pause"


def test_decision_list_is_read_in_code():
    answer = ("**Hold the reserve.**\n\n- Net-sales forecast ₹1,08,145\n\nDecisions this hour:\n"
              "- Account — keep — daily budget ₹— → keep\n"
              "- TH-474-SOFASEATCOVER-26NOV — watch (ads stopped delivering) — daily budget ₹5,600 → keep\n"
              "- **DOG HARNESS-CTL-3DEC** — reduce — daily budget ₹5,600 → ₹3,000\n"
              "- TH-1 — pause — daily budget ₹3,000 → ₹0 — losing money\n\n"
              "OUTCOME: action_needed — x")
    got = report.decision_list(answer)
    assert [(d["entity"], d["action"], d["current"], d["proposed"]) for d in got] == [
        ("Account", "keep", None, None), ("TH-474-SOFASEATCOVER-26NOV", "watch", 5600.0, None),
        ("DOG HARNESS-CTL-3DEC", "reduce", 5600.0, 3000.0), ("TH-1", "pause", 3000.0, "PAUSED")]
    assert got[3]["field"] == "status" and got[3]["reason"] == "losing money"
    assert got[2]["reason"] == "reduce"  # D-280: the why, else the action
    resume = report.decision_list("Decisions this hour:\n- X — resume — daily budget ₹3,000 → ₹3,000 — ads back on\n")
    assert resume == [{"entity": "X", "action": "resume", "field": "status", "current": 3000.0,
                       "proposed": "ACTIVE", "condition": "", "reason": "ads back on"}]
    assert report.decision_list("No list here.") is None


def test_code_read_decisions_survive_a_failed_extraction():
    class RT:
        settings = None
    out = asyncio.run(report.build(RT(), {"trigger_kind": "cron"}, "x\n\nDecisions this hour:\n- A — keep — daily budget ₹3,000 → keep", []))
    assert out["extract_failed"] and out["proposals"][0]["current"] == 3000.0


def test_enforce_signals_adds_reduce_and_drops_seen_changes():
    camps = [{"name": "TH-1", "channel": "Meta", "signal": "Reduce", "budget": "₹3,000/day"},
             {"name": "TH-2", "channel": "Meta", "signal": "Fund first", "budget": "₹5,000/day"},
             {"name": "G-1", "channel": "Google", "signal": "Reduce", "budget": "—"}]
    answer = ("**Hold.**\n\nDecisions this hour:\n- Account — keep — daily budget ₹— → keep\n"
              "- TH-2 — increase — daily budget ₹4,000 → ₹5,000\n\nOUTCOME: action_needed — x")
    out, notes = report.enforce_signals(answer, camps)
    got = report.decision_list(out)
    assert [(d["entity"], d["action"]) for d in got] == [("Account", "keep"), ("TH-1", "reduce")]
    assert got[1]["current"] == 3000.0 and out.endswith("OUTCOME: action_needed — x") and len(notes) == 2
    assert report.enforce_signals("no list", camps) == ("no list", [])


def test_enforce_signals_sizes_every_reduce_to_one_step():
    camps = [{"name": "A", "channel": "Meta", "signal": "Reduce", "budget": "₹3,600/day"},
             {"name": "B", "channel": "Meta", "signal": "Reduce", "budget": "₹3,000/day"},
             {"name": "C", "channel": "Meta", "signal": "Reduce", "budget": "₹4,200/day"}]
    answer = ("Decisions this hour:\n- A — reduce — daily budget ₹3,600 → ₹2,500 — ₹1,083 loss\n"
              "- B — reduce — daily budget ₹3,000 → ₹2,500 — ₹981 loss\n")
    out, notes = report.enforce_signals(answer, camps)
    got = {d["entity"]: (d["proposed"], d["reason"]) for d in report.decision_list(out)}
    # A: 31% cut resized to 20% rounded up to ₹100 (−19%); B: −17% kept; C: added by code, sized the same way
    assert got == {"A": (2900.0, "₹1,083 loss"), "B": (2500.0, "₹981 loss"), "C": (3400.0, got["C"][1])}
    assert sum(n.startswith("Resized") for n in notes) == 1
    assert report.cut_to(3000, 20, 2800) == 2800 and report.cut_to(100, 20, 100) == 100  # the floor holds
