"""A bare bot-level Run now repeats the latest schedule (plan figures + its email); a question stays a manual run."""

from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace

from seleric_swarm.api import bots as api
from seleric_swarm.services.bots import schedule, store


def test_bare_run_now_runs_the_latest_schedule(monkeypatch):
    calls = []
    monkeypatch.setattr(store, "engine", lambda: SimpleNamespace(begin=lambda: nullcontext("conn")))
    monkeypatch.setattr(store, "get_bot", lambda conn, b: {"bot_id": b, "enabled": True})
    monkeypatch.setattr(store, "latest_schedule", lambda conn, b: "trg_1")
    monkeypatch.setattr(store, "get_trigger", lambda conn, t: {"trigger_id": t})
    monkeypatch.setattr(schedule, "run_now", lambda conn, bot, trig, who: calls.append(("schedule", trig["trigger_id"])) or {})
    monkeypatch.setattr(store, "enqueue_run", lambda conn, b, **k: calls.append(("manual", k.get("trigger_id"))) or {})
    who = SimpleNamespace(user_id="asha")
    api.start_run("bot_1", api.NewRun(kind="manual"), who)
    api.start_run("bot_1", api.NewRun(kind="manual", message="why is CPA up?"), who)
    monkeypatch.setattr(store, "latest_schedule", lambda conn, b: None)
    api.start_run("bot_1", api.NewRun(kind="manual"), who)
    assert calls == [("schedule", "trg_1"), ("manual", None), ("manual", None)]
