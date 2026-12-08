import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DomainView, MetricView, MonitoringState } from "../api/monitoring";
import { monitoringApi } from "../api/monitoring";
import { MonitoringConfig } from "../components/ops/MonitoringConfig";
import { OpsDashboard } from "../components/ops/OpsDashboard";
import { formatMove, formatValue, thresholdUnit } from "../components/ops/format";
import { draftFromConfig, isDirty, toBody, useMonitoringStore } from "../stores/monitoring";
import { botsApi, type BotRun } from "../api/bots";
import { useBotsStore } from "../stores/bots";
import { useConversationStore } from "../stores/conversation";
import { useShellStore } from "../stores/shell";

const metric = (over: Partial<MetricView> = {}): MetricView => ({
  metric_id: "orders", name: "Orders", label: null, unit: "count", display: "count", shape: "additive", value: 40, observed_on: "2026-10-28", status: "alert",
  polarity_known: true, direction_bad: "down", rule: null, freshness: "CURRENT", quality_flags: [],
  series: Array.from({ length: 28 }, (_, i) => ({ ts: `2026-10-${String(i + 1).padStart(2, "0")}`, value: i === 27 ? 40 : 100 })),
  judgement: { status: "alert", shape: "additive", basis: "weekday", observed: 40, expected: 100, low: 80, high: 120, z: -9, direction: "down", is_anomaly: true, worse_by: 60, unit: "%", delta_pct: -60, reason: "outside its normal range the bad way", history_points: 27, observed_on: "2026-10-28" },
  ...over,
});

const domain = (over: Partial<DomainView> = {}): DomainView => ({
  id: "commerce", title: "Commerce", description: "Orders and sales", enabled: true, custom: false, version: 0,
  updated_at: null, updated_by: null, pending: false, counts: { alert: 1 },
  metrics: [{ metric_id: "orders", catalogue_metric: "orders", label: null, alert: null, direction_bad: null, headline: true, filters: {} }],
  snapshot: { status: "OK", as_of: "2026-10-28", computed_at: "2026-10-29T10:00:00Z", age_s: 120, stale: false, window: {}, signals: ["orders: outside its normal range the bad way"], metrics: [metric()] },
  ...over,
});

const stateWith = (d: DomainView): MonitoringState => ({ interval_s: 900, max_metrics_per_domain: 3, domains: [d] });

let container: HTMLDivElement;
let root: Root;
beforeEach(() => {
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  useMonitoringStore.setState({ state: null, drafts: {}, catalogue: {}, busy: {}, notice: {}, error: null, loading: false });
});
afterEach(() => { act(() => root.unmount()); container.remove(); vi.restoreAllMocks(); });

describe("formatting", () => {
  it("shows ratios as percent, rupees with Indian grouping, and never a percent for a signed move", () => {
    expect(formatValue(0.0207, "ratio")).toBe("2.07%");
    expect(formatValue(1234567, "INR")).toBe("₹12,34,567");
    expect(formatValue(-5150, "INR")).toBe("−₹5,150");
    expect(formatValue(null, "INR")).toBe("–");
    expect(formatValue(1.5276, "ratio", "multiple")).toBe("1.53x");
    expect(formatValue(0.0207, "ratio", "percent")).toBe("2.07%");
    expect(formatMove(3200, "abs", "currency")).toBe("₹3,200 worse than expected");
    expect(formatMove(0.01, "%")).toBe("as expected");
    expect(formatMove(-1.5, "pp")).toBe("1.5 pp better than expected");
    expect(thresholdUnit("ratio", null)).toBe("pp");
    expect(thresholdUnit("additive", "INR")).toBe("%");
  });
});

