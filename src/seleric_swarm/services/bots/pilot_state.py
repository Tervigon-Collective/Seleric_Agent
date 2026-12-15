"""Campaign Pilot: the live state of the piloted campaign, read in code before each run (2026-12-12).

The model quoted its own reads wrong (a paused campaign "remains ACTIVE", a made-up "overspending ₹5,159.98", a
"proposal awaiting approval" that was never filed). So code reads status, budget, limits and today's delivery once,
hands them over as a LIVE STATE block to quote, and appends what the run actually changed to the answer.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text

from seleric_swarm.services.bots import store
from seleric_swarm.services.bots.tracking import IST, _rs

FIELDS = ["spend", "impressions", "inline_link_clicks", "inline_link_click_ctr", "cpm", "frequency", "actions",
          "action_values"]


def _f(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _buys(row: dict[str, Any]) -> tuple[float, float]:
    n = sum(_f(a.get("value")) for a in row.get("actions") or [] if a.get("action_type") == "purchase")
    v = sum(_f(a.get("value")) for a in row.get("action_values") or [] if a.get("action_type") == "purchase")
    return n, v


def _line(label: str, r: dict[str, Any] | None) -> str:
    if not r:
        return f"- {label}: no delivery"
    n, v = _buys(r)
    return (f"- {label}: spend {_rs(_f(r.get('spend')))}, impressions {int(_f(r.get('impressions'))):,}, link CTR "
            f"{_f(r.get('inline_link_click_ctr')):.2f}%, CPM {_rs(_f(r.get('cpm')))}, frequency {_f(r.get('frequency')):.2f}, "
            f"Meta purchases {n:g} ({_rs(v)})")


async def _rows(client: Any, cid: str, account: str, level: str, **window: Any) -> list[dict[str, Any]]:
    extra = {"campaign": [], "adset": ["adset_id", "adset_name"], "ad": ["ad_id", "ad_name", "adset_name"]}[level]
    out = await client.call("meta_insights_live", {"object_id": cid, "account_id": account, "level": level,
                                                   "fields": extra + FIELDS, **window})
    return list(out.get("data") or [])


async def block(client: Any, bot: dict[str, Any], account: str, cid: str, name: str, cap: float,
                now: datetime | None = None) -> str:
    """The LIVE STATE block for one piloted campaign. Raises when a live read fails (the caller says so instead)."""
    from seleric_swarm.services.live_monitor.config import meta_tenant

    now = (now or datetime.now(IST)).astimezone(IST)
    camp = (await client.call("meta_campaigns_get", {"campaign_id": cid, "account_id": account})).get("entity") or {}
    adsets = (await client.call("meta_adsets_list", {"account_id": account, "campaign_id": cid, "limit": 100})).get("data") or []
    ads = (await client.call("meta_ads_list", {"account_id": account, "campaign_id": cid, "limit": 100})).get("data") or []
    today = await _rows(client, cid, account, "campaign", date_preset="today")
    by_set = await _rows(client, cid, account, "adset", date_preset="today")
    by_ad = await _rows(client, cid, account, "ad", date_preset="today")
    yday = await _rows(client, cid, account, "campaign", date_preset="yesterday")
    launch = str(camp.get("created_time") or "")[:10] or now.date().isoformat()
    life = await _rows(client, cid, account, "campaign", time_range={"since": launch, "until": now.date().isoformat()})

    limits = (t := meta_tenant(int(bot["brand_id"]))) and t.actions
    budget = _f(camp.get("daily_budget")) / 100
    changed = str(camp.get("updated_time") or "")
    next_ok = ""
    if changed and limits and limits.min_hours_between_changes:
        try:
            at = datetime.strptime(changed, "%Y-%m-%dT%H:%M:%S%z") + timedelta(hours=limits.min_hours_between_changes)
            next_ok = (f"; next budget change allowed from {at.astimezone(IST).strftime('%d %b %H:%M')} IST"
                       if at > now else "; a budget change is allowed now")
        except ValueError:
            pass
    t0 = today[0] if today else {}
    status = {s.get("id"): s.get("effective_status") for s in adsets}
    lines = [
        f"LIVE STATE of {name} (id {cid}), read by the system from Meta at {now.strftime('%d %b %H:%M')} IST. Quote "
        "these figures; never restate status, budget or spend from memory or from an older read. Meta purchases are "
        "Meta's count; profit and orders come from metrics_query (our attribution).",
        f"- Status: {camp.get('status')} (delivery {camp.get('effective_status')})",
        f"- Daily budget: {_rs(budget)}; approved ceiling {_rs(cap)} (you may restore up to it, never above); floor "
        f"{_rs(limits.min_daily_budget_minor / 100) if limits else '—'}; last edit {changed or 'unknown'}{next_ok}",
        _line("Today so far (campaign)", t0 or None),
        *(_line(f"Today, ad set {r.get('adset_name')} [{status.get(r.get('adset_id'), '?')}]", r) for r in by_set),
        *(_line(f"Today, ad {r.get('ad_name')} in {r.get('adset_name')}", r) for r in by_ad),
        f"- Ads: {', '.join(f'{a.get('name')} [{a.get('effective_status')}]' for a in ads) or 'none'}",
        _line("Yesterday (campaign, full day)", yday[0] if yday else None),
        _line(f"Since launch {launch} (campaign)", life[0] if life else None),
    ]
    with store.engine().begin() as conn:
        waiting = conn.execute(text("""SELECT plan->>'summary' FROM monitor.live_action_requests
                                       WHERE bot_id = :b AND status = 'previewed' ORDER BY created_at"""),
                               {"b": bot["bot_id"]}).scalars().all()
        # The stop rule's own verdict (Live monitoring), never re-judged here: its thresholds move with the data.
        hits = conn.execute(text("""SELECT f.summary FROM monitor.findings f JOIN bots.triggers t
                                      ON t.bot_id = :b AND t.kind = 'signal' AND t.enabled
                                     AND (t.config->>'pause_on_hit')::boolean
                                     AND starts_with(f.detector, t.config->>'detector_prefix')
                                    WHERE f.state = 'open' AND f.entity_type = 'campaign' AND f.entity_id = :c"""),
                            {"b": bot["bot_id"], "c": cid}).scalars().all()
    lines.insert(3, "- Stop rule (Live monitoring): " + (
        f"MET — {'; '.join(hits)}. " + ("The campaign is paused; a person resumes it." if camp.get("status") == "PAUSED"
                                       else "Its stop-rule run files the pause for a person to approve: see what waits for approval "
                                            "below; if the pause is not there yet, it is still being filed.")
        if hits else "not met (no open stop-rule finding on this campaign)"))
    lines.append(f"- Waiting for a person's approval: {'; '.join(waiting) if waiting else 'nothing'}")
    return "\n".join(lines)


def changes(run_id: str) -> str:
    """What this run really did on Meta, from the activity log — appended to the answer so it cannot claim otherwise."""
    with store.engine().begin() as conn:
        rows = conn.execute(text("""SELECT tool, outcome, decision, summary FROM bots.activity
                                    WHERE run_id = :r AND tool IN ('propose_ad_change', 'approve_ad_change') ORDER BY id"""),
                            {"r": run_id}).mappings().all()
    applied = [r["summary"] for r in rows if r["tool"] == "approve_ad_change" and r["outcome"] == "completed"
               and str(r["decision"] or "").startswith(("auto-approved", "approved by"))]
    held = [r["summary"] for r in rows if str(r["decision"] or "").startswith("auto-apply held")]
    failed = [r["summary"] for r in rows if r["tool"] == "approve_ad_change" and r["outcome"] == "failed"]
    filed = [r["summary"] for r in rows if r["tool"] == "propose_ad_change"]
    parts = [*(f"applied: {s}" for s in applied), *(f"held for a person: {s}" for s in held),
             *(f"failed: {s}" for s in failed)]
    if filed and not (applied or held or failed):
        parts += [f"filed for approval: {s}" for s in filed]
    return "Changes this run (recorded by the system): " + ("; ".join(parts) if parts else "none — nothing was changed or filed.")
