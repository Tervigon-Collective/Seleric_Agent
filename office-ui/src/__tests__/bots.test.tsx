import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { botsApi, type Bot, type BotActivity, type BotRun } from "../api/bots";
import { ActivityTimeline, BotsPanel, askPrompt, bandScale, cronText, groupByRun, inboxGroups, splitAnswer, stepLabel, stepText, triggerText } from "../components/bots/BotsWorkspace";
import { useShellStore } from "../stores/shell";
import { useConversationStore } from "../stores/conversation";
import { readRoute, writeRoute } from "../routing";
import { useBotsStore } from "../stores/bots";

const bot: Bot = {
  bot_id: "bot_1", brand_id: 20, name: "Marketing", template: "marketing", role: "Paid media watch (Meta)", enabled: true,
  instructions: "Watch Meta.", instructions_version: 2, tools: ["meta_insights_live"],
  limits: { max_scheduled_runs_per_day: 24, max_tool_calls: 40, max_pending_proposals: 5, auto_apply: 0 }, version: 3,
  updated_at: "2026-11-21T10:00:00Z", updated_by: "me",
  triggers: [{ trigger_id: "trg_1", kind: "cron", config: { cron: "0 9 * * *", timezone: "Asia/Kolkata" }, enabled: true,
    next_run_at: "2026-11-22T03:30:00Z", last_fired_at: null }],
  next_run_at: "2026-11-22T03:30:00Z", last_run: null,
};
const act_ = (id: number, run: string, over: Partial<BotActivity> = {}): BotActivity => ({
  id, run_id: run, at: "2026-11-21T10:00:00Z", kind: "tool", tool: "meta_insights_live", target: "object_id=act_1",
  scope: "meta_ads:read", decision: "allowed (service token)", outcome: "completed", summary: "{}", detail: {}, ...over,
});
const run: BotRun = {
  run_id: "run_a", bot_id: "bot_1", status: "completed", outcome: "no_action", trigger_kind: "cron", created_at: "2026-11-21T03:30:05Z",
  finished_at: "2026-11-21T03:31:00Z", reason: "schedule '0 9 * * *' (Asia/Kolkata), due 2026-11-21 09:00", query: "", answer: "All fine.\nOUTCOME: no_action — pacing normal",
  error: null, merged: [{ kind: "signal", reason: "critical finding F1" }], instructions_version: 2, mission_id: "MS3-x", tool_calls: 3, started_at: null,
};

let container: HTMLDivElement;
let root: Root;
beforeEach(() => {
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  useBotsStore.setState({ bots: [], templates: [], readTools: [], selectedId: null, bot: null, runs: [], chat: [], activity: [], inbox: [], inboxDays: 1, error: null, busy: false });
});
afterEach(() => { act(() => root.unmount()); container.remove(); vi.restoreAllMocks(); history.replaceState({}, "", "/"); });

describe("bots routing", () => {
  it("opens old Bots links on Monitoring's Bots tab, keeps its run there, and drops it on leaving", () => {
    history.replaceState({}, "", "/?bots=1&run=run_b");
    expect(readRoute()).toMatchObject({ workspace: "ops", opsPage: "bots" });
    writeRoute({ workspace: "ops", opsPage: "bots" });
    expect(location.search).toContain("ops=bots");
    expect(location.search).toContain("run=run_b");
    expect(location.search).not.toContain("bots=1");
    writeRoute({ workspace: "ops", opsPage: "dashboard" });
    expect(location.search).not.toContain("run=");
  });
});

describe("marketing routing (D-278)", () => {
  it("opens Campaigns with its campaign, drops the campaign on leaving, and still opens old Monitoring links", () => {
    history.replaceState({}, "", "/?ops=campaigns&campaign=PAWTECH");
    expect(readRoute()).toMatchObject({ workspace: "ops", opsPage: "campaigns" });
    writeRoute({ workspace: "ops", opsPage: "campaigns" });
    expect(location.search).toContain("campaign=PAWTECH");
    writeRoute({ workspace: "ops", opsPage: "dashboard" });
    expect(location.search).not.toContain("campaign=");
    history.replaceState({}, "", "/?notifications=1");
    expect(readRoute()).toMatchObject({ workspace: "ops", opsPage: "notifications" });
    history.replaceState({}, "", "/?ops=dashboard");
    expect(readRoute()).toMatchObject({ workspace: "ops", opsPage: "dashboard" });
  });
});

