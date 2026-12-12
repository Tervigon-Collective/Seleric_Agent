import { create } from "zustand";
import { botsApi, type BotRun, type DayForecast, type PeerMeter, type PlanSummary } from "../api/bots";

/** Shared day forecast + campaign/ad meters. Forecast refresh-on-read (1h TTL) is server-side. */
interface MeterStore {
  forecast: DayForecast | null;
  forecastLoading: boolean;
  forecastError: string | null;
  campaign: PeerMeter | null;
  ad: PeerMeter | null;
  error: string | null;
  loadForecast: (force?: boolean) => Promise<void>;
  load: (level?: "campaign" | "ad") => Promise<void>;
}

export const useMeterStore = create<MeterStore>((set) => ({
  forecast: null,
  forecastLoading: false,
  forecastError: null,
  campaign: null,
  ad: null,
  error: null,
  loadForecast: async (force = false) => {
    set({ forecastLoading: true });
    try {
      set({ forecast: await botsApi.forecast("20", force), forecastError: null, forecastLoading: false });
    } catch (e) {
      set({ forecastError: e instanceof Error ? e.message : String(e), forecastLoading: false });
    }
  },
  load: async (level = "campaign") => {
    try { set({ [level]: await botsApi.meter(level), error: null } as Partial<MeterStore>); }
    catch (e) { set({ error: e instanceof Error ? e.message : String(e) }); }
  },
}));

const IST_DAY = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" });

/** @deprecated Inbox plan helper — On track now uses /v1/bots/forecast. */
export function latestPlan(runs: BotRun[], now = new Date()): { plan: PlanSummary; run: BotRun } | null {
  const today = IST_DAY.format(now);
  const run = runs.filter((r) => r.report?.plan && r.report.plan.day === today)
    .sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  return run ? { plan: run.report!.plan!, run } : null;
}

/** Where a value sits on a three-part meter: Bad, Average and Good each take a third; inside a part by its range. */
export function meterPosition(v: number, cuts: { low: number; high: number }, lo: number, hi: number): number {
  const part = (x: number, a: number, b: number) => (b > a ? Math.min(1, Math.max(0, (x - a) / (b - a))) : 0.5);
  if (v < cuts.low) return part(v, Math.min(lo, cuts.low), cuts.low) / 3;
  if (v > cuts.high) return 2 / 3 + part(v, cuts.high, Math.max(hi, cuts.high)) / 3;
  return 1 / 3 + part(v, cuts.low, cuts.high) / 3;
}
