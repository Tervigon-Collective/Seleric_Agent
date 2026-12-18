import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { botsApi, type BotRun, type DayForecast, type PeerMeter, type PlanSummary } from "../api/bots";
import { ForecastMeter } from "../components/ops/ForecastMeter";
import { MeterSettingsDialog } from "../components/marketing/MeterSettings";
import { useLedgerStore } from "../stores/ledger";
import { EntityGauge, pooled } from "../components/marketing/meter";
import { latestPlan, meterPosition, useMeterStore } from "../stores/meter";

const forecast = (over: Partial<DayForecast> = {}): DayForecast => ({
  brand_id: "20",
  day: "2026-12-09",
  p50: 108145,
  forecast: 108145,
  p10: 90000,
  p90: 126300,
  downside: 90000,
  strong: 126300,
  return_rate: 0.15,
  estimated_returns: 108145 / 0.85 - 108145,
  sales_before_returns: 108145 / 0.85,
  margin: 0.42,
  engine: "chronos-2",
  forecast_source: "forecast_metrics",
  age_s: 120,
  ttl_s: 3600,
  fresh: true,
  today: { cut: 15, placement: 70000, pace_target: 80000, reforecast: 99000 },
  ...over,
});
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
beforeEach(() => {
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  useMeterStore.setState({ forecast: null, forecastLoading: false, forecastError: null, campaign: null, ad: null, hot: null, hotError: null, error: null });
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.restoreAllMocks();
  useMeterStore.setState({ forecast: null, forecastLoading: false, forecastError: null, campaign: null, ad: null, hot: null, hotError: null, error: null });
});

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
  it("shows gross + returns (net derived), reforecast and pace, and counts campaigns by band", async () => {
    vi.spyOn(botsApi, "hot").mockRejectedValue(new Error("hot not ready"));
    vi.spyOn(botsApi, "forecast").mockResolvedValue(forecast());
    vi.spyOn(botsApi, "meter").mockResolvedValue(meter);
    await act(async () => root.render(<ForecastMeter />));
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    const f = container.querySelector('[aria-label="Forecast"]')!.textContent;
    expect(f).toContain("Forecasted gross sales and returns");
    expect(f).toContain("Gross sales");
    expect(f).toContain("₹1,27,229"); // gross = net / (1 − 15%)
    expect(f).toContain("Returns");
    expect(f).toContain("−₹19,084");
    expect(f).toContain("Net sales");
    expect(f).toContain("₹1,08,145");
    expect(f).toContain("Low ₹1,05,882");
    expect(f).toContain("High ₹1,48,588");
    expect(f).toContain("Reforecast at 15:00₹99,000");
    expect(f).toContain("88% of the expected pace");
    const m = container.querySelector('[aria-label="Campaign meter"]')!.textContent;
    expect(m).toContain("Good1");
    expect(m).toContain("Average1");
    expect(m).toContain("Bad2");
    expect(m).toContain("View campaigns");
    expect(m).not.toContain("Worst:");
    expect(m).not.toContain("Each needle");
  });

  it("counts only live campaigns on the gauge (paused excluded from counts)", async () => {
    useLedgerStore.setState({ ledger: { decisions: [], server_time: "", campaigns: ["GOOD ONE", "MIDDLE", "CHRISM_MASS-5DEC", "WORSE"].map((name, i) =>
      ({ key: `id=${i}`, name, brand_id: 20, daily_budget: 3000,
         status: name === "WORSE" ? "PAUSED" : "ACTIVE",
         delivering: name !== "WORSE", checked_at: null })) } });
    vi.spyOn(botsApi, "hot").mockRejectedValue(new Error("hot not ready"));
    vi.spyOn(botsApi, "forecast").mockResolvedValue(forecast({ today: null }));
    vi.spyOn(botsApi, "meter").mockResolvedValue(meter);
    await act(async () => root.render(<ForecastMeter />));
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    const m = container.querySelector('[aria-label="Campaign meter"]')!.textContent;
    expect(m).toContain("Good1");
    expect(m).toContain("Average1");
    expect(m).toContain("Bad1");
    expect(m).not.toContain("Worst:");
    useLedgerStore.setState({ ledger: null });
  });

  it("says when there is no forecast yet instead of a number", async () => {
    vi.spyOn(botsApi, "hot").mockRejectedValue(new Error("hot not ready"));
    vi.spyOn(botsApi, "forecast").mockRejectedValue(new Error("forecast not available"));
    vi.spyOn(botsApi, "meter").mockResolvedValue({ level: "campaign", status: "no_plan", settings: meter.settings, version: 0 });
    await act(async () => root.render(<ForecastMeter />));
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    expect(container.textContent).toMatch(/Forecast not available|No forecast yet/);
    expect(container.textContent).toContain("waits for today’s forecast basis");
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