describe("monitoring store", () => {
  it("sends only the user's choices and tracks unsaved edits", () => {
    const d = domain();
    const draft = draftFromConfig(d.metrics, d.enabled);
    expect(isDirty(d, draft)).toBe(false);
    const edited = { ...draft, metrics: [{ ...draft.metrics[0], label: " Orders placed ", alert: { on: "worse_by" as const, threshold: 15 } }] };
    expect(isDirty(d, edited)).toBe(true);
    expect(toBody(edited, 4)).toEqual({
      enabled: true, expected_version: 4,
      metrics: [{ metric_id: "orders", label: "Orders placed", alert: { on: "worse_by", threshold: 15 }, headline: true }],
    });
  });

  it("stops adding metrics at the server's cap", () => {
    useMonitoringStore.setState({ state: stateWith(domain()), drafts: { commerce: draftFromConfig(domain().metrics, true) } });
    const { toggleMetric } = useMonitoringStore.getState();
    toggleMetric("commerce", "a", true); toggleMetric("commerce", "b", true); toggleMetric("commerce", "c", true);
    expect(useMonitoringStore.getState().drafts.commerce.metrics.map((m) => m.metric_id)).toEqual(["orders", "a", "b"]);
  });

  it("saves, then fetches fresh numbers, and surfaces a server refusal without losing the draft", async () => {
    const saved = domain({ custom: true, version: 1 });
    vi.spyOn(monitoringApi, "save").mockResolvedValue(saved);
    vi.spyOn(monitoringApi, "refresh").mockResolvedValue(saved);
    useMonitoringStore.setState({ state: stateWith(domain()), drafts: { commerce: draftFromConfig(domain().metrics, true) } });
    await useMonitoringStore.getState().save("commerce");
    expect(monitoringApi.save).toHaveBeenCalledWith("commerce", expect.objectContaining({ expected_version: 0 }));
    expect(useMonitoringStore.getState().state?.domains[0].version).toBe(1);

    const { ApiError } = await import("../api/http");
    vi.spyOn(monitoringApi, "save").mockRejectedValue(new ApiError(422, "ghost is not in the metric catalogue"));
    useMonitoringStore.getState().toggleMetric("commerce", "x", true);
    await useMonitoringStore.getState().save("commerce");
    expect(useMonitoringStore.getState().notice.commerce).toEqual({ kind: "error", text: "ghost is not in the metric catalogue" });
    expect(useMonitoringStore.getState().drafts.commerce.metrics.some((m) => m.metric_id === "x")).toBe(true);
  });
});

