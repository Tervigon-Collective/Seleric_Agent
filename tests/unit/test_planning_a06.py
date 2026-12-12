"""A06 (Meta Ads), requirement 02 section 8: each metric against its goal and its own history, on real brand-20 days."""

import json
from datetime import date, datetime, timedelta

import pytest
import yaml

from seleric_swarm.paths import repo_root
from seleric_swarm.services.planning import a06 as A
from seleric_swarm.services.planning import meters
from seleric_swarm.services.planning.records import Objectives, Reader

FIXTURES = repo_root() / "tests" / "fixtures" / "planning"
OBJ = Objectives.model_validate(yaml.safe_load((FIXTURES / "objectives.yaml").read_text()))
AGENT = OBJ.agents["A06"]
REAL = {date.fromisoformat(d): v for d, v in json.loads((FIXTURES / "a06_daily.json").read_text())["days"].items()}
OCT, NOV = A.Period("month", date(2026, 10, 31), 31), A.Period("month", date(2026, 11, 30), 30)
WEEK = A.Period("last_7d", date(2026, 11, 30), 7)
FRESH = dict.fromkeys(AGENT.sources, date(2026, 12, 31))


def rows(series=REAL, period=WEEK, goals=None, level="account", fresh=FRESH, extra=None):
    entity = A.Entity(level, "x", "x", series, extra or {})
    return {m["id"]: m for m in A.meters(AGENT, entity, period, goals or {}, fresh_to=fresh, stamp={"scenario": "G1"})}


def cohort(period):
    used = [REAL[period.end - timedelta(days=i)] for i in range(period.days)]
    t = {k: sum(r[f"outcome.ssot_campaign_{k}"] for r in used) for k in ("orders", "net_sales", "net_profit", "ad_spend")}
    return {"orders": t["orders"], "net_sales": t["net_sales"], "spend": t["ad_spend"], "contribution": t["net_profit"] + t["ad_spend"]}


def test_1_every_required_record_is_present_and_the_missing_review_is_visible():
    cov = A.coverage(AGENT)
    assert (cov["metrics"], len(AGENT.composites), cov["parent"]) == (24, 5, ["A05", "A02", "A03", "A01"])
    assert set(cov["gaps"]) == {"creative_age", "oos_spend_share"} and cov["metrics_with_data"] == 22
    assert cov["reviewed"] is False  # owner sign-off is outstanding and must not be assumed


def test_2_october_and_november_match_the_registry():
    october, november = rows(period=OCT), rows(period=NOV)
    for got, want in ((october["cpa"], 1582), (october["contribution_per_order"], 1051), (november["cpa"], 1373)):
        assert got["value"] == pytest.approx(want, rel=0.005)
    assert october["orders"]["value"] * 31 == pytest.approx(738) and november["orders"]["value"] * 30 == pytest.approx(789, rel=0.005)
    assert october["net_profit"]["value"] * 31 == pytest.approx(-392_074, rel=0.005)
    # The registry was read on 2 December; late returns have moved November's contribution since (1,286 then, 1,294 now).
    assert november["contribution_per_order"]["value"] == pytest.approx(1286, rel=0.01)


def test_3_octobers_cpa_is_normal_for_its_history_and_still_fails_the_goal():
    c = cohort(OCT)
    cpa = rows(period=OCT, goals={"cpa": A.cpa_anchors(c["contribution"] / c["orders"], None)})["cpa"]
    assert cpa["vs_goal"]["band"] == "Critical" and cpa["vs_goal"]["score"] > 0.8
    assert cpa["vs_normal"]["score"] < 0.8


def test_a_cpa_inside_break_even_is_not_called_healthy_without_a_target():
    assert rows(goals={"cpa": (None, 99_999.0)})["cpa"]["vs_goal"]["score"] is None


def test_4_a_period_with_no_spend_has_no_score():
    off = {d: {k: 0.0 if d > date(2026, 11, 23) and not k.startswith("company") else v for k, v in r.items()} for d, r in REAL.items()}
    for m in rows(off).values():
        assert m["reason"] and m["vs_goal"]["score"] is None and m["vs_normal"]["score"] is None, m["id"]
    assert rows(off)["spend"]["reason"] == "no_spend"


def test_5_an_ad_with_few_orders_keeps_its_raw_cpa_and_no_score():
    ad = {date(2026, 11, 30): {"delivery.ad_spend": 900.0, "outcome.ssot_campaign_ad_spend": 900.0, "outcome.ssot_campaign_orders": 2.0}}
    m = rows(ad, level="ad")["cpa"]
    assert (m["value"], m["reason"], m["vs_normal"]["score"]) == (450.0, "too_few_orders", None)


