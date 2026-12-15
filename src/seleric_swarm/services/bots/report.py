"""D-253: a run's result as data for the Bots inbox (decisions, checks, movers), stored next to the Markdown answer.

The bot hands its result over in one typed tool call, ``submit_run_result``, at the end of a run. The tool checks it in
code before accepting it (every Reduce campaign decided, one approvable step at most, no campaign another bot
pilots) and answers with what to fix, so the model corrects itself inside the run; nothing is read back out of its
prose. Checks with a normal range still come from the run's own ``bot_eda`` bands, in code.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError
from pydantic_ai import RunContext

from seleric_swarm.agent.dependencies import SelericDeps
from seleric_swarm.agent.output import ToolResult
from seleric_swarm.services import eda
from seleric_swarm.services.bots.tracking import _rs, _squash

TOOL = "submit_run_result"
OUTCOMES = ("action_needed", "no_action", "cleared", "unverified")
ACTIONS = ("increase", "reduce", "pause", "resume", "keep", "watch")

# where_today_sits metrics the page shows, in this order, with the unit the UI formats them in
METRICS: dict[str, tuple[str, str]] = {
    "ad_spend": ("Ad spend so far", "inr"),
    "link_clicks": ("Link clicks so far", "count"),
    eda.LPV: ("Landing page views so far", "count"),
    "ctr_link": ("Link CTR", "pct"),
    "lpv_per_click": ("Landing page views per click", "pct"),
}


class Proposal(BaseModel):
    entity: str = Field(description="Campaign, ad set or ad: its exact live name as the data returns it (typos included); 'Account' for the account")
    campaign_id: str = Field("", description="The Meta campaign id when you have it")
    action: Literal["increase", "reduce", "pause", "resume", "keep", "watch", "other"] = Field(
        "other", description="increase or reduce the daily budget, pause, resume (turn on), keep as is, watch (no change "
                             "now); other only when none fits")
    field: str = Field("", description="What would change, e.g. 'daily budget' or 'status'; empty when nothing changes")
    current: float | None = Field(None, description="Live daily budget in rupees (plain number); null when unknown")
    proposed: float | None = Field(None, description="New daily budget in rupees for increase or reduce; null otherwise")
    condition: str = Field("", description="When to apply it, e.g. 'only if short-window CPA > 7-day CPA'; empty when unconditional")
    reason: str = Field("", description="One short clause with the figure behind the decision")


class Mover(BaseModel):
    entity: str = Field(description="Name as the data returns it")
    figure: str = Field("", description="Its figure as you write it, e.g. '₹1,802'")
    note: str = Field("", description="Why it matters, a short phrase")


class Check(BaseModel):
    label: str = Field(description="Short metric name without the time window, e.g. 'Impressions'")
    now: str = ""
    normal: str = Field("", description="Normal range as written; empty for '–'")
    read: str = Field("", description="One or two words: Normal, High, Low, Too early")


class RunResult(BaseModel):
    outcome: Literal["action_needed", "no_action", "cleared", "unverified"] = Field(
        description="action_needed: the data shows something a person should act on. no_action: checked, all in order. "
                    "cleared: what started this run is no longer there. unverified: you could not check (a tool failed, "
                    "data was missing); never action_needed only because a check failed")
    reason: str = Field(description="One line: why this outcome")
    headline: str = Field("", description="The answer's headline sentence, plain text")
    decisions: list[Proposal] = Field(default_factory=list, description="One per concrete decision or recommendation; empty when nothing should change")
    movers: list[Mover] = Field(default_factory=list)
    checks: list[Check] = Field(default_factory=list, description="Checks you made that the system did not already band from bot_eda")
    unverified: list[str] = Field(default_factory=list, description="Figures you could not check on live data")


def read_of(now: float, p10: float, p90: float) -> Literal["Low", "Normal", "High"]:
    return "Low" if now < p10 else "High" if now > p90 else "Normal"


def code_checks(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Banded checks from the run's latest completed bot_eda: today so far against p10 / p50 / p90 for the same hours."""
    got = [s["bands"] for s in steps if s.get("kind") == "tool_return" and s.get("bands")]
    if not got:
        return []
    out = []
    for metric, (label, unit) in METRICS.items():
        b = got[-1].get(metric) or {}
        now, p10, p90 = b.get("today_so_far"), b.get("p10"), b.get("p90")
        if None in (now, p10, p90):
            continue
        out.append({"metric": metric, "label": label, "unit": unit, "now": now, "p10": p10, "p50": b.get("p50"),
                    "p90": p90, "read": read_of(now, p10, p90)})
    return out


def _rupees(text_: str) -> float | None:
    """The first '₹1,23,456' in the text as a number; None when there is none (e.g. '₹—')."""
    at = text_.find("₹")
    digits = ""
    for ch in text_[at + 1:] if at >= 0 else "":
        if ch.isdigit():
            digits += ch
        elif ch not in ",.":
            break
    return float(digits) if digits else None


def cut_to(cur: float, step_pct: float, floor: float) -> float:
    """The lowest daily budget one approvable cut reaches: *step_pct* off the live budget, rounded up to ₹100 so the step
    stays inside the limit, never below the floor."""
    return max(floor, math.ceil(cur * (100 - step_pct) / 100 / 100) * 100)


