import { describe, expect, it } from "vitest";
import type { BotRun, Ledger, LedgerDecision, Proposal } from "../api/bots";
import type { PlanView } from "../api/monitoring";
import type { Feed, NotificationItem } from "../api/notifications";
import { adviceItems, alertCampaign, changesToDecide, decideGroups, openCritical, withdrawnToday } from "../stores/decisions";
import { approvable, splitLead, squash, takenChanges } from "../stores/ledger";

const NOW = Date.parse("2026-12-05T10:00:00Z");
const run = (id: string, proposals: Proposal[] = [], over: Partial<BotRun> = {}): BotRun => ({
  run_id: id, bot_id: "bot_1", bot_name: "Marketing", status: "completed", outcome: "action_needed", trigger_kind: "signal",
  created_at: "2026-12-05T09:00:00Z", finished_at: null, reason: "alert", query: "", answer: "x", error: null, merged: [],
  instructions_version: 1, mission_id: null, tool_calls: 0, started_at: null,
  report: { version: 1, eda_checks: [], proposals }, ...over,
});
const budget = (current: number, proposed: number): Proposal => ({ entity: "C", field: "daily budget", current, proposed, condition: "", reason: "" });
const advice: Proposal = { entity: "Account", field: "", current: null, proposed: null, condition: "", reason: "hold" };
const alert = (id: string, over: Partial<NotificationItem> = {}): NotificationItem => ({
  finding_id: id, state: "open", severity: "critical", title: "Not delivering", rule_id: null, tier: null, platform: "meta",
  summary: "", narration: null, narration_source: null, narrated_at: null, level: "ad", entity_id: "1", entity_name: "Ad",
  path: [], evidence: {}, actions: [{ id: "open_agent", risk: "link", title: "Open", inputs: [] }], playbook_ref: null,
  impact_inr: null, confidence: null, opened_at: "2026-12-05T08:00:00Z", updated_at: "2026-12-05T08:00:00Z", resolved_at: null, label: null, ...over,
});
const feed = (items: NotificationItem[], actions_enabled = true): Feed =>
  ({ tenants: [], items, activity: [], config_error: null, actions_enabled, server_time: "2026-12-05T10:00:00Z" });
const plan = (changes: number, missing: boolean): PlanView => ({
  plan: { plan_id: "p", created_at: "2026-12-05T09:30:00Z", body: { any: { best: {
    kind: "reduce", spend: 0, profit: 11671, adverse: 3385, replies: [],
    changes: Array.from({ length: changes }, (_, i) => ({ owner: `c${i}`, name: `C${i}`, step: "lower" as const, spend_per_day: -500, blocked: null })),
  } } } as unknown as PlanView["plan"] extends infer P ? P extends { body: infer B } ? B : never : never },
  inputs: missing ? [{ key: "k", label: "Meta budget", unit: "INR", owner: "x", help: null, dated: false, people: [], current: false, value: null, as_of: null, valid_until: null, entered_by: null, entries: [] }] : [],
});

const dec = (id: string, over: Partial<LedgerDecision> = {}): LedgerDecision => ({
  decision_id: id, brand_id: 20, campaign_key: `id=${id}`, campaign_name: `C ${id}`, change: "cut", state: "recommended",
  before_value: 5000, after_value: 3000, taken_by: null, taken_at: null, thread_id: null, events: [], checkpoints: [],
  recommended_by: [{ run_id: "r1", bot: "Marketing", at: "2026-12-05T09:00:00Z", current: 5000, proposed: 3000, reason: "CPA up" }],
  created_at: "2026-12-05T09:00:00Z", updated_at: "2026-12-05T09:00:00Z",
  source: { run_id: "r1", bot_id: "bot_1", index: 0, proposal: budget(5000, 3000) }, live: { state: "open" }, ...over,
});
const ledger = (decisions: LedgerDecision[]): Ledger => ({ decisions, campaigns: [], server_time: "2026-12-05T10:00:00Z" });

describe("Decide (D-278): only changes a named person can run on Meta", () => {
  it("keeps open budget and status changes from a resolvable run, biggest move first", () => {
    const small = dec("small", { before_value: 3000, after_value: 2500 });
    const big = dec("big");
    const status = dec("status", { change: "pause", before_value: null, after_value: null,
      source: { run_id: "r1", bot_id: "bot_1", index: 1, proposal: { entity: "C", field: "status", current: null, proposed: null, condition: "", reason: "" } } });
    const q = changesToDecide(ledger([small, status, big,
      dec("unresolved", { source: null }), dec("advice", { source: { run_id: "r1", bot_id: "bot_1", index: 2, proposal: advice } }),
      dec("done", { live: { state: "done", note: "Already on Meta." } }), dec("taken", { state: "taken" }), dec("dropped", { state: "dropped" })]));
    expect(q.map((d) => d.decision_id)).toEqual(["big", "small", "status"]);
    expect(approvable(dec("x", { live: null }))).toBe(true); // no live read yet: still offered, the server checks on approve
  });

  it("says once what was dropped today, and forgets yesterday's", () => {
    const l = ledger([dec("a", { state: "dropped", updated_at: "2026-12-05T06:00:00Z" }), dec("b", { state: "dropped", updated_at: "2026-12-03T06:00:00Z" })]);
    expect(withdrawnToday(l, NOW).map((d) => d.decision_id)).toEqual(["a"]);
  });
});