def test_6_today_so_far_is_compared_with_the_same_weekday_and_never_with_a_full_day():
    today = A.Period("today", date(2026, 11, 30), 1, partial=True)
    same_hours = {d: {"delivery.ad_spend": 100.0 if d.weekday() == 0 else 900.0, "delivery.impressions": 1_000.0, "delivery.link_clicks": 10.0}
                  for d in REAL}
    m = rows(same_hours, today)
    assert m["spend"]["normal"] == 100.0 and m["spend"]["period"]["partial"] is True
    assert m["cpa"]["reason"] == "unsupported_scope"  # orders are not hourly


def test_7_closure_for_november_is_a_rupee_shortfall_against_metas_share():
    out = A.closure(cohort(NOV), 30, budget=1_200_000, target=50_000)
    assert out["verdict"] == "short" and out["shortfall"] == pytest.approx(50_000 - out["contribution_after_ads"], abs=1)
    assert out["cpa_ceiling"] == pytest.approx(out["planned_spend"] * out["break_even_cpa"] / (out["planned_spend"] + 50_000))


def test_closure_without_metas_share_needs_evidence():
    out = A.closure(cohort(NOV), 30, budget=None, target=-70_000)
    assert (out["verdict"], out["missing"]) == ("needs_evidence", ["meta_monthly_budget"]) and "shortfall" not in out


def test_closure_never_plans_more_than_the_ceiling_or_the_whole_of_it():
    c = cohort(NOV)
    assert A.closure(c, 30, 500_000, 0)["planned_spend"] == 500_000
    assert A.closure(c, 30, 9_000_000, 0)["planned_spend"] == pytest.approx(c["spend"])


@pytest.mark.parametrize(("contribution", "target", "why"), [(-5_000.0, 10_000.0, "contributes nothing"), (90_000.0, -100_000.0, "permitted loss")])
def test_no_cost_per_order_limit_is_invented(contribution, target, why):
    out = A.closure({"orders": 50.0, "spend": 60_000.0, "contribution": contribution, "net_sales": 1.0}, 30, 100_000, target)
    assert out["cpa_ceiling"] is None and why in out["cpa_ceiling_reason"]


def test_a_permitted_loss_moves_the_limit_past_break_even():
    assert A.cpa_anchors(1_286.0, 1_400.0) == (1_286.0, 1_400.0) and A.cpa_anchors(1_286.0, 1_200.0) == (1_200.0, 1_286.0)


def test_stale_or_unsupported_data_gives_a_reason():
    assert rows(fresh={**FRESH, "outcome": date(2026, 11, 27)})["cpa"]["reason"] == "data_stale"
    assert rows(level="campaign")["spend_to_sales"]["reason"] == "unsupported_scope"
    assert rows()["oos_spend_share"]["reason"] == "input_missing"


def test_ratios_pool_their_inputs_and_hook_rate_reads_video_ads_only():
    r = [REAL[WEEK.end - timedelta(days=i)] for i in range(7)]
    want = sum(x["video.hook_rate"] * x["video.impressions"] for x in r) / sum(x["video.impressions"] for x in r)
    assert rows()["hook_rate"]["value"] == pytest.approx(want)
    assert rows()["link_ctr"]["value"] != rows()["ctr_all"]["value"]


def test_composites_are_proposed_partial_and_never_scored_from_nothing():
    got = {c["id"]: c for c in A.composites(AGENT, list(rows().values()))}
    assert got["A06-CM1"]["score"] is not None and got["A06-CM1"]["partial"] is True  # no CPA target
    assert got["A06-CM4"]["score"] is None and got["A06-CM5"]["score"] is None
    assert {c["status"] for c in got.values()} == {"proposed"}


async def test_a_past_day_with_missing_hours_is_not_read_as_a_slow_day():
    """15-17 November: the hourly table held a fraction of the day."""
    now, holes = datetime(2026, 11, 30, 12, tzinfo=meters.IST), {date(2026, 11, 16), date(2026, 11, 23)}

    class Server:
        async def call_tool(self, name, arguments):
            start, end = (date.fromisoformat(arguments["time_range"][k]) for k in ("start", "end"))
            days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
            row = dict.fromkeys(arguments["measures"], 10.0)
            if arguments.get("granularity") == "hour":
                return {"rows": [row | {"report_hour": f"{d}T{h:02d}:00:00.000"} for d in days for h in (range(1) if d in holes else range(24))]}
            return {"rows": [dict.fromkeys(arguments["measures"], 240.0) | {"v.report_date.day": d.isoformat()} for d in days]}

    out = await meters.read(Reader(Server()), OBJ, 20, inputs={}, period="today", now=now)
    m = next(m for m in out["entities"][0]["meters"] if m["id"] == "impressions")
    assert (m["value"], m["normal"]) == (110.0, 110.0)
    assert m["vs_normal"]["score"] is None  # the usable days are all alike; a hole kept would open a range to score in