describe("activity timeline", () => {
  it("groups by run, newest run first, steps oldest first", () => {
    const groups = groupByRun([act_(5, "run_b"), act_(2, "run_a", { kind: "trigger" }), act_(3, "run_a"), act_(4, "run_b", { kind: "trigger" })]);
    expect(groups.map((g) => g.runId)).toEqual(["run_b", "run_a"]);
    expect(groups[0].rows.map((r) => r.id)).toEqual([4, 5]);
  });

  it("shows denied and failed steps distinctly with scope and target", async () => {
    await act(async () => root.render(<ActivityTimeline activity={[
      act_(1, "run_a", { outcome: "denied", tool: "google_campaigns_get", scope: "google_ads:read", decision: "denied", target: "customer_id=9" }),
      act_(2, "run_a", { outcome: "failed", tool: "metrics_query", target: null }),
    ]} />));
    const text = container.textContent ?? "";
    expect(text).toContain("Google campaigns get · denied");
    expect(text).toContain("Not allowed: google_ads:read (denied)");
    expect(text).toContain("Metrics query · failed");
    expect(container.querySelector('[title*="customer_id=9"]')).not.toBeNull();
  });

  it("hides raw payloads of completed reads but keeps reasons and script results", () => {
    expect(stepText(act_(1, "r", { summary: '{"success":true,"data":[]}' }))).toBe("");
    expect(stepText(act_(1, "r", { outcome: "failed", summary: '{"error":"Provide account_id"}' }))).toContain("Provide account_id");
    expect(stepText(act_(1, "r", { tool: "run_python", summary: "sum spend | result={\"x\": 1}" }))).toContain("sum spend");
    expect(stepText(act_(1, "r", { kind: "trigger", summary: "Cron: schedule" }))).toBe("Cron: schedule");
  });

  it("describes triggers in words", () => {
    expect(triggerText(bot.triggers![0])).toBe("Every day at 09:00 (Asia/Kolkata)");
    expect(triggerText({ ...bot.triggers![0], kind: "signal", config: { detector_prefix: "live.meta.", severities: ["critical"] } }))
      .toBe("On monitoring alerts live.meta.* · critical");
    expect(triggerText({ ...bot.triggers![0], kind: "watch", config: { tool: "meta_campaigns_list", fields: ["effective_status"], interval_min: 15 } }))
      .toBe("When meta campaigns list changes: effective status · checked every 15 min");
    expect(triggerText({ ...bot.triggers![0], kind: "webhook", config: {} })).toBe("When another system calls its webhook");
    expect(cronText("30 7 * * 1", "UTC")).toBe("Every Monday at 07:30 (UTC)");
    expect(cronText("*/15 * * * *", "UTC")).toBe("Schedule */15 * * * * (UTC)");
  });

  it("splits the verdict off even when the fact-check note follows it", () => {
    expect(splitAnswer("**Calm.**\n\nOUTCOME: no_action — all inside range\n\n⚠ Not verified: 5,000"))
      .toEqual({ body: "**Calm.**\n\n\n⚠ Not verified: 5,000", reason: "All inside range" });
  });

  it("names memory and delivery steps in words", () => {
    expect(stepLabel(act_(1, "r", { kind: "memory", tool: "memory_recall" }))).toBe("Memory");
    expect(stepLabel(act_(1, "r", { kind: "delivery", tool: "notification_center" }))).toBe("Notified");
    expect(stepLabel(act_(1, "r", { kind: "answer", decision: "action_needed" }))).toBe("Answer: needs action");
  });
});