describe("Did it work", () => {
  it("follows real changes from the last 4 days, the newest per campaign; ads switching off/on are not followed", () => {
    const t = (id: string, at: string, over: Partial<LedgerDecision> = {}) => dec(id, { state: "taken", taken_at: at, ...over });
    const l = ledger([t("old", "2026-12-01T09:00:00Z"), t("done", "2026-12-03T10:00:00Z", { checkpoints: [3, 24, 72] }),
      t("a", "2026-12-05T08:00:00Z"), t("b", "2026-12-04T12:00:00Z", { checkpoints: [3, 24] }),
      t("a_before", "2026-12-04T08:00:00Z", { campaign_key: "id=a" }),
      t("ads_off", "2026-12-05T09:00:00Z", { change: "pause", events: [{ at: "2026-12-05T09:00:00Z", text: "**Stopped delivering**", delivery: true }] })]);
    expect(takenChanges(l, NOW).map((d) => d.decision_id)).toEqual(["a", "b", "done"]);
  });

  it("puts every bot's option for one campaign in one Decide entry, disagreements first", () => {
    const src = (bot: string) => ({ run_id: `r_${bot}`, bot_id: bot, index: 0, proposal: { entity: "CAT", field: "daily budget", current: 3600, proposed: 2500, condition: "", reason: "r" } });
    const ce = dec("ce", { campaign_key: "id=9", campaign_name: "CAT", before_value: 3600, after_value: 2500, source: src("bot_ce"), live: { state: "open" } });
    const other = dec("other", { source: src("bot_ce"), live: { state: "open" } });
    const filed = { request_id: "lar_m", bot_run_id: null, status: "previewed" as const, summary: "Restore CAT", reason: "SOP 02", change: null,
      calls: [], target: { campaign_key: "id=9", change: "budget" as const, after: 3000 }, approved_by: null, result: null,
      created_at: "2026-12-05T09:30:00Z", expires_at: "2026-12-06T00:00:00Z" };
    const launch = { ...filed, request_id: "lar_new", summary: "Launch Boots", target: null };
    const g = decideGroups(ledger([other, ce]), { bot_m: [filed, launch] });
    expect(g.map((x) => [x.key, x.options.length])).toEqual([["id=9", 2], ["id=other", 1], ["filed:lar_new", 1]]);
    expect(g[0].name).toBe("CAT");
  });
});

describe("On track: advice and alerts are not decisions", () => {
  it("gives each bot's newest flagged brief, then the plan's cuts and missing figures", () => {
    const a = adviceItems({ inbox: [run("new", [advice]), run("old", [budget(5000, 3000)], { created_at: "2026-12-05T07:00:00Z" }),
      run("other", [], { bot_id: "bot_2" }), run("calm", [], { outcome: "no_action" })], plan: plan(9, true) });
    expect(a.map((x) => x.key)).toEqual(["brief:new", "brief:other", "plan:cuts", "plan:figures"]);
    expect(adviceItems({ inbox: [], plan: plan(0, false) })).toEqual([]);
  });

  it("counts open critical alerts and files each under its campaign", () => {
    const items = [alert("c", { path: ["DOG TOY CS", "Pet Parent"] }), alert("w", { severity: "warning" }), alert("r", { state: "resolved" }),
      alert("acct", { level: "account", path: [] })];
    expect(openCritical(feed(items)).map((i) => i.finding_id)).toEqual(["c", "acct"]);
    expect(alertCampaign(items[0])).toBe("DOG TOY CS");
    expect(alertCampaign(items[3])).toBeNull();
  });
});

describe("ledger text", () => {
  it("matches campaign names whatever their case and punctuation, and splits the bold lead off an event", () => {
    expect(squash("TH-284-CRABDASH TOY-1DEC")).toBe(squash("th284 crabdash toy 1dec"));
    expect(splitLead("**3 h follow-up** (11:00 – 12:59 IST): spend ₹188")).toEqual({ lead: "3 h follow-up", rest: "(11:00 – 12:59 IST): spend ₹188" });
    expect(splitLead("**Budget changed**: ₹7,000 → ₹3,000")).toEqual({ lead: "Budget changed", rest: "₹7,000 → ₹3,000" });
    expect(splitLead("plain")).toEqual({ lead: "", rest: "plain" });
  });
});
