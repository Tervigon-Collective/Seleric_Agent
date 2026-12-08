import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { botsApi, type BotRun, type PeerMeter, type PlanSummary } from "../api/bots";
import { ForecastMeter } from "../components/ops/ForecastMeter";
import { MeterSettingsDialog } from "../components/marketing/MeterSettings";
import { useBotsStore } from "../stores/bots";
import { useLedgerStore } from "../stores/ledger";
import { EntityGauge, pooled } from "../components/marketing/meter";
import { latestPlan, meterPosition, useMeterStore } from "../stores/meter";

const plan = (over: Partial<PlanSummary> = {}): PlanSummary => ({
  day: "2026-12-08", forecast: 108145, downside: 90000, strong: 126300, mae: 21000, margin: 0.42, return_rate: 0.15,
  today: { cut: 15, placement: 70000, pace_target: 80000, reforecast: 99000 }, ...over,
});
const run = (id: string, at: string, p: PlanSummary | null): BotRun => ({
  run_id: id, bot_id: "bot_ce", bot_name: "Campaign Execution", status: "completed", outcome: "action_needed", trigger_kind: "cron",
  created_at: at, finished_at: null, reason: "", query: "", answer: "", error: null, merged: [], instructions_version: 1, mission_id: null,
  tool_calls: 0, started_at: null, report: p ? { version: 1, eda_checks: [], plan: p } : null,
} as BotRun);
const meter: PeerMeter = {
  level: "campaign", settings: { days: 14, bad_below: -0.5, good_at: 0, min_spend: 1000 }, version: 2,
  window: { start: "2026-11-24", end: "2026-12-07" }, cuts: { low: -0.5, high: 0 }, graded: 4,
  entities: [
    { id: "A", name: "GOOD ONE", campaign: "GOOD ONE", spend: 9000, profit: 2700, per_rupee: 0.3, band: "good", reason: null },
    { id: "B", name: "MIDDLE", campaign: "MIDDLE", spend: 9000, profit: -900, per_rupee: -0.1, band: "average", reason: null },
    { id: "C", name: "CHRISM_MASS-5DEC", campaign: "CHRISM_MASS-5DEC", spend: 9000, profit: -9000, per_rupee: -1, band: "bad", reason: null },
    { id: "D", name: "WORSE", campaign: "WORSE", spend: 9000, profit: -5400, per_rupee: -0.6, band: "bad", reason: null },
  ],
};

let container: HTMLDivElement;
let root: Root;
beforeEach(() => { container = document.createElement("div"); document.body.appendChild(container); root = createRoot(container); });
afterEach(() => { act(() => root.unmount()); container.remove(); vi.restoreAllMocks(); useMeterStore.setState({ campaign: null, ad: null, error: null }); });

describe("D-281 helpers", () => {
  it("takes the newest plan saved today, never an earlier day's", () => {
    const now = new Date("2026-12-08T11:00:00Z");
    const runs = [run("old", "2026-12-07T15:00:00Z", plan({ day: "2026-12-07" })), run("a", "2026-12-08T09:45:00Z", plan()),
      run("b", "2026-12-08T10:45:00Z", plan({ forecast: 1 })), run("none", "2026-12-08T10:50:00Z", null)];
    expect(latestPlan(runs, now)?.run.run_id).toBe("b");
    expect(latestPlan([runs[0]], now)).toBeNull();
  });

  it("places a value in its third of the meter", () => {
    const cuts = { low: -0.4, high: 0.1 };
    expect(meterPosition(-1, cuts, -1, 0.3)).toBe(0);
    expect(meterPosition(-0.15, cuts, -1, 0.3)).toBeCloseTo(0.5);
    expect(meterPosition(0.3, cuts, -1, 0.3)).toBe(1);
  });

  it("pools campaigns as one: total profit over total spend", () => {
    expect(pooled(meter.entities!)).toBeCloseTo((2700 - 900 - 9000 - 5400) / 36000);
    expect(pooled([])).toBeNull();
  });
});

