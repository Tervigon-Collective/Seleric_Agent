"""Shadow business planner: gather the figures, compare the plans, record the decision. It applies nothing.

    python -m seleric_swarm.services.planning.run --brand 20 [--dry-run]

Company, Meta, campaign and stock figures come from the semantic layer; candidates from the live monitor's open findings;
cash, overhead and dispatch capacity from ``monitor.plan_inputs``. A missing or out-of-date figure counts as unknown.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import uuid
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import yaml
from scipy import stats
from sqlalchemy import Connection, text

from seleric_swarm.paths import repo_root
from seleric_swarm.services.live_monitor import config as live_config
from seleric_swarm.services.live_monitor import store
from seleric_swarm.services.live_monitor.adapters.meta import raise_pct
from seleric_swarm.services.live_monitor.core.model import Snapshot
from seleric_swarm.services.live_monitor.core.stats import gamma_posterior
from seleric_swarm.services.live_monitor.mcp import McpClient
from seleric_swarm.services.mcp_query import row_date
from seleric_swarm.services.planning import a06, solver

_log = logging.getLogger("seleric.planning")
IST = ZoneInfo("Asia/Kolkata")
ASSUMPTIONS = [
    "Seleric may only change Meta campaigns it created, so people would make these changes in Ads Manager.",
    "The 72-hour wait after a change counts from launch only: later edits are not visible here.",
    "Extra orders come from attributed averages, not a controlled test: treat them as scenarios.",
    "Campaigns under a month old have returns still to come, so their contribution may fall.",
    "Profit excludes only overhead: product, courier, packaging, payment fees, returns and ads are already in it.",
    "The last 7 days include returns booked in that week for older orders.",
]


def today() -> date:
    return datetime.now(IST).date()


def load_config() -> dict[str, Any]:
    return yaml.safe_load((repo_root() / "config" / "planning.yaml").read_text(encoding="utf-8"))


def read_inputs(conn: Connection, brand_id: int, cfg: dict[str, Any], today: date) -> list[dict[str, Any]]:
    """Every configured figure with its newest entry; ``current`` is False when it is missing or out of date."""
    rows = {r["key"]: r for r in conn.execute(text(
        """SELECT DISTINCT ON (key) key, value, as_of, valid_until, entered_by FROM monitor.plan_inputs
           WHERE brand_id = :b ORDER BY key, id DESC"""), {"b": brand_id}).mappings()}
    out = []
    for key, spec in cfg["inputs"].items():
        row = rows.get(key)
        out.append({"key": key, **{k: spec.get(k) for k in ("label", "unit", "owner", "help", "valid_days")},
                    "value": row and row["value"], "as_of": row and row["as_of"], "valid_until": row and row["valid_until"],
                    "entered_by": row and row["entered_by"], "current": bool(row and row["as_of"] <= today <= row["valid_until"])})
    return out


def latest_plan(conn: Connection, brand_id: int) -> dict[str, Any] | None:
    row = conn.execute(text("SELECT plan_id, verdict, body, created_at FROM monitor.plans WHERE brand_id = :b ORDER BY created_at DESC LIMIT 1"),
                       {"b": brand_id}).mappings().first()
    return dict(row) if row else None


def _shortlist(conn: Connection, brand_id: int, actions: list[str]) -> dict[str, list[str]]:
    """Campaigns with an open finding that offers a budget change, and those findings. Rules may disagree on direction,
    so every campaign is judged both ways on its own orders and contribution."""
    out: dict[str, list[str]] = {}
    for r in conn.execute(text(
            """SELECT finding_id, COALESCE(diagnosis->'entity'->>'campaign_id', entity_id) AS cid FROM monitor.findings
               WHERE brand_id = :b AND state <> 'resolved' AND diagnosis->>'live' = 'true'
                 AND EXISTS (SELECT 1 FROM jsonb_array_elements(diagnosis->'actions') a WHERE a->>'id' = ANY(:acts))
               ORDER BY finding_id"""), {"b": brand_id, "acts": actions}).mappings():
        out.setdefault(str(r["cid"]), []).append(r["finding_id"])
    return out


async def _query(client: McpClient, brand_id: int, measures: list[str], start: date, end: date, *, by: tuple[str, ...] = (),
                 where: dict[str, Any] | None = None, daily: bool = False) -> list[dict[str, Any]]:
    filters = [{"dimension": "brand_id", "operator": "equals", "values": [str(brand_id)]}]
    filters += [{"dimension": k, "operator": "equals", "values": v if isinstance(v, list) else [v]} for k, v in (where or {}).items()]
    args: dict[str, Any] = {"measures": measures, "filters": filters, "time_range": {"start": start.isoformat(), "end": end.isoformat()}, "limit": 10_000}
    if by:
        args["dimensions"] = list(by)
    if daily:
        args["granularity"] = "day"
    env = await client.call("metrics_query", args)
    parts = env.get("parts") or [env]  # measures from different views come back as separate parts
    if any(p.get("error") or p.get("rows") is None for p in parts):
        raise RuntimeError(f"metrics_query {measures}: {str(env.get('error') or parts)[:300]}")
    return [r for p in parts for r in p["rows"]]


def _num(row: dict[str, Any], key: str) -> float:
    return float(row.get(key) or 0)


def options(campaigns: dict[str, dict[str, Any]], account: dict[str, float], search: dict[str, Any], tenant: Any) -> list[solver.Option]:
    """A raise and a cut for each campaign. Small campaigns are pulled towards the account average."""
    weight, out = float(search["prior_orders"]), []
    base = {k: account[k] / account["orders"] for k in ("contribution", "net_sales")}
    cap = int(tenant.actions.max_daily_budget_minor) / 100
    for cid, c in campaigns.items():
        a, b = gamma_posterior(c["orders"], c["spend"], account["orders"] / account["spend"], weight)
        per_order = {k: (c[k] + base[k] * weight) / (c["orders"] + weight) for k in base}
        for step, pct in (("raise", raise_pct(tenant)), ("lower", -int(tenant.actions.budget_step_pct))):
            spend = c["budget"] * pct / 100
            # Bad case: a raise brings few orders; a cut loses many.
            tail = search["adverse_percentile"] if spend > 0 else 1 - search["adverse_percentile"]
            orders, bad = spend * a / b, spend * float(stats.gamma.ppf(tail, a, scale=1 / b))
            over = spend > 0 and c["budget"] + spend > cap
            why = "launched too recently to change" if c["new"] else f"the new budget would be over the {cap:,.0f} a day cap" if over else None
            out.append(solver.Option(
                campaign_id=cid, name=c["name"], step=step, findings=tuple(c["findings"]), spend=spend, orders=orders,
                sales=orders * per_order["net_sales"], profit=orders * per_order["contribution"] - spend,
                adverse=bad * per_order["contribution"] - spend, units={s: n * orders for s, n in c["units"].items()} if spend > 0 else {},
                blocked=why))
    return out


def spare_stock(available: dict[str, float], sold_per_day: dict[str, float], days: int) -> dict[str, float | None]:
    """Units left for extra orders. A SKU that still sells at zero stock is being supplied some other way: not known."""
    return {sku: None if n <= 0 and sold_per_day.get(sku) else max(n - sold_per_day.get(sku, 0) * days, 0) for sku, n in available.items()}


async def build(client: McpClient, conn: Connection, brand_id: int, *, inputs: list[dict[str, Any]], today: date,
                previous: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = load_config()
    search, end = cfg["search"], today - timedelta(days=1)
    goal_id, goal = next((k, g) for k, g in cfg["goals"].items() if g["active"])
    known = {i["key"]: i["value"] if i["current"] else None for i in inputs}
    econ = end - timedelta(days=int(search["economics_days"]) - 1)
    week = end - timedelta(days=6)
    live, _ = live_config.load()
    tenant = next(t for t in live.tenants if t.brand_id == brand_id and t.enabled)
    snap = Snapshot.from_json(store.get_state(conn, tenant.tenant_id, "snapshot"))
    found = _shortlist(conn, brand_id, [*search["raise_options"], *search["lower_options"]])

    # --- company position
    pnl = ["net_sales", "gross_sales", "orders", "net_profit"]
    co7, co28 = [(await _query(client, brand_id, pnl, s, end))[0] for s in (week, econ)]
    cvr = (await _query(client, brand_id, ["conversion_rate"], econ, end))[0]
    n28 = int(search["economics_days"])
    overhead = known["overhead_per_day"]
    position = {
        "net_sales_per_day": _num(co7, "net_sales") / 7, "net_sales_per_day_28d": _num(co28, "net_sales") / n28,
        "profit_per_day_before_overhead": _num(co7, "net_profit") / 7, "profit_per_day_before_overhead_28d": _num(co28, "net_profit") / n28,
        "lowest_bank_balance": known["lowest_bank_balance"],
        "cash_short": None if known["lowest_bank_balance"] is None else max(goal["min_bank_balance"] - known["lowest_bank_balance"], 0),
    }
    target_profit = goal["net_sales_per_day"] * goal["min_net_margin"]
    gap = solver.Gap(
        sales=max(goal["net_sales_per_day"] - position["net_sales_per_day"], 0),
        profit=max(target_profit - position["profit_per_day_before_overhead"] + (overhead or 0), 0), profit_is_minimum=overhead is None)
    values = {"conversion": _num(cvr, "conversion_rate") or None,
              "order_value": _num(co28, "gross_sales") / _num(co28, "orders") if _num(co28, "orders") else None,
              "realisation": _num(co28, "net_sales") / _num(co28, "gross_sales") if _num(co28, "gross_sales") else None}
    levers = {k: (values[k], spec["goal"], spec["owner"]) for k, spec in goal["levers"].items()}

    # --- campaigns
    meta = {"channel": "meta"}
    ssot = ["ssot_campaign_orders", "ssot_campaign_net_sales", "ssot_campaign_net_profit", "ssot_campaign_ad_spend"]

    def economics(r: dict[str, Any]) -> dict[str, float]:
        spend = _num(r, "ssot_campaign_ad_spend")
        return {"orders": _num(r, "ssot_campaign_orders"), "net_sales": _num(r, "ssot_campaign_net_sales"), "spend": spend,
                "contribution": _num(r, "ssot_campaign_net_profit") + spend}

    account = economics((await _query(client, brand_id, ssot, econ, end, where=meta))[0])
    campaigns: dict[str, dict[str, Any]] = {}
    if found:
        rows = await _query(client, brand_id, ssot, econ, end, by=("campaign_id",), where={**meta, "campaign_id": list(found)})
        sold = await _query(client, brand_id, ["units_sold"], econ, end, by=("campaign_id", "sku"), where={"campaign_id": list(found)})
        for r in rows:
            e = snap.get(str(r["campaign_id"]))
            if e is None or not e.attrs.get("daily_budget"):
                continue  # paused, or its ad sets hold the budget
            units = {str(u["sku"]): _num(u, "units_sold") for u in sold if u["campaign_id"] == r["campaign_id"] and u["sku"]}
            total, eco = sum(units.values()), economics(r)
            campaigns[e.id] = {"name": e.name, "budget": float(e.attrs["daily_budget"]) / 100, "findings": found[e.id], **eco,
                               "new": e.created_at is not None and datetime.now(IST) - e.created_at < timedelta(hours=search["cooldown_hours"]),
                               "units": {s: n / eco["orders"] for s, n in units.items() if eco["orders"] and n >= search["min_sku_share"] * total}}

    # --- limits every campaign shares
    skus = sorted({s for c in campaigns.values() for s in c["units"]})
    limits_stock: dict[str, float | None] = {}
    if skus:
        # The stock view dates a SKU by its last movement, so the range has to reach back to the oldest one.
        stock = await _query(client, brand_id, ["available_units"], date(2020, 1, 1), today, by=("sku",), where={"sku": skus})
        demand = await _query(client, brand_id, ["units_sold"], econ, end, by=("sku",), where={"sku": skus})
        limits_stock = spare_stock({r["sku"]: _num(r, "available_units") for r in stock},
                                   {r["sku"]: _num(r, "units_sold") / n28 for r in demand}, int(search["test_days"]))
    capacity = known["dispatch_capacity_per_day"]
    limits = solver.Limits(cash=known["lowest_bank_balance"], cash_floor=goal["min_bank_balance"], accepted_loss=known["accepted_loss"],
                           dispatch=None if capacity is None else max(capacity - _num(co7, "orders") / 7, 0), stock=limits_stock)
    opts = options(campaigns, account, search, tenant) if account["orders"] and account["spend"] else []
    kw: dict[str, Any] = {"levers": levers, "max_campaigns": int(search["max_campaigns"])}
    decision = solver.solve(opts, limits, gap, int(search["test_days"]), **kw)
    allowed = solver.solve(opts, limits, gap, int(search["test_days"]), eligible_only=True, max_changes=int(search["max_changes"]), **kw)

    # --- A06: Meta against its history and its share of the goal
    spec = cfg["a06"]
    series: a06.Series = {}
    for group in spec["series"]:
        where = {group["filter"]["dimension"]: group["filter"]["value"]} if group["filter"] else None
        for r in await _query(client, brand_id, group["metrics"], end - timedelta(days=int(spec["history_days"])), end, where=where, daily=True):
            day = series.setdefault(date.fromisoformat(str(row_date(r))), {})
            day.update({m: float(r[m]) for m in group["metrics"] if r.get(m) is not None})
    share = a06.closure(account, known["meta_monthly_budget"], known["meta_monthly_profit"])
    if share.get("sales_per_day_if_met") is not None:
        # What the company would still miss if Meta did meet its share.
        sales = position["net_sales_per_day_28d"] + share["sales_per_day_if_met"] - account["net_sales"] / n28
        share["company_sales_short_if_met"] = max(goal["net_sales_per_day"] - sales, 0)
        share["enough_for_goal"] = share["meets_share"] and not share["company_sales_short_if_met"]
    goals = {"cpa": (share.get("cpa_needed"), share.get("break_even_cpa"))}

    before = ((previous or {}).get("body") or {}).get("campaigns") or {}
    return {
        "goal": {"id": goal_id, **{k: goal.get(k) for k in ("deadline", "owner", "net_sales_per_day", "min_net_margin", "min_bank_balance")},
                 "profit_per_day": target_profit},
        "position": position, "gap": {"sales": gap.sales, "profit": gap.profit, "profit_is_minimum": gap.profit_is_minimum},
        "levers": {k: {"now": v[0], "goal": v[1], "owner": v[2]} for k, v in levers.items()},
        "verdict": decision["verdict"], "decision": decision, "within_rules": allowed, "inputs": inputs,
        "a06": {"objective": spec["objective"], "meters": a06.meters(series, end, spec, goals), "share": share, "not_measured": spec["gaps"]},
        "campaigns": {cid: {f: c[f] for f in ("name", "budget", "orders", "spend", "contribution")} for cid, c in campaigns.items()},
        # What people actually did to the campaigns the last plan looked at.
        "changed_since_last_plan": [{"campaign_id": k, "name": b["name"], "from": b["budget"], "to": campaigns[k]["budget"]}
                                    for k, b in before.items() if k in campaigns and campaigns[k]["budget"] != b["budget"]],
        "applied": False, "assumptions": ASSUMPTIONS, "data_until": end, "review_on": today + timedelta(days=int(search["test_days"])),
    }


async def run(brand_id: int, dry_run: bool) -> dict[str, Any]:
    day, client = today(), McpClient()
    cfg = load_config()
    try:
        with store.engine().connect() as conn:
            if dry_run and conn.execute(text("SELECT to_regclass('monitor.plan_inputs')")).scalar() is None:
                inputs, previous = [{"key": k, **s, "value": None, "current": False} for k, s in cfg["inputs"].items()], None
            else:
                inputs, previous = read_inputs(conn, brand_id, cfg, day), latest_plan(conn, brand_id)
            body = await build(client, conn, brand_id, inputs=inputs, today=day, previous=previous)
    finally:
        await client.aclose()
    if not dry_run:
        with store.engine().begin() as conn:
            conn.execute(text("""INSERT INTO monitor.plans(plan_id, brand_id, goal_id, verdict, body)
                                 VALUES (:p, :b, :g, :v, CAST(:j AS jsonb))"""),
                         {"p": f"plan_{uuid.uuid4().hex[:20]}", "b": brand_id, "g": body["goal"]["id"], "v": body["verdict"],
                          "j": json.dumps(body, default=str)})
    return body


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--brand", type=int, required=True)
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    print(json.dumps(asyncio.run(run(a.brand, a.dry_run)), indent=2, default=str))


if __name__ == "__main__":
    main()
