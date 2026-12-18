"""Run contexts: data blocks code reads before a bot run and the record it keeps after, declared, never branched on.

A context applies when its declaration is there: ``plan`` on the trigger's config (day-plan figures, Campaign
Execution) or ``scope`` on the bot row (live state of the campaigns it pilots, Campaign Pilot). The worker runs every
context that applies through the same hooks, so a new kind of bot is a new context here, not another worker branch.
How the model reads each block lives in prompt_library/playbooks (86-bot-plan-figures, 87-bot-pilot).
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import Any

from seleric_swarm.agent import report_tools
from seleric_swarm.services.bots import decisions as ledger
from seleric_swarm.services.bots import pilot_state, plan, proposals, repeats, report

_log = logging.getLogger("seleric.bots")


@dataclass
class Prepared:
    """What a context read before the run."""

    text: str = ""
    campaigns: list[dict[str, Any]] = field(default_factory=list)  # live budgets the run result is checked against
    report: dict[str, Any] = field(default_factory=dict)  # merged into the run report
    wait: dict[str, Any] | None = None  # {"why", "delay_s", ...}: data not settled yet, requeue rather than run early
    state: dict[str, Any] = field(default_factory=dict)


class Context:
    name = ""
    opens_decisions = False  # its action_needed briefs open budget decisions on the ledger (owner 2026-12-08)

    def config(self, bot: dict[str, Any], trig: dict[str, Any] | None) -> dict[str, Any] | None:
        raise NotImplementedError

    async def prepare(self, runtime: Any, bot: dict[str, Any], run: dict[str, Any], cfg: dict[str, Any],
                      live: dict[str, Any]) -> Prepared:
        return Prepared()

    def blocks(self, run: dict[str, Any], run_report: dict[str, Any] | None) -> list[str]:
        """Written by code from data, after the model's text and before the OUTCOME line."""
        return []

    def restate(self, run_report: dict[str, Any], ctx_report: dict[str, Any], outcome: str | None,
                why: str) -> tuple[str | None, str]:
        """The verdict, restated from data this context read (before the blocks and the email are written)."""
        return outcome, why

    async def after(self, bot: dict[str, Any], run: dict[str, Any], run_report: dict[str, Any]) -> None:
        """After the run is recorded."""