describe("On track: forecast and campaign meter", () => {
  it("shows the forecast with its range, the reforecast and the pace, and counts campaigns by band with the worst named", async () => {
    useBotsStore.setState({ inbox: [run("b", new Date().toISOString(), plan({ day: new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date()) }))] });
    vi.spyOn(botsApi, "meter").mockResolvedValue(meter);
    await act(async () => root.render(<ForecastMeter />));
    await act(async () => { await Promise.resolve(); });
    const f = container.querySelector('[aria-label="Forecast"]')!.textContent;
    expect(f).toContain("₹1,08,145");
    expect(f).toContain("range ₹90,000–₹1,26,300");
    expect(f).toContain("Reforecast at 15:00: ₹99,000");
    expect(f).toContain("88% of the expected pace");
    const m = container.querySelector('[aria-label="Campaign meter"]')!.textContent;
    expect(m).toContain("Good1");
    expect(m).toContain("Average1");
    expect(m).toContain("Bad2"); // no ledger loaded: every graded campaign counts
    // pooled −₹0.35 per ₹: loses money, but less than the ₹0.50 Bad line → Average
    expect(container.querySelector('[aria-label^="All live campaigns"]')?.getAttribute("aria-label")).toBe("All live campaigns: Average, −₹0.35 per ₹");
    expect(m).toContain("−₹0.50");
    expect(m).toContain("+₹0.00");
    expect(m).toContain("Good makes money, Bad loses more than ₹0.50 per ₹");
    expect(m).toContain("Worst: CHRISM_MASS-5DEC, WORSE");
    expect(m).toContain("profit per ₹ over the last 14 days");
    useBotsStore.setState({ inbox: [] });
  });

  it("counts and names only live campaigns, though paused ones still set the cut points", async () => {
    useBotsStore.setState({ inbox: [] });
    useLedgerStore.setState({ ledger: { decisions: [], server_time: "", campaigns: ["GOOD ONE", "MIDDLE", "CHRISM_MASS-5DEC", "WORSE"].map((name, i) =>
      ({ key: `id=${i}`, name, brand_id: 20, daily_budget: 3000, status: name === "WORSE" ? "PAUSED" : "ACTIVE", checked_at: null })) } });
    vi.spyOn(botsApi, "meter").mockResolvedValue(meter);
    await act(async () => root.render(<ForecastMeter />));
    await act(async () => { await Promise.resolve(); });
    const m = container.querySelector('[aria-label="Campaign meter"]')!.textContent;
    expect(m).toContain("Good1");
    expect(m).toContain("Average1");
    expect(m).toContain("Bad1");
    expect(container.querySelector('[aria-label^="All live campaigns"]')?.getAttribute("aria-label")).toBe("All live campaigns: Average, −₹0.27 per ₹");
    expect(m).toContain("Worst: CHRISM_MASS-5DEC");
    expect(m).not.toContain("WORSE");
    useLedgerStore.setState({ ledger: null });
  });

  it("says when there is no plan yet instead of a number", async () => {
    useBotsStore.setState({ inbox: [] });
    vi.spyOn(botsApi, "meter").mockResolvedValue({ level: "campaign", status: "no_plan", settings: meter.settings, version: 0 });
    await act(async () => root.render(<ForecastMeter />));
    await act(async () => { await Promise.resolve(); });
    expect(container.textContent).toContain("No forecast yet today");
    expect(container.textContent).toContain("starts with Campaign Execution's next brief");
  });
});

describe("Campaign and ad gauges", () => {
  it("puts each campaign's needle in its band and says why when there is none", async () => {
    await act(async () => root.render(<>{meter.entities!.map((e) => <EntityGauge key={e.id} e={e} m={meter} />)}
      <EntityGauge e={{ ...meter.entities![0], id: "T", band: null, reason: "low_spend" }} m={meter} /></>));
    const dials = [...container.querySelectorAll('svg[role="img"]')].map((d) => d.getAttribute("aria-label"));
    expect(dials).toEqual(["Good: +₹0.30 per ₹", "Average: −₹0.10 per ₹", "Bad: −₹1.00 per ₹", "Bad: −₹0.60 per ₹"]);
    expect(container.textContent).toContain("Too little spend to grade");
  });
});

describe("Campaign meter settings", () => {
  it("saves the profit-per-rupee lines with the version it read, and shows a conflict", async () => {
    vi.spyOn(botsApi, "meterSettings").mockResolvedValue({ value: meter.settings, version: 2, defaults: meter.settings });
    const save = vi.spyOn(botsApi, "saveMeterSettings").mockRejectedValue(new Error("the meter settings changed since you opened them"));
    await act(async () => root.render(<MeterSettingsDialog open onOpenChange={() => undefined} />));
    await act(async () => { await Promise.resolve(); });
    const input = [...document.body.querySelectorAll("input")].find((i) => i.closest("label")?.textContent?.startsWith("Bad below"))!;
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    await act(async () => { setter.call(input, "-0.3"); input.dispatchEvent(new Event("input", { bubbles: true })); });
    await act(async () => { [...document.body.querySelectorAll("button")].find((b) => b.textContent === "Save")!.click(); });
    expect(save).toHaveBeenCalledWith(2, { days: 14, bad_below: -0.3, good_at: 0, min_spend: 1000 });
    expect(document.body.querySelector('[role="alert"]')?.textContent).toContain("changed since you opened them");
  });
});
