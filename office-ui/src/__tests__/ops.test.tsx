import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DomainView, MetricView, MonitoringState } from "../api/monitoring";
import { monitoringApi } from "../api/monitoring";
import { MonitoringConfig } from "../components/ops/MonitoringConfig";
import { OpsDashboard } from "../components/ops/OpsDashboard";
import { formatMove, formatValue, thresholdUnit } from "../components/ops/format";
import { draftFromConfig, isDirty, toBody, useMonitoringStore } from "../stores/monitoring";
import { botsApi, type BotRun, type Ledger, type LedgerDecision } from "../api/bots";
import { useApproverStore } from "../hooks/useBotProposals";
import { useLedgerStore } from "../stores/ledger";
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

const btnIn = (el: Element, label: string) => [...el.querySelectorAll("button")].find((b) => b.textContent?.trim() === label)!;
const brief = (run_id: string, bot_id: string, bot_name: string, entity: string): BotRun => ({
  run_id, bot_id, bot_name, status: "completed", outcome: "action_needed", trigger_kind: "signal", trigger_id: null,
  created_at: new Date().toISOString(), finished_at: null, reason: "alert", query: "", answer: "x\nOUTCOME: action_needed — cut it",
  error: null, merged: [], instructions_version: 1, mission_id: null, tool_calls: 0, started_at: null,
  report: { version: 1, headline: `Cut ${entity}.`, eda_checks: [], proposals: [
    { entity, field: "daily budget", current: 4000, proposed: 3600, condition: "", reason: "Spend ran ahead of sales." }] },
});
const change = (id: string, run_id: string, bot_id: string, name: string, over: Partial<LedgerDecision> = {}): LedgerDecision => ({
  decision_id: id, brand_id: 20, campaign_key: `id=${id}`, campaign_name: name, change: "cut", state: "recommended",
  before_value: 4000, after_value: 3600, taken_by: null, taken_at: null, thread_id: null, events: [], checkpoints: [],
  recommended_by: [{ run_id, bot: "Marketing", at: new Date().toISOString(), current: 4000, proposed: 3600, reason: "Spend ran ahead of sales." }],
  created_at: new Date().toISOString(), updated_at: new Date().toISOString(),
  source: { run_id, bot_id, index: 0, proposal: { entity: name, field: "daily budget", current: over.before_value ?? 4000, proposed: over.after_value ?? 3600, condition: "", reason: "Spend ran ahead of sales." } },
  live: { state: "open" }, ...over,
});
const ledgerWith = (decisions: LedgerDecision[]): Ledger => ({ decisions, campaigns: [], server_time: new Date().toISOString() });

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

  it("each Marketing page stands on its own; the Alert log is one button from Campaigns and leads back", async () => {
    useMonitoringStore.setState({ state: stateWith(domain()) });
    useLedgerStore.setState({ ledger: ledgerWith([]) });
    useShellStore.setState({ workspace: "ops", opsPage: "campaigns" });
    await act(async () => root.render(<OpsDashboard />));
    expect(container.querySelector("h1")?.textContent).toBe("Campaigns");
    expect(container.querySelector('[role="tab"]')).toBeNull();
    await act(async () => btnIn(container, "Alert log").click());
    expect(useShellStore.getState().opsPage).toBe("notifications");
    expect(container.querySelector("h1")?.textContent).toBe("Alert log");
    await act(async () => btnIn(container, "Campaigns").click());
    expect(useShellStore.getState().opsPage).toBe("campaigns");
  });

  it("Today: a flagged brief is advice under On track; Decide holds only changes that can be run, and the nav count matches", async () => {
    useMonitoringStore.setState({ state: stateWith(domain()) });
    useShellStore.setState({ workspace: "ops", opsPage: "dashboard" });
    useBotsStore.setState({ inbox: [brief("run_b", "bot_1", "Campaign Execution", "PAWTECH")] });
    useLedgerStore.setState({ ledger: ledgerWith([change("d1", "run_b", "bot_1", "PAWTECH"), change("d2", "run_b", "bot_1", "GONE", { live: { state: "done", note: "Already on Meta." } })]) });
    vi.spyOn(botsApi, "proposals").mockResolvedValue({ proposals: [], approvers: ["a@x.com"], enabled: true });
    await act(async () => root.render(<OpsDashboard />));
    const onTrack = container.querySelector('[aria-label="On track"]')!;
    expect(onTrack.textContent).toContain("Cut PAWTECH.");
    expect(onTrack.textContent).toContain("Campaign Execution bot");
    const decide = container.querySelector('[aria-label="Decide"]')!;
    expect(decide.querySelector("h2")?.textContent).toBe("2Decide1");
    expect(decide.textContent).toContain("PAWTECH");
    expect(decide.textContent).not.toContain("GONE");
    expect(decide.textContent).toContain("−₹400 a day · −10%");
    useBotsStore.setState({ inbox: [] });
  });

  it("Approve on Today runs the newest brief's proposal for its bot, as the approver picked once", async () => {
    useMonitoringStore.setState({ state: stateWith(domain()) });
    useShellStore.setState({ workspace: "ops", opsPage: "dashboard" });
    useApproverStore.setState({ approver: "" });
    useLedgerStore.setState({ ledger: ledgerWith([change("d1", "run_1", "bot_1", "AAA"), change("d2", "run_2", "bot_2", "BBB", { before_value: 9000, after_value: 6000 })]) });
    vi.spyOn(botsApi, "proposals").mockResolvedValue({ proposals: [], approvers: ["a@x.com"], enabled: true });
    vi.spyOn(botsApi, "inbox").mockResolvedValue({ runs: [] });
    const reload = vi.spyOn(botsApi, "decisions").mockResolvedValue(ledgerWith([]));
    const approve = vi.spyOn(botsApi, "approveReportProposal").mockResolvedValue({ status: "executed" });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const settle = () => act(async () => { for (let i = 0; i < 5; i++) await Promise.resolve(); });
    await act(async () => root.render(<OpsDashboard />));
    await settle();
    const decide = container.querySelector('[aria-label="Decide"]')!;
    const approveBbb = [...decide.querySelectorAll("button")].find((b) => b.getAttribute("aria-label")?.startsWith("Approve: Cut BBB"))!;
    expect(approveBbb.disabled).toBe(true); // nobody named yet
    const select = decide.querySelector<HTMLSelectElement>('select[aria-label="Approver"]')!;
    await act(async () => { select.value = "a@x.com"; select.dispatchEvent(new Event("change", { bubbles: true })); });
    await act(async () => approveBbb.click());
    await settle();
    expect(approve).toHaveBeenCalledWith("bot_2", "run_2", 0, "a@x.com");
    expect(reload).toHaveBeenCalled();
  });

  it("Did it work follows each change taken through its 3, 24 and 72 hour readings and opens its thread", async () => {
    useMonitoringStore.setState({ state: stateWith(domain()) });
    useShellStore.setState({ workspace: "ops", opsPage: "dashboard" });
    useLedgerStore.setState({ ledger: ledgerWith([change("t1", "run_1", "bot_1", "CRABDASH", {
      state: "taken", source: null, live: null, taken_by: "Meta (Ads Manager or API)", taken_at: new Date(Date.now() - 5 * 3600e3).toISOString(),
      thread_id: "thread_d1", checkpoints: [3],
      events: [{ at: "2026-12-08T04:42:26Z", text: "**Budget changed** on Meta: ₹7,000 → ₹3,000 a day." },
        { at: "2026-12-08T07:42:40Z", text: "**3 h follow-up** (11:00 – 12:59 IST): spend ₹188 (usual ₹257)." }] })]) });
    const select = vi.spyOn(useConversationStore.getState(), "selectThread").mockResolvedValue(undefined as never);
    await act(async () => root.render(<OpsDashboard />));
    const did = container.querySelector('[aria-label="Did it work"]')!;
    expect(did.textContent).toContain("CRABDASH");
    expect(did.textContent).toContain("seen on Meta");
    expect(did.textContent).toContain("3 h follow-up: (11:00 – 12:59 IST): spend ₹188 (usual ₹257).");
    expect(did.textContent).toContain("24 h · next");
    await act(async () => btnIn(did, "Follow-up thread").click());
    expect(select).toHaveBeenCalledWith("thread_d1");
    expect(useShellStore.getState().workspace).toBe("conversation");
  });

  it("a campaign opens with its waiting change, open alerts and this week's changes", async () => {
    history.replaceState({}, "", "/?ops=campaigns&campaign=PAWTECH");
    useShellStore.setState({ workspace: "ops", opsPage: "campaigns" });
    vi.spyOn(botsApi, "proposals").mockResolvedValue({ proposals: [], approvers: ["a@x.com"], enabled: true });
    useLedgerStore.setState({ ledger: { ...ledgerWith([change("d1", "run_1", "bot_1", "PAWTECH"),
      change("t0", "run_0", "bot_1", "PAWTECH", { state: "taken", change: "resume", source: null, taken_at: "2026-12-07T05:00:00Z", taken_by: "Meta (Ads Manager or API)" })]),
      campaigns: [{ key: "id=1", name: "PAWTECH", brand_id: 20, daily_budget: 4000, status: "ACTIVE", checked_at: "2026-12-08T07:50:00Z" }] } });
    await act(async () => root.render(<OpsDashboard />));
    expect(container.querySelector("h1")?.textContent).toBe("PAWTECH");
    expect(container.textContent).toContain("₹4,000 a day");
    expect(container.querySelector('[aria-label="Waiting for approval"]')?.textContent).toContain("₹3,600");
    expect(container.querySelector('[aria-label="Open alerts"]')?.textContent).toContain("No open alert");
    expect(container.querySelector('[aria-label="History"]')?.textContent).toContain("Restart");
    history.replaceState({}, "", "/");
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