class PlanFigures(Context):
    """D-276: the day plan's figures from the shared forecast store; its decision table opens budget decisions."""

    name = "plan_figures"
    opens_decisions = True

    def config(self, bot, trig):
        return ((trig or {}).get("config") or {}).get("plan")

    async def prepare(self, runtime, bot, run, cfg, live):
        from seleric_swarm.services.bots import day_forecast

        try:
            brand = str(bot["brand_id"])
            shared = await day_forecast.get_or_refresh(runtime, brand_id=brand)  # refresh-on-read; CE does not own it
            blocks, figs = await plan.build(runtime.mcp, brand, cfg, live=live, tool_fc=day_forecast.as_tool_fc(shared))
        except Exception as exc:  # no invented figures: the brief says what is missing instead
            _log.warning("bot_plan_failed run=%s", run["run_id"], exc_info=True)
            return Prepared(text=f"PLAN FIGURES: could not be computed ({type(exc).__name__}: {str(exc)[:200]}).")
        cut = (figs.get("today") or {}).get("cut")
        need = figs.get("settled_pending")
        report_tools.PDF_INSERTS.set({**report_tools.PDF_INSERTS.get(), **blocks})
        src = figs.get("forecast_source") or "forecast_metrics"
        text = (f"PLAN DAY: {plan.title_date(figs['day'], cut)}\n\nPLAN FIGURES (shared forecast [{src}]):\n\n"
                + "\n\n".join(f"{k}\n{v}" for k, v in blocks.items())
                + "\n\nALL CAMPAIGNS:\n" + plan.campaign_list(figs))
        # Owner 2026-12-17: decide on the last complete hour, no requeue. The checkpoint hour settles ~75 min after it
        # ends (commerce lag + paid-media settle), so the 20-min wait never got it; the next hourly run has it.
        if need:
            text += (f"\n\nNOTE: the {need:02d}:00 check's last hour is not settled yet; these figures run to "
                     f"{plan._hhmm(cut) if cut is not None else 'no full hour today'} (the last complete hour). Decide on "
                     f"them; the first update with data to {need:02d}:00 confirms the {need:02d}:00 check.")
        try:
            rep = await asyncio.to_thread(repeats.read, bot.get("bot_id") or "", run["run_id"], figs.get("margin"),
                                          figs.get("return_rate"), bot["brand_id"])
        except Exception:  # the brief still goes out; repeats just aren't recognised this hour
            _log.warning("bot_repeats_failed run=%s", run["run_id"], exc_info=True)
            rep = {}
        if extra := repeats.note(rep):
            text += "\n\n" + extra
        # D-281: Today › On track shows the tool-backed forecast
        return Prepared(text=text, campaigns=figs.get("campaigns") or [],
                        report={"plan": json.loads(json.dumps(plan.summary(figs), default=str)),
                                "repeats": json.loads(json.dumps(rep, default=str))})

    def restate(self, run_report, ctx_report, outcome, why):
        return repeats.restate(ctx_report.get("repeats"), run_report, outcome, why)

    def blocks(self, run, run_report):
        if run_report and run_report.get("proposals"):
            return ["**Decisions this hour**\n\n" + report.decision_lines(run_report["proposals"])]
        return []

    async def after(self, bot, run, run_report):
        # owner 2026-12-11: Campaign Execution's cuts and pauses run when auto_apply is on (auto_hold gates each)
        from seleric_swarm.exploration.space import default_meta_account_id

        await proposals.auto_execute(bot, {**run, "report": run_report}, default_meta_account_id(bot["brand_id"]) or "")


class PilotState(Context):
    """Live state of the campaigns the bot pilots, read in code and quoted by the model; what really changed after."""

    name = "pilot_state"

    def config(self, bot, trig):
        return proposals.pilot(bot) or None

    async def prepare(self, runtime, bot, run, cfg, live):
        from seleric_swarm.exploration.space import default_meta_account_id
        from seleric_swarm.services.live_monitor.mcp import McpClient

        account = default_meta_account_id(bot["brand_id"]) or ""
        client = McpClient()
        out = []
        try:
            for cid, name in (cfg.get("campaigns") or {}).items():
                try:
                    out.append(await pilot_state.block(client, bot, account, str(cid), str(name),
                                                       float(cfg.get("max_daily_budget") or 0)))
                except Exception as exc:
                    _log.warning("bot_pilot_state_failed campaign=%s", cid, exc_info=True)
                    out.append(f"LIVE STATE of {name}: could not be read ({type(exc).__name__}: {str(exc)[:160]}). Read it "
                               "yourself with the live tools before stating status, budget or spend, and say it was not "
                               "pre-read.")
        finally:
            await client.aclose()
        return Prepared(text="\n\n".join(out))

    def blocks(self, run, run_report):
        return [pilot_state.changes(run["run_id"])]  # from the log, so the email cannot claim otherwise


CONTEXTS: tuple[Context, ...] = (PlanFigures(), PilotState())


def declared(bot: dict[str, Any], trig: dict[str, Any] | None) -> list[tuple[Context, dict[str, Any]]]:
    """The contexts this run declares, with their config."""
    return [(c, cfg) for c in CONTEXTS if (cfg := c.config(bot, trig))]


def record(conn: Any, bot: dict[str, Any], run: dict[str, Any], used: list[Context], outcome: str | None,
           run_report: dict[str, Any] | None) -> None:
    """In the run's own transaction: only a context that opens decisions puts its brief on the ledger (D-274); any
    other bot's brief is advice, so Decide shows no "Bots disagree"."""
    if outcome == "action_needed" and run_report and any(c.opens_decisions for c in used):
        ledger.recommend(conn, brand_id=bot["brand_id"], bot_name=bot["name"], run_id=run["run_id"], report=run_report)
