"""Approve runs the previewed change only on the state that was previewed, and calls it done only when it reads back."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from seleric_swarm.services.live_monitor import actions as A

READ = {"tool": "get", "arguments": {"campaign_id": "1"}}


class Conn:
    """Answers the request row, the finding and the busy check; records status writes."""

    def __init__(self, busy=False, expires=5):
        self.busy, self.statuses = busy, []
        self.row = {"request_id": "r", "finding_id": "f", "action_id": "budget_down", "status": "previewed",
                    "expires_at": datetime.now(UTC) + timedelta(minutes=expires),
                    "plan": {"summary": "s", "calls": [{"tool": "set", "arguments": {}}], "read": READ,
                             "current": {"daily_budget": 100, "id": "1"}, "change": {"daily_budget": 80}}}

    def execute(self, sql, params):
        if "SET status" in str(sql):
            self.statuses.append(params["s"])
        res = MagicMock()
        res.mappings.return_value.first.return_value = self.row
        res.first.return_value = (1,) if self.busy else None
        return res


def run(monkeypatch, *, live, reply=None, **kw):
    conn, client = Conn(**kw), MagicMock()
    db = MagicMock()
    db.begin.return_value.__enter__.return_value = conn
    db.begin.return_value.__exit__.return_value = False
    monkeypatch.setattr(A.store, "engine", lambda: db)
    monkeypatch.setattr(A.store, "add_event", MagicMock())
    monkeypatch.setattr(A, "_load_finding", lambda *_: {"finding_id": "f", "state": "open", "diagnosis": {}})
    monkeypatch.setattr(A, "actions_enabled", lambda: True)
    client.call = AsyncMock(side_effect=[{"entity": {"daily_budget": v}} if v else RuntimeError("down") for v in live])
    client.raw = AsyncMock(side_effect=reply if isinstance(reply, list) else [reply])
    try:
        status = asyncio.run(A.approve(client, "r", "me"))["status"]
    except A.ActionError as exc:
        status = exc.status
    return status, client.raw.await_count, conn.statuses


def test_confirmed_by_read_back(monkeypatch):
    assert run(monkeypatch, live=["100", "80"], reply={"success": True}) == ("executed", 1, ["executing", "executed"])


@pytest.mark.parametrize("live", [["120"], [None]])
def test_a_target_that_moved_or_cannot_be_read_is_not_touched(monkeypatch, live):
    assert run(monkeypatch, live=live) == (409, 0, ["executing", "expired"])


def test_already_at_the_desired_value_is_executed_without_a_write(monkeypatch):
    """Someone else already paused / cut: live shows the change, not the previewed current — done, no Meta write."""
    assert run(monkeypatch, live=["80", "80"]) == ("executed", 0, ["executing", "executed"])


@pytest.mark.parametrize(("after", "replay", "result"), [
    ("80", {"success": True}, ("executed", 2)),  # the value shows and the platform has the result
    ("80", {"success": False}, ("unconfirmed", 2)),  # the value alone is not enough: someone else may have set it
    ("100", None, ("unconfirmed", 1)), (None, None, ("unconfirmed", 1))])
def test_a_timeout_needs_the_platforms_own_result_and_the_new_value(monkeypatch, after, replay, result):
    assert run(monkeypatch, live=["100", after], reply=[TimeoutError(), replay])[:2] == result


def test_an_accepted_change_that_does_not_show_is_unconfirmed(monkeypatch):
    assert run(monkeypatch, live=["100", "100"], reply={"success": True})[0] == "unconfirmed"


def test_a_refusal_is_failed(monkeypatch):
    assert run(monkeypatch, live=["100"], reply={"success": False, "error": {"message": "cap"}})[0] == "failed"


def test_two_changes_to_one_target_never_run_together(monkeypatch):
    assert run(monkeypatch, live=[], busy=True) == (409, 0, [])


def test_an_expired_preview_keeps_its_status(monkeypatch):
    assert run(monkeypatch, live=[], expires=-1) == (410, 0, ["expired"])
