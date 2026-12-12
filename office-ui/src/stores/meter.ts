import { create } from "zustand";
import { botsApi, type BotRun, type DayForecast, type HotSnapshot, type PeerMeter, type PlanSummary } from "../api/bots";

/** Shared day forecast + campaign/ad meters + hot SQLite snapshot. */
interface MeterStore {
  forecast: DayForecast | null;
  forecastLoading: boolean;
  forecastError: string | null;
  campaign: PeerMeter | null;
  ad: PeerMeter | null;
  hot: HotSnapshot | null;
  hotError: string | null;
  error: string | null;
  loadForecast: (force?: boolean) => Promise<void>;
  loadHot: () => Promise<void>;
  load: (level?: "campaign" | "ad") => Promise<void>;
}

function peerFromHot(hot: HotSnapshot): PeerMeter | null {
  const g = hot.campaign_grades;
  if (!g?.entities?.length) return null;
  const rates = hot.rates;
  return {
    level: "campaign",
    settings: { days: g.window_days ?? 14, bad_below: -0.5, good_at: 0, min_spend: 1000 },
    version: 0,
    basis: rates?.margin != null && rates?.return_rate != null
      ? { margin: rates.margin, return_rate: rates.return_rate, plan_at: rates.as_of || hot.refreshed_at || "" }
      : undefined,
    cuts: { low: -0.5, high: 0 },
    graded: g.entities.filter((e) => e.band).length,
    entities: g.entities,
  };
}

function forecastFromHot(hot: HotSnapshot): DayForecast | null {
  const f = hot.forecast;
  if (!f || f.p50 == null) return null;
  return {
    brand_id: hot.brand_id,
    day: String(f.day || hot.day),
    p50: Number(f.p50),
    forecast: Number(f.p50),
    net_sales: Number(f.p50),
    p10: f.p10 ?? null,
    p90: f.p90 ?? null,
    downside: f.p10 ?? null,
    strong: f.p90 ?? null,
    return_rate: f.return_rate ?? null,
    estimated_returns: f.estimated_returns ?? null,
    sales_before_returns: f.sales_before_returns ?? null,
    gross_sales: f.sales_before_returns ?? null,
    margin: f.margin ?? null,
    engine: f.engine ?? null,
    model_id: f.model_id ?? null,
    forecast_source: (f as { source?: string | null }).source ?? f.forecast_source ?? "hot_sqlite",
    forecast_engine: f.engine ?? null,
    computed_at: f.computed_at ?? hot.refreshed_at ?? null,
    age_s: undefined,
    ttl_s: 60,
    fresh: !hot.stale,
  };
}

export const useMeterStore = create<MeterStore>((set) => ({
  forecast: null,
  forecastLoading: false,
  forecastError: null,
  campaign: null,
  ad: null,
  hot: null,
  hotError: null,
  error: null,
  loadForecast: async (force = false) => {
    set({ forecastLoading: true });
    try {
      set({ forecast: await botsApi.forecast("20", force), forecastError: null, forecastLoading: false });
    } catch (e) {
      set({ forecastError: e instanceof Error ? e.message : String(e), forecastLoading: false });
    }
  },
  loadHot: async () => {
    try {
      const hot = await botsApi.hot("20");
      const fromHot = forecastFromHot(hot);
      const camp = peerFromHot(hot);
      set({
        hot,
        hotError: null,
        ...(fromHot ? { forecast: fromHot, forecastError: null, forecastLoading: false } : {}),
        ...(camp ? { campaign: camp, error: null } : {}),
      });
    } catch (e) {
      set({ hotError: e instanceof Error ? e.message : String(e) });
    }
  },
  load: async (level = "campaign") => {
    try { set({ [level]: await botsApi.meter(level, "20"), error: null } as Partial<MeterStore>); }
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