def check_result(res: RunResult, campaigns: list[dict[str, Any]], *, step_pct: float = 20, floor: float = 100,
                 owned: Iterable[str] = ()) -> list[str]:
    """What is wrong with a submitted result, as lines the model can act on; [] when it can be recorded.

    ``campaigns``: the plan's campaign rows (name, channel, signal, budget) when the run has plan figures, else [].
    Owner rules: every Meta campaign whose signal is Reduce is decided (2026-12-07), a reduction is at most one
    approvable step (2026-12-08), a budget equal to the live one is not a change, and a campaign another bot pilots is
    left to that bot (2026-12-11)."""
    taken = {_squash(n) for n in owned}
    meta = {c["name"]: c for c in campaigns if "meta" in str(c.get("channel", "")).casefold()}
    live = {n: _rupees(str(c.get("budget", ""))) for n, c in meta.items()}
    errors, listed = [], set()
    for d in res.decisions:
        name = d.entity.strip()
        listed.add(name)
        if _squash(name) in taken:
            errors.append(f"{name}: another bot pilots this campaign and decides there; leave it out")
        cur = live.get(name)
        if d.action in ("increase", "reduce") and cur is not None and d.proposed == cur:
            errors.append(f"{name}: {_rs(cur)} is already its live daily budget; that is keep, not {d.action}")
        if d.action == "reduce" and cur:
            low = cut_to(cur, step_pct, floor)
            if low < cur and d.proposed is None:
                errors.append(f"{name}: give the proposed daily budget (one {step_pct:g}% step down is {_rs(low)})")
            elif low < cur and d.proposed < low:
                errors.append(f"{name}: {_rs(cur)} → {_rs(d.proposed)} is more than one {step_pct:g}% step; the lowest "
                              f"one approvable cut reaches is {_rs(low)}")
    for name, c in meta.items():
        if c.get("signal") == "Reduce" and name not in listed:
            errors.append(f"{name}: its plan signal is Reduce (modelled profit negative); add a reduce or pause decision")
    return errors


def as_proposal(d: Proposal) -> dict[str, Any]:
    """A decision in the shape the ledger, the inbox and report approvals read (D-274: pause and resume are status)."""
    p = d.model_dump()
    if d.action in ("pause", "resume"):
        p |= {"field": "status", "proposed": "PAUSED" if d.action == "pause" else "ACTIVE"}
    elif d.action in ("increase", "reduce") and not p["field"]:
        p["field"] = "daily budget"
    return p


def result_tool(holder: dict[str, Any], campaigns: list[dict[str, Any]], *, step_pct: float = 20, floor: float = 100,
                owned: Iterable[str] = ()) -> Any:
    """The run's ``submit_run_result`` tool. An accepted result lands in ``holder["result"]`` for the worker."""
    owned = tuple(owned)

    async def submit_run_result(ctx: RunContext[SelericDeps], result: RunResult) -> ToolResult:
        """Hand over this run's result, once, after the analysis (and any report file) is done: the outcome, the
        headline, and one decision per concrete recommendation. If it answers with problems, fix them and call it
        again. The system writes the OUTCOME line and, for a plan run, the "Decisions this hour" list from it."""
        try:
            res = result if isinstance(result, RunResult) else RunResult.model_validate(result)
        except ValidationError as exc:
            return ToolResult(success=False, error_code="invalid_result", summary=f"Not recorded: {exc}"[:1500])
        if errors := check_result(res, campaigns, step_pct=step_pct, floor=floor, owned=owned):
            return ToolResult(success=False, error_code="invalid_result",
                              summary="Not recorded. Fix these and call submit_run_result again:\n- " + "\n- ".join(errors))
        holder["result"] = res
        return ToolResult(success=True, summary=json.dumps({"recorded": True, "outcome": res.outcome,
                                                            "decisions": len(res.decisions)}))

    return submit_run_result


def build(run: dict[str, Any], result: RunResult | None, steps: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The run's report, or None for chat runs. ``result_missing`` when the bot never handed its result over."""
    if run["trigger_kind"] == "chat":
        return None
    out: dict[str, Any] = {"version": 2, "eda_checks": code_checks(steps)}
    if result is None:
        return {**out, "result_missing": True}
    return {**out, "headline": result.headline, "proposals": [as_proposal(d) for d in result.decisions],
            "movers": [m.model_dump() for m in result.movers], "checks": [c.model_dump() for c in result.checks],
            "unverified": list(result.unverified)}


def decision_lines(decisions: list[dict[str, Any]]) -> str:
    """The email's "Decisions this hour" list, written from the submitted decisions (one bullet each)."""
    out = []
    for d in decisions:
        cur, new, why = d.get("current"), d.get("proposed"), d.get("reason") or ""
        if d["action"] in ("increase", "reduce") and isinstance(cur, int | float) and isinstance(new, int | float):
            line = f"- {d['entity']} — {d['action']} — daily budget {_rs(cur)} → {_rs(new)}"
        elif d["action"] in ("keep", "watch") and isinstance(cur, int | float):
            line = f"- {d['entity']} — {d['action']} at {_rs(cur)}"
        else:
            line = f"- {d['entity']} — {d['action']}"
        out.append(line + (f" — {why}" if why else ""))
    return "\n".join(out)


def final_answer(body: str, blocks: list[str], outcome: str | None, why: str) -> str:
    """The email/page answer: the model's text, then the blocks code wrote, then the OUTCOME line the Bots page and the
    email split on (written by code from the typed result, never by the model)."""
    parts = [body.strip(), *(b.strip() for b in blocks if b and b.strip())]
    if outcome:
        parts.append(f"OUTCOME: {outcome} — {why}" if why else f"OUTCOME: {outcome}")
    return "\n\n".join(p for p in parts if p)