const action: BotRun = {
  ...run, run_id: "run_b", outcome: "action_needed", trigger_kind: "watch", created_at: "2026-11-21T09:36:00Z", bot_name: "Marketing",
  answer: "**Two budgets raised.**\nOUTCOME: action_needed — cap TH-149", merged: [],
  report: {
    version: 1, headline: "Two budgets raised.",
    eda_checks: [{ metric: "ad_spend", label: "Ad spend so far", unit: "inr", now: 19242, p10: 15568, p50: 20000, p90: 27755, read: "Normal" }],
    proposals: [
      { entity: "TH-149-SCRATCHLOUNGE-6OCT", field: "daily budget", current: 5000, proposed: 3000, condition: "only if short-window CPA > 7-day CPA", reason: "Budget raised today." },
      { entity: "DOG TOY CS-23NOV-NEW", field: "daily budget", current: 4000, proposed: 3000, condition: "", reason: "Results unproven." },
    ],
    movers: [{ entity: "TH-149-SCRATCHLOUNGE-6OCT", figure: "₹2,307", note: "Budget raised to ₹5,000" }],
    checks: [{ label: "Top-ad CTR", now: "−15 to −39%", normal: "", read: "High" }],
    unverified: ["the ₹5,000 budget figure"],
  },
};
const calm: BotRun = { ...run, bot_name: "Marketing" };

function mockBots(bots: Bot[] = [bot], inbox: BotRun[] = [action, calm]) {
  vi.spyOn(botsApi, "list").mockImplementation(async () => ({ bots }));
  vi.spyOn(botsApi, "templates").mockResolvedValue({
    templates: [{ template: "marketing", name: "Marketing", role: "Paid media watch (Meta)", tools: [],
      instructions: "Watch our Meta ads every day and tell me when money is being wasted." }],
    read_tools: [],
  });
  vi.spyOn(botsApi, "get").mockImplementation(async (id) => bots.find((b) => b.bot_id === id) ?? bot);
  vi.spyOn(botsApi, "runs").mockResolvedValue({ runs: [] });
  vi.spyOn(botsApi, "activity").mockResolvedValue({ activity: [act_(1, "run_b", { kind: "trigger", summary: "Campaign list changed" })] });
  vi.spyOn(botsApi, "proposals").mockResolvedValue({ proposals: [], approvers: ["a@x.com"], enabled: true });
  return vi.spyOn(botsApi, "inbox").mockResolvedValue({ runs: inbox });
}
const button = (label: string) => [...document.body.querySelectorAll("button")].find((b) => b.textContent?.trim() === label || b.getAttribute("aria-label") === label)!;
const settle = async () => { await act(async () => { await Promise.resolve(); await Promise.resolve(); }); };
/** D-278: the bot page lists runs; one opens full width from its row. */
const openRun = async (headline: string) => {
  const row = [...container.querySelectorAll('[aria-label="Bot runs"] li button')].find((b) => b.textContent?.includes(headline)) as HTMLButtonElement;
  await act(async () => { row.click(); });
  await settle();
};

describe("bots inbox logic", () => {
  it("splits runs into decisions (one per run), dismissed flags and calm runs, and counts skipped ones", () => {
    const skipped: BotRun = { ...calm, run_id: "run_s", outcome: "skipped" };
    const g = inboxGroups([action, calm, skipped, { ...action, run_id: "run_c", dismissed_at: "2026-11-21T10:00:00Z" }]);
    expect(g.decide.map((r) => r.run_id)).toEqual(["run_b"]);
    expect(g.dismissed.map((r) => r.run_id)).toEqual(["run_c"]);
    expect(g.calm.map((r) => r.run_id)).toEqual(["run_a"]);
    expect(g.skipped).toBe(1);
    expect(g.shown.map((r) => r.run_id)).not.toContain("run_s");
  });

  it("keeps only the newest brief of each schedule as a decision; alerts stand on their own", () => {
    const brief = (id: string, over: Partial<BotRun> = {}): BotRun => ({ ...action, run_id: id, trigger_kind: "cron", trigger_id: "trg_hourly", ...over });
    const daily = { trigger_id: "trg_daily" };
    // grouped by the trigger itself, not by text in the reason
    let g = inboxGroups([brief("h3", { reason: "due 2026-11-21 15:15" }), action, brief("h2"), brief("x1", { bot_id: "bot_2" }), brief("d1", daily), brief("h1")]);
    expect(g.decide.map((r) => r.run_id)).toEqual(["h3", "run_b", "x1", "d1"]);
    expect(g.older.map((r) => r.run_id)).toEqual(["h2", "h1"]);
    // a calm newest brief clears the older ones
    g = inboxGroups([brief("h2", { outcome: "no_action" }), brief("h1")]);
    expect(g.decide).toEqual([]);
    expect(g.older.map((r) => r.run_id)).toEqual(["h1"]);
    // dismissing the newest does not promote an older one
    g = inboxGroups([brief("h2", { dismissed_at: "2026-11-21T10:00:00Z" }), brief("h1")]);
    expect(g.decide).toEqual([]);
    expect(g.older.map((r) => r.run_id)).toEqual(["h1"]);
    // a run still in progress leaves the last finished brief in place
    g = inboxGroups([brief("h2", { outcome: null, status: "running" }), brief("h1")]);
    expect(g.decide.map((r) => r.run_id)).toEqual(["h1"]);
  });

  it("places the band, median tick and today's marker on one scale", () => {
    const s = bandScale({ now: 30, p10: 10, p50: 15, p90: 20 });
    expect(s.band[0]).toBeLessThan(s.tick!);
    expect(s.tick!).toBeLessThan(s.band[1]);
    expect(s.marker).toBeGreaterThan(s.band[1]);
    expect(s.marker).toBeLessThan(100);
  });

  it("Ask Seleric carries the run's recommendations in words", () => {
    const text = askPrompt(action);
    expect(text).toContain("Two budgets raised.");
    expect(text).toContain("TH-149-SCRATCHLOUNGE-6OCT, ₹5,000 → ₹3,000 daily budget, Budget raised today.");
  });
});

