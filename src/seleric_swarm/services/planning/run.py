"""Shadow business planner: collect the facts, decide, record. It applies nothing and can call no tool that would.

    python -m seleric_swarm.services.planning.run --brand 20 [--dry-run] [--scheduled]

``--dry-run`` writes nothing. ``--scheduled`` runs only when BUSINESS_PLANNER_ENABLED=true (off by default).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import Connection, text

from seleric_swarm.services.live_monitor import store as live_store
from seleric_swarm.services.live_monitor.config import meta_tenant
from seleric_swarm.services.live_monitor.core.model import Entity, Snapshot
from seleric_swarm.services.mcp_query import row_date
from seleric_swarm.services.planning import records, store
from seleric_swarm.services.planning.decide import decide
from seleric_swarm.services.planning.meters import IST, economics, num

EDITS = ("status_changes", "budget_changes", "bid_strategy_changes")
BUDGET_LEVELS = ("campaign", "adset")  # what can hold a daily budget; an ad paused below it is not an edit to that budget
COMPANY = {"net_sales": "net_sales", "returns": "returns_closed", "net_cogs": "net_cogs", "ad_spend": "ad_spend_pnl",
           "adjustments": "platform_adjustments", "net_profit": "net_profit", "orders": "orders", "gross_sales": "gross_sales"}


def _findings(conn: Connection, brand_id: int, actions: list[str]) -> dict[str, list[str]]:
    """Campaigns with an open finding that offers a budget change, and those findings. Rules may disagree on direction,
    so every budget is judged both ways on its own orders and contribution."""
    out: dict[str, list[str]] = {}
    for r in conn.execute(text(
            """SELECT finding_id, COALESCE(diagnosis->'entity'->>'campaign_id', entity_id) AS cid FROM monitor.findings
               WHERE brand_id = :b AND state <> 'resolved' AND diagnosis->>'live' = 'true'
                 AND EXISTS (SELECT 1 FROM jsonb_array_elements(diagnosis->'actions') a WHERE a->>'id' = ANY(:acts))
               ORDER BY finding_id"""), {"b": brand_id, "acts": actions}).mappings():
        out.setdefault(str(r["cid"]), []).append(r["finding_id"])
    return out


def budget_owners(snap: Snapshot, campaign_id: str) -> list[Entity]:
    """Whatever holds the daily budget: the campaign, or else each of its running ad sets."""
    campaign = snap.get(campaign_id)
    if campaign is None or campaign.attrs.get("daily_budget"):
        return [campaign] if campaign else []
    return [e for e in snap.at("adset") if e.campaign_id == campaign_id and e.attrs.get("daily_budget") and snap.deliverable(e)]


async def collect(reader: records.Reader, conn: Connection, objectives: records.Objectives, brand_id: int, as_of: date) -> dict[str, Any]:
    """Everything the decision rests on, as plain JSON. Complete days only, so running again on the same facts gives the
    same snapshot."""
    policy, (scenario, goal) = objectives.policy, objectives.active_goal
    end = as_of - timedelta(days=1)
    econ = end - timedelta(days=policy.economics_days - 1)
    inputs = store.read_inputs(conn, brand_id, objectives, as_of)
    tenant = meta_tenant(brand_id)
    if tenant is None:
        raise RuntimeError(f"brand {brand_id} has no Meta account")
    snap = Snapshot.from_json(live_store.get_state(conn, tenant.tenant_id, "snapshot"))
    found = _findings(conn, brand_id, [*policy.raise_options, *policy.lower_options])
    reader.evidence += [f"live monitor snapshot {snap.fetched_at.isoformat(timespec='minutes')}"]

    # --- company by day: website and marketplace apart
    start = end - timedelta(days=policy.forecast_history_days)
    if goal.approval.get("start"):
        start = min(start, date.fromisoformat(str(goal.approval["start"])))
    daily: dict[str, dict[str, dict[str, float]]] = {"company": {}, "website": {}, "marketplace": {}}
    for r in await reader.rows(brand_id, list(COMPANY.values()), start, end, by=("channel",), granularity="day"):
        channel = str(r.get("channel") or r.get("finance_channel"))
        for part in ("company", "marketplace" if channel in goal.marketplace_channels else "website"):
            into = daily[part].setdefault(str(row_date(r)), {})
            for key, metric in COMPANY.items():
                into[key] = round(into.get(key, 0.0) + num(r, metric), 2)
    site = [v for d, v in daily["website"].items() if d >= econ.isoformat()]
    web = {k: sum(r[k] for r in site) for k in ("gross_sales", "net_sales", "orders")}
    cvr = (await reader.rows(brand_id, ["conversion_rate"], econ, end))[0]
    levers = {"conversion": num(cvr, "conversion_rate") or None, "order_value": web["gross_sales"] / web["orders"] if web["orders"] else None,
              "realisation": web["net_sales"] / web["gross_sales"] if web["gross_sales"] else None}

    # --- Meta, and each budget a finding points at
    src = objectives.agents["A06"].sources["outcome"]
    account = economics((await reader.rows(brand_id, src.metrics, econ, end, where=src.where))[0])
    campaigns: dict[str, dict[str, Any]] = {}
    holders = {e.id: (e, cid) for cid in found for e in budget_owners(snap, cid)}
    for level in BUDGET_LEVELS:
        ids = [i for i, (e, _) in holders.items() if e.level == level]
        if not ids:
            continue
        dim = f"{level}_id"
        rows = await reader.rows(brand_id, src.metrics, econ, end, by=(dim,), where={**src.where, dim: ids})
        sold = await reader.rows(brand_id, ["units_sold"], econ, end, by=(dim, "sku"), where={dim: ids})
        for r in rows:
            e, cid = holders[str(r[dim])]
            units = {str(u["sku"]): num(u, "units_sold") for u in sold if u[dim] == r[dim] and u["sku"]}
            all_units, eco = sum(units.values()), economics(r)
            campaigns[e.id] = {
                "campaign_id": cid, "name": e.name, "budget": float(e.attrs["daily_budget"]) / 100, "findings": found[cid], **eco,
                "wait": "launched less than 72 hours ago" if e.created_at is not None and datetime.now(IST) - e.created_at < timedelta(hours=policy.cooldown_hours) else None,
                "units": {s: n / eco["orders"] for s, n in units.items() if eco["orders"] and n >= policy.min_sku_share * all_units}}
    # An edit restarts the wait as a launch does. Edits are counted by day, so the wait may run up to a day long.
    since = as_of - timedelta(days=-(-policy.cooldown_hours // 24))
    rows = await reader.rows(brand_id, list(EDITS), since, as_of, by=("campaign_id", "entity_type"), where={"campaign_id": list(found)}) if found else []
    edited = {str(r["campaign_id"]) for r in rows if str(r.get("entity_type")).lower() in BUDGET_LEVELS and any(num(r, m) for m in EDITS)}
    for c in campaigns.values():
        c["wait"] = c["wait"] or ("edited in the last 72 hours" if c["campaign_id"] in edited else None)
    omitted = [{"name": getattr(snap.get(cid), "name", cid), "why": "no running daily budget found"} for cid in found if not budget_owners(snap, cid)]
    omitted += [{"name": e.name, "why": "no Meta orders or spend in the period"} for i, (e, _) in holders.items() if i not in campaigns]
    skus = sorted({s for c in campaigns.values() for s in c["units"]})
    stock: dict[str, float] = {}
    demand: dict[str, float] = {}
    if skus:
        # The stock view dates a SKU by its last movement, so the range has to reach back to the oldest one.
        stock = {r["sku"]: num(r, "available_units") for r in await reader.rows(brand_id, ["available_units"], date(2020, 1, 1), as_of, by=("sku",), where={"sku": skus})}
        demand = {r["sku"]: num(r, "units_sold") / policy.economics_days for r in await reader.rows(brand_id, ["units_sold"], econ, end, by=("sku",), where={"sku": skus})}

    facts: dict[str, Any] = {
        "as_of": as_of, "brand_id": brand_id, "scenario": scenario, "records_version": objectives.version,
        "goal": goal.model_dump(mode="json"), "policy": policy.model_dump(mode="json"),
        "house": {"step_pct": int(tenant.actions.budget_step_pct), "max_daily_budget": int(tenant.actions.max_daily_budget_minor) / 100},
        "known": store.known(inputs), "cash": store.dated(inputs, "cash_balance"),
        "input_ids": sorted(i for x in inputs for i in (x["id"], *(e["id"] for e in x["entries"])) if i),
        "daily": daily, "levers": levers, "account": account, "campaigns": campaigns, "omitted": omitted, "stock": stock, "demand": demand,
    }
    return json.loads(json.dumps({k: {str(d): v for d, v in facts[k].items()} if k == "cash" else facts[k] for k in facts}, default=str))


async def run(brand_id: int, dry_run: bool, *, reader: records.Reader | None = None, as_of: date | None = None) -> dict[str, Any]:
    reader, now = reader or records.Reader(), datetime.now(IST)
    engine = live_store.engine()
    try:
        objectives = await records.load(reader)
        with engine.connect().execution_options(postgresql_readonly=True) as conn:
            snap = await collect(reader, conn, objectives, brand_id, as_of or now.date())
    finally:
        await reader.aclose()
    plan = decide(snap)
    if not dry_run:
        with engine.begin() as conn:
            store.save_plan(conn, brand_id, plan, snap, {"queries": reader.evidence, "collected_at": now.isoformat(), "planner": "phase-2"})
    return plan


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--brand", type=int, required=True)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--scheduled", action="store_true")
    a = p.parse_args()
    if a.scheduled and os.getenv("BUSINESS_PLANNER_ENABLED", "").lower() != "true":
        print("planner schedule is off (BUSINESS_PLANNER_ENABLED)")
        return
    print(json.dumps(asyncio.run(run(a.brand, a.dry_run)), indent=2, default=str))


if __name__ == "__main__":
    main()
