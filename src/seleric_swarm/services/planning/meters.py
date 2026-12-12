"""Reads an agent's figures and returns its meter rows. The Marketing bot, its report, the API and the planner all use
this one function, so they show the same numbers. Reads only.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from seleric_swarm.services.bots import eda
from seleric_swarm.services.live_monitor.config import meta_tenant
from seleric_swarm.services.mcp_query import row_date
from seleric_swarm.services.planning import a06
from seleric_swarm.services.planning.records import Objectives, Reader

_log = logging.getLogger("seleric.planning")
IST = ZoneInfo("Asia/Kolkata")
LEVELS = ("account", "campaign", "adset", "ad")
PERIODS = ("today", "yesterday", "last_7d", "mtd", "last_30d")
TOP_ENTITIES = 20
CUBE_LAG_HOURS = 1  # the warehouse trails Meta by 40-60 minutes
FATIGUE_DAYS = 14


def num(row: dict[str, Any], key: str) -> float:
    return float(row.get(key) or 0)


def _account(brand_id: int) -> str:
    tenant = meta_tenant(brand_id)
    return tenant.account_id if tenant else ""


def period_of(name: str, now: datetime) -> a06.Period:
    yesterday = now.date() - timedelta(days=1)
    if name == "today":
        return a06.Period(name, now.date(), 1, partial=True)
    days = {"yesterday": 1, "last_7d": 7, "last_30d": 30, "mtd": yesterday.day}[name]
    return a06.Period(name, yesterday, days)


async def read(reader: Reader, objectives: Objectives, brand_id: int, *, inputs: dict[str, float | None], agent_id: str = "A06",
               level: str = "account", period: str = "last_7d", ids: list[str] | None = None, now: datetime | None = None) -> dict[str, Any]:
    """``inputs``: the hand-entered figures that are in date, by key. Without Meta's share, attainment stays unknown."""
    now = now or datetime.now(IST)
    agent, when = objectives.agents[agent_id], period_of(period, now)
    scenario, _ = objectives.active_goal
    first = when.end - timedelta(days=when.days + agent.history_days + 7)
    by = () if level == "account" else (f"{level}_id",)
    names: dict[str, str] = {}
    if by:
        src = agent.sources["delivery"]
        where = {**src.where, **({by[0]: ids} if ids else {})}
        spent = await reader.rows(brand_id, ["ad_spend"], when.end - timedelta(days=when.days - 1), when.end, by=(*by, f"{level}_name"), where=where)
        spent = sorted((r for r in spent if r.get(by[0])), key=lambda r: -num(r, "ad_spend"))[:TOP_ENTITIES]
        names = {str(r[by[0]]): str(r.get(f"{level}_name") or r[by[0]]) for r in spent}

    series: dict[str, a06.Series] = defaultdict(dict)
    fresh: dict[str, date] = {}
    hours = now.hour - CUBE_LAG_HOURS if when.partial else 24
    whole: dict[date, float] = defaultdict(float)  # activity by day over every hour, to find days with missing hours
    active_source, active_metric = agent.activity.split(".")
    for key, src in agent.sources.items():
        if level not in src.levels or (when.partial and (not src.hourly or by)) or (by and not names):
            continue
        rows = await reader.rows(brand_id, src.metrics, first, when.end, by=by, where={**src.where, **({by[0]: list(names)} if by else {})},
                                 granularity="hour" if when.partial else "day")
        for r in rows:
            stamp = str(r.get("report_hour") or r.get("report_hour.hour") or "") if when.partial else ""
            if when.partial and len(stamp) >= 13 and key == active_source:
                whole[date.fromisoformat(stamp[:10])] += num(r, active_metric)
            if when.partial and (len(stamp) < 13 or int(stamp[11:13]) >= hours):
                continue
            day = date.fromisoformat(stamp[:10] if when.partial else str(row_date(r)))
            fresh[key] = max(fresh.get(key, day), day)
            into = series[str(r.get(by[0])) if by else ""].setdefault(day, {})
            for m in src.metrics:
                if r.get(m) is not None:
                    into[f"{key}.{m}"] = into.get(f"{key}.{m}", 0.0) + float(r[m])

    if when.partial:
        src = agent.sources[active_source]
        for r in await reader.rows(brand_id, [active_metric], first, when.end - timedelta(days=1), where=src.where, granularity="day"):
            day, spent_ = date.fromisoformat(str(row_date(r))), num(r, active_metric)
            if spent_ and abs(whole[day] / spent_ - 1) > eda.COVERAGE:
                series[""].pop(day, None)  # hours are missing: not a slow day

    extra, worst = await _computed(reader, objectives, brand_id, agent_id, level, when, list(names))
    share = await share_of_goal(reader, objectives, brand_id, inputs, now.date())
    target = inputs.get("meta_monthly_profit")
    goals: a06.Anchors = {"cpa": a06.cpa_anchors(share.get("break_even_cpa"), share.get("cpa_ceiling"))}
    if level == "account" and target is not None:
        goals["net_profit"] = (None, target / a06.MONTH_DAYS)
    stamp_ = {"scenario": scenario, "records_version": objectives.version, "as_of": now.isoformat(timespec="minutes"),
              "evidence": list(reader.evidence)}
    entities = [a06.Entity(level, i, names[i], series.get(i, {}), extra.get(i, {})) for i in names] if by else \
        [a06.Entity("account", _account(brand_id), "Meta account", series.get("", {}), extra.get("", {}))]
    out = []
    for e in entities:
        rows_ = a06.meters(agent, e, when, goals, fresh_to=fresh, stamp=stamp_)
        out.append({"level": e.level, "id": e.id, "name": e.name, "meters": rows_, "composites": a06.composites(agent, rows_)})
    return {"agent": agent_id, "objective": agent.objective, "level": level, "period": period, "entities": out, "share": share,
            "worst_campaigns": worst, "coverage": a06.coverage(agent), **stamp_}