describe("bots overview (D-278)", () => {
  it("lists every bot with today's runs by hour and says when the daily limit skipped runs", async () => {
    const today = new Date().toISOString();
    const skipped: BotRun = { ...calm, run_id: "run_s", status: "skipped", outcome: "skipped", created_at: today };
    const other: Bot = { ...bot, bot_id: "bot_2", name: "Campaign Execution", limits: { ...bot.limits, max_scheduled_runs_per_day: 350 } };
    mockBots([bot, other], [{ ...action, created_at: today }, { ...calm, created_at: today }, skipped,
      { ...calm, run_id: "run_o", bot_id: "bot_2", created_at: today }]);
    await act(async () => root.render(<BotsPanel />));
    await settle();
    const text = container.textContent ?? "";
    expect(text).toContain("Campaign Execution");
    expect(text).toContain("Hit its limit of 24 scheduled runs");
    expect(text).toContain("1 later run was skipped");
    expect(text).toContain("Running normally. 1 of 350 scheduled runs today");
    expect(useBotsStore.getState().selectedId).toBeNull(); // the overview opens no bot by itself
    await act(async () => button("Open Campaign Execution").click());
    await settle();
    expect(useBotsStore.getState().selectedId).toBe("bot_2");
    expect(location.search).toContain("bot=bot_2");
  });
});