describe("screens", () => {
  it("dashboard says where things stand and diagnoses each alert against its expected value", () => {
    useMonitoringStore.setState({ state: stateWith(domain()) });
    act(() => root.render(<OpsDashboard />));
    expect(container.querySelector('[data-slot="ops-state"]')?.textContent).toContain("1 metric needs attention");
    expect(container.querySelector('[data-slot="ops-headline"]')?.textContent).toContain("Orders");
    expect(container.querySelector('[aria-label="Diagnosis"]')?.textContent).toContain("40 against 100 expected, in Commerce.");
  });

  it("a normal metric is not diagnosed", () => {
    const ok = metric({ status: "ok", judgement: { ...metric().judgement!, status: "ok", worse_by: -30 } });
    useMonitoringStore.setState({ state: stateWith(domain({ snapshot: { ...domain().snapshot!, metrics: [ok] } })) });
    act(() => root.render(<OpsDashboard />));
    expect(container.querySelector('[aria-label="Diagnosis"]')?.textContent).toContain("Nothing is outside its normal range");
  });

  it("says plainly when nothing has been read yet instead of an all-clear", () => {
    useMonitoringStore.setState({ state: stateWith(domain({ snapshot: null })) });
    act(() => root.render(<OpsDashboard />));
    expect(container.textContent).toContain("No numbers yet");
  });

  it("shows Today, Bots and Alerts, and keeps the section when a tab is clicked again", () => {
    useMonitoringStore.setState({ state: stateWith(domain()) });
    useShellStore.setState({ workspace: "ops", opsPage: "notifications" });
    act(() => root.render(<OpsDashboard />));
    const tabs = () => [...container.querySelectorAll('[role="tab"]')] as HTMLButtonElement[];
    const tab = (name: string) => tabs().find((el) => el.textContent?.startsWith(name))!;
    const press = (el: HTMLElement) => el.dispatchEvent(new MouseEvent("mousedown", { button: 0, bubbles: true }));
    expect(tabs().map((t) => t.textContent)).toEqual(["Today", "Bots", "Alerts"]);
    expect(tab("Alerts").getAttribute("data-state")).toBe("active");
    act(() => { press(tab("Today")); press(tab("Today")); });
    expect(tab("Today").getAttribute("data-state")).toBe("active");
    expect(useShellStore.getState().opsPage).toBe("dashboard");
    act(() => { press(tab("Bots")); });
    expect(useShellStore.getState().opsPage).toBe("bots");
  });

  it("Today lists a bot's brief as a decision, says where it came from, and opens it beside the list", () => {
    useMonitoringStore.setState({ state: stateWith(domain()) });
    useShellStore.setState({ workspace: "ops", opsPage: "dashboard" });
    useBotsStore.setState({ inbox: [{
      run_id: "run_b", bot_id: "bot_1", bot_name: "Campaign Execution", status: "completed", outcome: "action_needed", trigger_kind: "cron",
      created_at: new Date().toISOString(), finished_at: null, reason: "schedule '15 10-23 * * *' (Asia/Kolkata), due x", query: "",
      answer: "**Hold budgets.**\nOUTCOME: action_needed — review two cuts", error: null, merged: [], instructions_version: 1,
      mission_id: null, tool_calls: 0, started_at: null,
      report: { version: 1, headline: "Hold budgets.", eda_checks: [], proposals: [
        { entity: "PAWTECH", field: "daily budget", current: 4000, proposed: 3600, condition: "", reason: "Spend ran ahead of sales." }] },
    }] });
    act(() => root.render(<OpsDashboard />));
    const queue = container.querySelector('[aria-label="Needs your decision"]')!;
    expect(queue.textContent).toContain("Needs your decision 1");
    expect(queue.textContent).toContain("Campaign Execution bot");
    expect(queue.textContent).toContain("1 to approve");
    expect(queue.textContent).toContain("Next step: Review two cuts");
    expect(queue.textContent).toContain("PAWTECH₹4,000 → ₹3,600 daily budget");
    expect(container.textContent).not.toContain("Autonomy");
    useBotsStore.setState({ inbox: [] });
  });

  it("Approve on Today acts for the bot of the item opened, and Dismiss takes the item off the list", async () => {
    const brief = (run_id: string, bot_id: string, bot_name: string, entity: string): BotRun => ({
      run_id, bot_id, bot_name, status: "completed", outcome: "action_needed", trigger_kind: "signal", trigger_id: null,
      created_at: new Date().toISOString(), finished_at: null, reason: "alert", query: "", answer: "x\nOUTCOME: action_needed — cut it",
      error: null, merged: [], instructions_version: 1, mission_id: null, tool_calls: 0, started_at: null,
      report: { version: 1, headline: `Cut ${entity}.`, eda_checks: [], proposals: [
        { entity, field: "daily budget", current: 4000, proposed: 3600, condition: "", reason: "r" }] },
    });
    const first = brief("run_1", "bot_1", "Marketing", "AAA"), second = brief("run_2", "bot_2", "Campaign Execution", "BBB");
    useMonitoringStore.setState({ state: stateWith(domain()) });
    useShellStore.setState({ workspace: "ops", opsPage: "dashboard" });
    useBotsStore.setState({ inbox: [first, second] });
    vi.spyOn(botsApi, "proposals").mockResolvedValue({ proposals: [], approvers: ["a@x.com"], enabled: true });
    const approve = vi.spyOn(botsApi, "approveReportProposal").mockResolvedValue({ status: "executed" });
    vi.spyOn(botsApi, "dismiss").mockResolvedValue({ run_id: "run_2", dismissed_at: "now" });
    vi.spyOn(botsApi, "inbox").mockResolvedValue({ runs: [first, { ...second, dismissed_at: "now" }] });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const settle = () => act(async () => { for (let i = 0; i < 5; i++) await Promise.resolve(); });
    await act(async () => root.render(<OpsDashboard />));
    await settle();
    const queue = () => container.querySelector('[aria-label="Needs your decision"]')!;
    const btn = (name: string) => [...queue().querySelectorAll("button")].find((b) => b.textContent?.trim() === name || b.textContent?.startsWith(name))!;
    await act(async () => { btn("Cut BBB.").click(); });
    await settle();
    const select = [...queue().querySelectorAll("select")].find((el) => el.getAttribute("aria-label") === "Approver")!;
    await act(async () => { select.value = "a@x.com"; select.dispatchEvent(new Event("change", { bubbles: true })); });
    await act(async () => { btn("Approve").click(); });
    await settle();
    expect(approve).toHaveBeenCalledWith("bot_2", "run_2", 0, "a@x.com");
    await act(async () => { btn("Dismiss").click(); });
    await settle();
    expect(queue().textContent).toContain("Needs your decision 1");
    expect(queue().textContent).not.toContain("Cut BBB.");
    useBotsStore.setState({ inbox: [] });
  });

  it("a recommendation Meta has overtaken says why, offers no Approve, and links its decision thread", async () => {
    useMonitoringStore.setState({ state: stateWith(domain()) });
    useShellStore.setState({ workspace: "ops", opsPage: "dashboard" });
    useBotsStore.setState({ inbox: [{
      run_id: "run_c", bot_id: "bot_1", bot_name: "Campaign Execution", status: "completed", outcome: "action_needed", trigger_kind: "cron",
      trigger_id: "trg_h", created_at: new Date().toISOString(), finished_at: null, reason: "", query: "", answer: "x\nOUTCOME: action_needed — two cuts",
      error: null, merged: [], instructions_version: 1, mission_id: null, tool_calls: 0, started_at: null,
      report: { version: 1, headline: "Cut two budgets.", eda_checks: [], proposals: [
        { entity: "PAWTECH-2DEC-UGC", field: "daily budget", current: 4000, proposed: 3600, condition: "", reason: "r",
          live: { state: "not_running", note: "Not running now: none of its ads is active, so this change would do nothing." }, thread_id: "thread_d1" },
        { entity: "CRABDASH", field: "daily budget", current: 3000, proposed: 2700, condition: "", reason: "r", live: { state: "open" } }] },
    }] });
    vi.spyOn(botsApi, "proposals").mockResolvedValue({ proposals: [], approvers: ["a@x.com"], enabled: true });
    const select = vi.spyOn(useConversationStore.getState(), "selectThread").mockResolvedValue(undefined as never);
    await act(async () => root.render(<OpsDashboard />));
    const queue = container.querySelector('[aria-label="Needs your decision"]')!;
    expect(queue.textContent).toContain("1 to approve");
    expect(queue.textContent).toContain("Not running now: none of its ads is active");
    const approves = [...queue.querySelectorAll("button")].filter((b) => b.textContent === "Approve");
    expect(approves.map((b) => b.getAttribute("aria-label"))).toEqual(["Approve: CRABDASH"]);
    await act(async () => { [...queue.querySelectorAll("button")].find((b) => b.textContent === "Follow-up thread")!.click(); });
    expect(select).toHaveBeenCalledWith("thread_d1");
    expect(useShellStore.getState().workspace).toBe("conversation");
    useBotsStore.setState({ inbox: [] });
  });

  it("monitoring page shows the selection per domain and enables Save only after an edit", () => {
    useMonitoringStore.setState({ state: stateWith(domain()), drafts: { commerce: draftFromConfig(domain().metrics, true) } });
    act(() => root.render(<MonitoringConfig />));
    const save = [...container.querySelectorAll("button")].find((b) => b.textContent?.includes("Save"))!;
    expect(save.disabled).toBe(true);
    expect(container.querySelector('[aria-label="Metrics monitored in Commerce"]')?.children.length).toBe(1);
    act(() => useMonitoringStore.getState().updateMetric("commerce", "orders", { label: "Orders placed" }));
    expect(save.disabled).toBe(false);
    expect(container.textContent).toContain("Unsaved changes");
  });
});