async def share_of_goal(reader: Reader, objectives: Objectives, brand_id: int, inputs: dict[str, float | None], today: date) -> dict[str, Any]:
    days = objectives.policy.economics_days
    src = objectives.agents["A06"].sources["outcome"]
    row = (await reader.rows(brand_id, src.metrics, today - timedelta(days=days), today - timedelta(days=1), where=src.where))[0]
    return a06.closure(economics(row), days, inputs.get("meta_monthly_budget"), inputs.get("meta_monthly_profit"))


def economics(r: dict[str, Any]) -> dict[str, float]:
    spend = num(r, "ssot_campaign_ad_spend")
    return {"orders": num(r, "ssot_campaign_orders"), "net_sales": num(r, "ssot_campaign_net_sales"), "spend": spend,
            "contribution": num(r, "ssot_campaign_net_profit") + spend}


async def _computed(reader: Reader, objectives: Objectives, brand_id: int, agent_id: str, level: str, when: a06.Period,
                    ids: list[str]) -> tuple[dict[str, dict[str, float | None]], list[dict[str, Any]]]:
    """Metrics that are not a ratio of daily totals, by entity id ("" = the account), and the campaigns losing most."""
    if when.partial or (level != "account" and not ids):
        return {}, []
    src, start = objectives.agents[agent_id].sources, when.end - timedelta(days=when.days - 1)
    out: dict[str, dict[str, float | None]] = defaultdict(dict)
    account = _account(brand_id)
    try:  # Meta counts people over the whole window; daily reach cannot be added up
        live = await reader.call("meta_insights_live", {
            "object_id": account, "account_id": account, "level": level, "limit": 500,
            "time_range": {"since": start.isoformat(), "until": when.end.isoformat()},
            "fields": ["reach", "frequency", *([f"{level}_id"] if level != "account" else [])]})
        for r in live.get("data") or []:
            out[str(r.get(f"{level}_id") or "")].update(reach=num(r, "reach") or None, frequency=num(r, "frequency") or None)
    except Exception:  # shown as a missing input; the other metrics do not depend on it
        _log.warning("meta_reach_unavailable", exc_info=True)

    # Two weeks of ads, for creative fatigue.
    since, where = when.end - timedelta(days=FATIGUE_DAYS - 1), {} if level == "account" else {f"{level}_id": ids}
    dims = ("ad_id", "campaign_id", *(("adset_id",) if level == "adset" else ()))
    daily = await reader.rows(brand_id, ["ad_spend", "impressions", "link_clicks"], since, when.end, by=dims, where={**src["delivery"].where, **where}, granularity="day")
    sold = await reader.rows(brand_id, ["ssot_campaign_orders"], since, when.end, by=("ad_id",), where={**src["outcome"].where, **where}, granularity="day")
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in daily:
        groups["" if level == "account" else str(r.get(f"{level}_id"))].append(r)
    for key, rows in groups.items():
        out[key]["fatigue"] = a06.fatigue(eda.fatigue(rows, sold, when.end + timedelta(days=1), top=None)[0])

    worst: list[dict[str, Any]] = []
    if level == "account":
        camps = await reader.rows(brand_id, src["outcome"].metrics, start, when.end, by=("campaign_id", "campaign_name"), where=src["outcome"].where)
        spend = sum(num(r, "ssot_campaign_ad_spend") for r in camps)
        good = sum(num(r, "ssot_campaign_ad_spend") for r in camps if num(r, "ssot_campaign_net_profit") > 0)
        out[""]["profitable_spend_share"] = good / spend if spend else None
        camps = [r for r in camps if num(r, "ssot_campaign_ad_spend")]  # returns on ended campaigns are not something to act on
        worst = [{"campaign_id": r.get("campaign_id"), "name": r.get("campaign_name"), "profit": num(r, "ssot_campaign_net_profit"),
                  "spend": num(r, "ssot_campaign_ad_spend"), "orders": num(r, "ssot_campaign_orders")}
                 for r in sorted(camps, key=lambda r: num(r, "ssot_campaign_net_profit"))[:3] if num(r, "ssot_campaign_net_profit") < 0]
    return out, worst