describe("bots page", () => {
  beforeEach(() => { history.replaceState({}, "", "/?ops=bots&bot=bot_1"); });

  it("opens the first decision with its proposal, checks and movers, and runs on demand", async () => {
    mockBots();
    const start = vi.spyOn(botsApi, "run").mockResolvedValue({ run_id: "run_new", status: "queued" });
    await act(async () => root.render(<BotsPanel />));
    await settle();
    expect(container.textContent).toContain("Runs today");
    expect(container.querySelector('[aria-label="Show runs"]')!.textContent).toBe("Flagged 1Calm 1All 2"); // flagged first
    expect(location.search).not.toContain("run=");
    await openRun("Two budgets raised.");
    expect(location.search).toContain("run=run_b");
    const text = container.textContent ?? "";
    expect(text).toContain("Two budgets raised.");
    expect(text).toContain("Next step: Cap TH-149");
    expect(text).toContain("Recommendations 2");
    expect(text).toContain("TH-149-SCRATCHLOUNGE-6OCT₹5,000 → ₹3,000 daily budget");
    expect(text).toContain("Only if short-window CPA > 7-day CPA. Budget raised today.");
    expect(text).toContain("Numbers behind this");
    expect(text).toContain("normal ₹15,568–₹27,755");
    expect(text).toContain("Top-ad CTR");
    expect(text).toContain("What moved today");
    expect(text).toContain("Not checked against live data: the ₹5,000 budget figure");
    await act(async () => { button("Marketing").click(); await new Promise((r) => setTimeout(r, 20)); }); // the crumb goes back in history
    await settle();
    expect(location.search).not.toContain("run=");
    expect(button("Run now")).toBeDefined();
    await act(async () => { button("Run now").click(); });
    expect(start).toHaveBeenCalledWith("bot_1", "manual", "");
  });

  it("shows one bot per screen and switching bot shows only that bot's runs", async () => {
    const other: Bot = { ...bot, bot_id: "bot_2", name: "Marketing 2" };
    const theirs: BotRun = { ...calm, run_id: "run_o", bot_id: "bot_2", bot_name: "Marketing 2", outcome: "no_action" };
    mockBots([bot, other], [action, calm, theirs]);
    await act(async () => root.render(<BotsPanel />));
    await settle();
    expect(container.querySelector('[aria-label="Bot runs"]')!.textContent).toContain("All 2");
    await act(async () => { button("Bots").click(); }); // the crumb back to every bot
    await settle();
    expect(useBotsStore.getState().selectedId).toBeNull();
    await act(async () => { button("Open Marketing 2").click(); });
    await settle();
    expect(useBotsStore.getState().selectedId).toBe("bot_2");
    expect(container.querySelector('[aria-label="Bot runs"]')!.textContent).toContain("All 1");
    expect(container.textContent).not.toContain("TH-149-SCRATCHLOUNGE-6OCT");
  });

  it("dismisses a decision and brings it back", async () => {
    const inbox = mockBots();
    const dismiss = vi.spyOn(botsApi, "dismiss").mockResolvedValue({ run_id: "run_b", dismissed_at: "2026-11-21T10:00:00Z" });
    await act(async () => root.render(<BotsPanel />));
    await settle();
    await openRun("Two budgets raised.");
    inbox.mockResolvedValue({ runs: [{ ...action, dismissed_at: "2026-11-21T10:00:00Z" }, calm] });
    await act(async () => { button("Dismiss").click(); });
    await settle();
    expect(dismiss).toHaveBeenCalledWith("run_b", false);
    expect(button("Bring back")).toBeDefined();
  });

  it("Ask Seleric opens the chat over Monitoring about the run, keeping the user's place", async () => {
    mockBots();
    const createThread = vi.spyOn(useConversationStore.getState(), "createThread").mockResolvedValue(undefined as never);
    const submit = vi.spyOn(useConversationStore.getState(), "submit").mockResolvedValue(undefined as never);
    await act(async () => root.render(<BotsPanel />));
    await settle();
    await openRun("Two budgets raised.");
    expect(button("Open report")).toBeUndefined();
    await act(async () => { button("Ask Seleric").click(); });
    await settle();
    expect(createThread).toHaveBeenCalled();
    expect(submit.mock.calls[0][0]).toContain("TH-149-SCRATCHLOUNGE-6OCT");
    expect(useShellStore.getState().askOpen).toBe(true);
    expect(useShellStore.getState().askContext).toContain("Two budgets raised.");
  });

  it("Approve on a Needs action card files-from-report when nothing is pending", async () => {
    mockBots();
    const approve = vi.spyOn(botsApi, "approveReportProposal").mockResolvedValue({ status: "executed" });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    await act(async () => root.render(<BotsPanel />));
    await settle();
    await openRun("Two budgets raised.");
    expect(container.textContent).toContain("Approve runs the change on Meta now");
    expect(button("Approve").disabled).toBe(true);
    const select = [...container.querySelectorAll("select")].find((s) => s.getAttribute("aria-label") === "Approver")!;
    await act(async () => { select.value = "a@x.com"; select.dispatchEvent(new Event("change", { bubbles: true })); });
    expect(button("Approve").disabled).toBe(false);
    await act(async () => { button("Approve").click(); });
    await settle();
    expect(approve).toHaveBeenCalledWith("bot_1", "run_b", 0, "a@x.com");
  });

  it("Approve uses a filed pending request when one matches the run", async () => {
    mockBots();
    vi.spyOn(botsApi, "proposals").mockResolvedValue({
      proposals: [{
        request_id: "lar_9", bot_run_id: "run_b", status: "previewed", summary: "Cut TH-149-SCRATCHLOUNGE-6OCT daily budget",
        reason: "x", change: "daily_budget: ₹5,000 → ₹3,000", calls: [{ tool: "meta_campaigns_update_budget", arguments: {} }],
        approved_by: null, result: null, created_at: new Date().toISOString(), expires_at: new Date(Date.now() + 3600e3).toISOString(),
      }],
      approvers: ["a@x.com"], enabled: true,
    });
    const decide = vi.spyOn(botsApi, "decideProposal").mockResolvedValue({ status: "executed" });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    await act(async () => root.render(<BotsPanel />));
    await settle();
    const select = [...container.querySelectorAll("select")].find((s) => s.getAttribute("aria-label") === "Approver")!;
    await act(async () => { select.value = "a@x.com"; select.dispatchEvent(new Event("change", { bubbles: true })); });
    await act(async () => { button("Approve").click(); });
    await settle();
    expect(decide).toHaveBeenCalledWith("bot_1", "lar_9", true, "a@x.com");
  });

  it("opens the bot named in the URL, deletes it after confirming, then opens its neighbour", async () => {
    const second: Bot = { ...bot, bot_id: "bot_2", name: "Marketing 2" };
    const third: Bot = { ...bot, bot_id: "bot_3", name: "Marketing 3" };
    let listed = [bot, second, third];
    vi.spyOn(botsApi, "list").mockImplementation(async () => ({ bots: listed }));
    vi.spyOn(botsApi, "templates").mockResolvedValue({ templates: [], read_tools: [] });
    vi.spyOn(botsApi, "get").mockImplementation(async (id) => listed.find((b) => b.bot_id === id)!);
    vi.spyOn(botsApi, "runs").mockResolvedValue({ runs: [] });
    vi.spyOn(botsApi, "activity").mockResolvedValue({ activity: [] });
    vi.spyOn(botsApi, "inbox").mockResolvedValue({ runs: [] });
    vi.spyOn(botsApi, "proposals").mockResolvedValue({ proposals: [], approvers: [], enabled: true });
    const remove = vi.spyOn(botsApi, "remove").mockImplementation(async (id) => { listed = listed.filter((b) => b.bot_id !== id); });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    history.replaceState({}, "", "/?bots=1&bot=bot_2");

    await act(async () => root.render(<BotsPanel />));
    await settle();
    expect(useBotsStore.getState().selectedId).toBe("bot_2");

    await act(async () => { button("Bot settings").click(); });
    expect(location.search).toContain("settings=goal");
    expect(container.textContent).toContain("What this bot is for, in your words.");
    await act(async () => { [...container.querySelectorAll("nav button")].find((b) => b.textContent?.startsWith("Advanced"))!.dispatchEvent(new MouseEvent("click", { bubbles: true })); });
    expect(location.search).toContain("settings=advanced");
    await act(async () => { button("Delete bot").click(); });
    await settle();
    expect(remove).toHaveBeenCalledWith("bot_2");
    expect(location.search).not.toContain("settings");
    expect(useBotsStore.getState().bots.map((b) => b.bot_id)).toEqual(["bot_1", "bot_3"]);
    expect(useBotsStore.getState().selectedId).toBe("bot_3");
    expect(location.search).toContain("bot=bot_3");
    writeRoute({ workspace: "conversation" });
    expect(location.search).not.toContain("bot");
  });

  it("opens a create modal for goal, name and role instead of creating from the template alone", async () => {
    mockBots();
    const made: Bot = { ...bot, bot_id: "bot_new", name: "Spend watch", role: "Paid media",
      instructions: "Flag Meta spend that looks wasted." };
    const create = vi.spyOn(botsApi, "create").mockResolvedValue(made);
    history.replaceState({}, "", "/?ops=bots"); // New bot is on the page of every bot
    await act(async () => root.render(<BotsPanel />));
    await settle();
    await act(async () => { button("New bot").click(); });
    const dialog = document.body;
    expect(dialog.textContent).toContain("Say what this bot is for");
    expect(dialog.textContent).toContain("Watch our Meta ads every day");
    const goal = dialog.querySelector('[data-slot="dialog-content"] textarea') as HTMLTextAreaElement;
    const inputs = [...dialog.querySelectorAll('[data-slot="dialog-content"] input')].filter((el): el is HTMLInputElement =>
      el instanceof HTMLInputElement && el.type !== "checkbox");
    const setArea = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!;
    const setInput = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    await act(async () => {
      setArea.call(goal, "Flag Meta spend that looks wasted.");
      goal.dispatchEvent(new Event("input", { bubbles: true }));
      setInput.call(inputs[0], "Spend watch");
      inputs[0].dispatchEvent(new Event("input", { bubbles: true }));
      setInput.call(inputs[1], "Paid media");
      inputs[1].dispatchEvent(new Event("input", { bubbles: true }));
    });
    await act(async () => { [...dialog.querySelectorAll("button")].find((b) => b.textContent?.trim() === "Create bot")!.click(); });
    await settle();
    expect(create).toHaveBeenCalledWith("marketing", {
      name: "Spend watch", role: "Paid media", instructions: "Flag Meta spend that looks wasted.",
    });
    expect(useBotsStore.getState().selectedId).toBe("bot_new");
  });

  it("does not dump a playbook into New bot — shows a short summary and keeps the YAML playbook on create", async () => {
    const playbook = "Page 1 — ## Weekday result\n" + "x".repeat(400);
    vi.spyOn(botsApi, "list").mockResolvedValue({ bots: [bot] });
    vi.spyOn(botsApi, "templates").mockResolvedValue({
      templates: [
        { template: "campaign_execution", name: "Campaign Execution", role: "Daily brief (PDF)", tools: [],
          goal: "Write the Tilting Heads campaign execution brief as a PDF.", instructions: playbook },
        { template: "marketing", name: "Marketing", role: "Paid media watch (Meta)", tools: [],
          instructions: "Watch our Meta ads every day and tell me when money is being wasted." },
      ],
      read_tools: [],
    });
    vi.spyOn(botsApi, "inbox").mockResolvedValue({ runs: [] });
    const made: Bot = { ...bot, bot_id: "bot_ce", name: "Campaign Execution", template: "campaign_execution",
      instructions: playbook };
    const create = vi.spyOn(botsApi, "create").mockResolvedValue(made);
    useBotsStore.setState({ templates: [] }); // force reload
    history.replaceState({}, "", "/?ops=bots"); // New bot is on the page of every bot
    await act(async () => root.render(<BotsPanel />));
    await settle();
    await act(async () => { button("New bot").click(); });
    const content = document.body.querySelector('[data-slot="dialog-content"]')!;
    expect(content.textContent).toContain("Watch our Meta ads every day"); // marketing is the default
    expect(content.textContent).not.toContain("Page 1 — ## Weekday result");
    const select = content.querySelector("select") as HTMLSelectElement;
    await act(async () => {
      select.value = "campaign_execution";
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    expect(content.textContent).toContain("Write the Tilting Heads campaign execution brief");
    expect(content.textContent).toContain("full brief playbook");
    expect(content.textContent).not.toContain("Page 1 — ## Weekday result");
    expect(content.querySelector("textarea")).toBeNull();
    await act(async () => { [...content.querySelectorAll("button")].find((b) => b.textContent?.trim() === "Create bot")!.click(); });
    await settle();
    expect(create).toHaveBeenCalledWith("campaign_execution", { name: "Campaign Execution", role: "Daily brief (PDF)" });
  });

  it("shows a version conflict and reloads the bot", async () => {
    const { ApiError } = await import("../api/http");
    vi.spyOn(botsApi, "update").mockRejectedValue(new ApiError(409, "bot changed since you opened it (version 4, you had 3)"));
    const get = vi.spyOn(botsApi, "get").mockResolvedValue({ ...bot, version: 4 });
    vi.spyOn(botsApi, "runs").mockResolvedValue({ runs: [] });
    vi.spyOn(botsApi, "activity").mockResolvedValue({ activity: [] });
    useBotsStore.setState({ bot, selectedId: "bot_1" });
    const ok = await useBotsStore.getState().save({ name: "X" });
    expect(ok).toBe(false);
    expect(useBotsStore.getState().error).toContain("changed since");
    await vi.waitFor(() => expect(get).toHaveBeenCalled());
  });
});
