import { create } from "zustand";
import { botsApi, type BotRun, type PeerMeter, type PlanSummary } from "../api/bots";

/** D-281: the campaign and ad meters (Today, Campaigns, a campaign's ads). The server caches each for 15 minutes. */
interface MeterStore {
  campaign: PeerMeter | null;
  ad: PeerMeter | null;
  error: string | null;
  load: (level?: "campaign" | "ad") => Promise<void>;
}

export const useMeterStore = create<MeterStore>((set) => ({
  campaign: null,
  ad: null,
  error: null,
  load: async (level = "campaign") => {
    try { set({ [level]: await botsApi.meter(level), error: null } as Partial<MeterStore>); }
    catch (e) { set({ error: e instanceof Error ? e.message : String(e) }); }
  },
}));

const IST_DAY = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" });

/** The newest plan a brief saved today (IST), and which run said it. Nothing from an earlier day: it would be stale. */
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
