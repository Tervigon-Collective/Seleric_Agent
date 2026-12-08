import { describe, expect, it } from "vitest";
import type { BotRun, Proposal } from "../api/bots";
import type { PlanView } from "../api/monitoring";
import type { Feed, NotificationItem } from "../api/notifications";
import { decisionQueue } from "../stores/decisions";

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

describe("decision queue", () => {
  it("merges bot briefs, recent critical alerts and the plan; what can be approved on Meta comes first", () => {
    const q = decisionQueue({
      inbox: [run("advice", [advice]), run("cut", [budget(5000, 3000)], { created_at: "2026-12-05T07:00:00Z" })],
      feed: feed([alert("a1")]), plan: plan(9, true), now: NOW,
    });
    expect(q.map((d) => d.key)).toEqual(["bot:cut", "plan:cuts", "bot:advice", "alert:a1", "plan:figures"]);
    expect(q[0]).toMatchObject({ approvable: 1, impact: 2000 });
  });

  it("leaves old, resolved and non-critical alerts on the Alerts tab", () => {
    const q = decisionQueue({ inbox: [], plan: null, now: NOW, feed: feed([
      alert("old", { opened_at: "2026-11-21T06:30:00Z" }), alert("done", { state: "resolved" }), alert("warn", { severity: "warning" }), alert("new"),
    ]) });
    expect(q.map((d) => d.key)).toEqual(["alert:new"]);
  });

  it("counts an alert as approvable only when it has a one-click Meta action and actions are on", () => {
    const oneClick = alert("x", { actions: [{ id: "pause", risk: "delivery", title: "Pause", inputs: [] }] });
    expect(decisionQueue({ inbox: [], plan: null, now: NOW, feed: feed([oneClick]) })[0].approvable).toBe(1);
    expect(decisionQueue({ inbox: [], plan: null, now: NOW, feed: feed([oneClick], false) })[0].approvable).toBe(0);
  });

  it("adds nothing from a plan with no changes and every figure entered", () => {
    expect(decisionQueue({ inbox: [run("calm", [], { outcome: "no_action" })], feed: null, plan: plan(0, false), now: NOW })).toEqual([]);
  });
});

describe("decisions against the live account", () => {
  it("drops a brief whose every judged change Meta has done or overtaken, and never offers those to approve", () => {
    const paused = { ...budget(4000, 3600), live: { state: "not_running" as const, note: "Not running now: none of its ads is active, so this change would do nothing." } };
    const done = { ...budget(2000, 1800), live: { state: "done" as const, note: "Already at ₹1,800 on Meta." } };
    const open = { ...budget(3000, 2700), live: { state: "open" as const } };
    const q = decisionQueue({ inbox: [run("stale", [paused, done, advice]), run("live", [paused, open])], feed: null, plan: null, now: NOW });
    expect(q.map((d) => d.key)).toEqual(["bot:live"]);
    expect(q[0]).toMatchObject({ approvable: 1, impact: 300 });
  });
});
