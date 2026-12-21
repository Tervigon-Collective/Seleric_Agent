import { api } from "./http";

export type FunnelId = "visits" | "view_rate" | "cart_rate" | "order_rate" | "order_value";
/** One box of today's graph against a usual same weekday by now; ``scope`` says what its range covers (the last
 * same weekdays, or the middle 90% of every earlier day); ``through`` = compared over hours before this one. */
export interface DriverNode {
  today: number | null; usual: number | null; lo: number | null; hi: number | null; effect: number | null;
  scope: "weekday" | "day"; through?: number; imps?: number; clicks?: number;
}

/** GET /v1/causal/today: today only, against today's forecast (see ``causal/today.py``). */
export interface TodayStory {
  scope: string;
  as_of: string;
  day: string;
  hour: number;
  minute: number;
  today: { sales: number; orders: number; visits: number; carts: number; spend: number; meta_spend: number | null; google_spend: number | null };
  /** today hour by hour: [gross sales, orders, visits] */
  hours: number[][];
  /** The day forecast as the model gives it: gross after discounts and before returns, net after expected returns. */
  forecast: { gross: number; net: number | null; low: number | null; high: number | null; return_rate: number | null; margin: number | null; engine: string | null; computed_at: string | null } | null;
  /** by this minute: today's forecast x the share of a usual same weekday's sales in by now; rates from the same days */
  expected: { sales: number; visits: number; carts: number; orders: number; share_sales: number; share_visits: number; days: string[]; hours: number[] } | null;
  /** gross by midnight if the rest of today goes like a usual same weekday; null before a quarter of the day is in */
  day_end: number | null;
  profit: { margin: number | null; return_rate: number | null; est_net: number | null; contribution: number | null; spend: number; profit: number | null };
  sources: Record<"meta" | "google" | "unpaid", { visits: number | null; orders: number | null; sales: number; spend: number | null }>;
  /** Today's causal graph in numbers: every box against a usual same weekday by now, with exact ₹ shares. */
  drivers: {
    note: string | null;
    steps: Array<{ id: FunnelId; effect: number }> | null;
    nodes: Record<string, DriverNode>;
    weekdays: number; days: number; ad_hours: { meta: number; google: number };
  } | null;
  campaigns: Array<{ name: string; platform: "meta" | "other" | null; spend: number | null; orders: number; sales: number }>;
  hot: { refreshed_at: string | null; stale: boolean; provisional: boolean };
}

export const todayApi = { get: () => api.request<TodayStory>("/v1/causal/today") };
