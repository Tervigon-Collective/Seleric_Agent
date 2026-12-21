import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { todayApi, type DriverNode, type TodayStory } from "../api/causal";
import { botsApi } from "../api/bots";
import { money } from "../components/causal/profitPlan";
import { readRoute } from "../routing";
import { TodayView } from "../components/ops/TodayView";
import { useLedgerStore } from "../stores/ledger";

const node = (today: number, usual: number, lo: number | null, hi: number | null, effect: number | null = null, scope: "weekday" | "day" = "day"): DriverNode => ({ today, usual, lo, hi, effect, scope });
const wk = (today: number, usual: number, lo: number | null, hi: number | null, effect: number | null = null) => node(today, usual, lo, hi, effect, "weekday");

/** 21 Dec 2026, a Monday, at 11:46am: ahead of the forecast's pace on order value, with one Meta campaign idle. */
const TODAY: TodayStory = {
  scope: "Shopify", as_of: "2026-12-21T11:46+05:30", day: "2026-12-21", hour: 11, minute: 46,
  today: { sales: 49000, orders: 16, visits: 740, carts: 32, spend: 13600, meta_spend: 9600, google_spend: 4000 },
  hours: Array.from({ length: 24 }, (_, h) => (h < 12 ? [4000, 1, 60] : [0, 0, 0])),
  forecast: { gross: 90000, net: 81000, low: 44000, high: 143000, return_rate: 0.1, margin: 0.6, engine: "chronos-2", computed_at: "2026-12-21T05:00:00Z" },
  expected: { sales: 20000, visits: 800, carts: 32, orders: 13, share_sales: 0.22, share_visits: 0.31, days: ["2026-12-14", "2026-12-07", "2026-11-30", "2026-11-23"],
    hours: Array.from({ length: 24 }, () => 3750) },
  day_end: null,
  profit: { margin: 0.6, return_rate: 0.1, est_net: 44100, contribution: 26460, spend: 13600, profit: 12860 },
  sources: { meta: { visits: 330, orders: 8, sales: 27000, spend: 9600 }, google: { visits: 230, orders: 6, sales: 17000, spend: 4000 }, unpaid: { visits: 180, orders: 1, sales: 2500, spend: null } },
  drivers: {
    note: null,
    steps: [{ id: "visits", effect: -1000 }, { id: "view_rate", effect: -1500 }, { id: "cart_rate", effect: 6500 }, { id: "order_rate", effect: 4500 }, { id: "order_value", effect: 7500 }],
    nodes: {
      meta_spend: wk(9600, 9000, 0, 14000), google_spend: { ...wk(3600, 3900, 3400, 8400), through: 11 }, spend: wk(13600, 14000, null, null, 400),
      meta_cpm: { ...node(700, 600, 350, 830), imps: 13700, through: 11 }, meta_ctr: { ...node(0.02, 0.017, 0.014, 0.023), clicks: 274, through: 11 },
      google_cpm: { ...node(386, 221, 202, 444), imps: 10400, through: 11 }, google_ctr: { ...node(0.022, 0.018, 0.016, 0.023), clicks: 229, through: 11 },
      meta_visits: wk(330, 320, 240, 480, 1000), google_visits: wk(230, 330, 290, 490, -6000), unpaid_visits: wk(180, 120, 90, 160, 4000),
      visits: wk(740, 770, 760, 1060, -1000), view_rate: node(0.72, 0.75, 0.68, 0.79, -1500), cart_rate: node(0.06, 0.05, 0.037, 0.069, 6500),
      order_rate: node(0.55, 0.48, 0.31, 0.75, 4500), order_value: node(3062, 2300, 1850, 2980, 7500),
      orders: wk(16, 14, 8, 24), sales: wk(49000, 33000, 15000, 70000, 16000),
      new_share: node(0.69, 0.69, 0.46, 0.94), cod_share: node(0.4, 0.03, 0, 0.27), discount_rate: node(0.043, 0.047, 0.005, 0.065),
      contribution: wk(26460, 17800, null, null, 8640), profit: wk(12860, 3800, null, null, 9060),
    },
    weekdays: 8, days: 56, ad_hours: { meta: 11, google: 11 },
  },
  campaigns: [
    { name: "PURRSCRATCHER", platform: "meta", spend: 1600, orders: 1, sales: 3000 },
    { name: "CAT SCRATCHER", platform: "meta", spend: 1250, orders: 0, sales: 0 },
    { name: "(no campaign)", platform: null, spend: null, orders: 6, sales: 13500 },
  ],
  hot: { refreshed_at: "2026-12-21T06:15:00Z", stale: false, provisional: true },
};

describe("the Today tab's live analysis", () => {
  let host: HTMLDivElement;
  let root: Root;
  beforeEach(() => {
    host = document.createElement("div");
    document.body.appendChild(host);
    root = createRoot(host);
    useLedgerStore.setState({ ledger: null });
    vi.spyOn(botsApi, "decisions").mockResolvedValue({ decisions: [], campaigns: [], server_time: "2026-12-21T06:16:00Z" });
    vi.spyOn(botsApi, "list").mockResolvedValue({ bots: [] } as never);
  });
  afterEach(() => { act(() => root.unmount()); host.remove(); vi.restoreAllMocks(); });

  const mount = async () => {
    await act(async () => { root.render(<TodayView domains={[]} />); });
    await vi.waitFor(() => expect(host.querySelector('[data-slot="today-hero"]')).not.toBeNull());
  };
  const text = (slot: string) => host.querySelector(`[data-slot="${slot}"]`)!.textContent!;

  it("has no page of its own: ?ops=causal opens Today", () => {
    expect(readRoute(new URL("http://x/?ops=causal")).opsPage).not.toBe("causal");
  });

  it("shows the forecast as the model gives it, gross and net, beside today's gross and net so far", async () => {
    vi.spyOn(todayApi, "get").mockResolvedValue(TODAY);
    await mount();
    expect(text("today-hero")).toBe("₹49,000");
    expect(text("today-net")).toBe("Net ₹44,100 after expected returns");
    expect(text("today-forecast-figures")).toBe("Forecast gross₹90,000Returns · 10.0%−₹9,000Forecast net₹81,000");
    expect(text("today-pace")).toBe("Expected by now ₹20,000 · +₹29,000");
    expect(text("today-verdict")).toBe("Too early to project the day: a usual Monday has only 22% of its sales in by now.");
    expect([...host.querySelectorAll('[data-slot="today-tile"] dd:first-of-type')].map((x) => x.textContent)).toEqual(["16", "₹13,600", "₹26,460", "₹12,860"]);
    expect(host.textContent).not.toMatch(/× 1\.0|yesterday|last Monday|14 Dec|7 Dec/);
  });

  it("folds the analysis into the tab's own sections, each figure once", async () => {
    vi.spyOn(todayApi, "get").mockResolvedValue(TODAY);
    await mount();
    // On track leads with today's live pace; the forecast meter keeps only the campaign gauge, so one forecast and one ad spend
    const track = host.querySelector('[aria-label="On track"]')!;
    expect(track.querySelector('[data-slot="today-hero"]')).not.toBeNull();
    expect(track.querySelector('[aria-label="Forecast"]')).toBeNull();
    expect(track.textContent).not.toContain("Hot path");
    expect([...host.querySelectorAll(":scope > div > section")].map((x) => x.getAttribute("aria-label"))).toEqual(["On track", "Decide", "Did it work", "Diagnosis"]);
    // Why: one line and the graph, then one list of what to look at
    expect(text("today-why-brief")).toBe("Against a usual Monday by now: +₹16,000Biggest: order value +₹7,500");
    expect(host.querySelector('[data-slot="today-node"][data-main]')!.getAttribute("data-id")).toBe("order_value");
    expect(host.querySelectorAll('[data-slot="today-node"]')).toHaveLength(22);
    expect(host.querySelectorAll('[data-slot="today-list-node"]')).toHaveLength(22); // the phone layout lists the same boxes
    expect([...host.querySelectorAll('[data-slot="today-node"][data-outside]')].map((g) => g.getAttribute("data-id"))).toEqual(["google_visits", "unpaid_visits", "visits", "order_value", "cod_share"]);
    const ctr = host.querySelector('[data-slot="today-node"][data-id="google_ctr"]')!.getAttribute("aria-label")!;
    expect(ctr).toContain("229 clicks · ₹17.5 a click, usual ₹12.3"); // the third line, on hover and tap
    const diagnosis = host.querySelector('[aria-label="Diagnosis"]')!.textContent!;
    // only clear misses become rows: Google's visits (with its dearer impressions), cash on delivery; not order value, 3% over
    expect(diagnosis.split("Google is bringing fewer visits").length).toBe(2);
    expect(diagnosis).toContain("while paying ₹386 per 1,000 impressions against a usual ₹221");
    expect(diagnosis).toContain("More cash-on-delivery orders");
    expect(diagnosis).toContain("CAT SCRATCHER spent ₹1,250 with no order yet");
    expect([...host.querySelectorAll('[aria-label="Diagnosis"] details summary')].map((x) => x.textContent)).toEqual([
      "Where today’s sales came from: by hour, by source, by campaign", "The rest of today, and what today’s data can’t say", "How these are worked out"]);
    expect([...host.querySelectorAll('[data-slot="today-source-row"]')].map((r) => r.textContent)).toEqual([
      "Meta ads₹9,600330₹298₹27,000₹2.81", "Google ads₹4,000230₹176₹17,000₹4.25", "Unpaid: organic, search, direct—180—1₹2,500—"]);
    expect(text("today-rest")).toContain("To reach the forecast (₹90,000) the rest of today needs ₹41,000 more.");
    expect(text("today-whatif")).toContain("Order value as usual₹41,500 (−₹7,500)");
    expect(text("today-basis")).toContain("Sales are the forecast’s own basis: gross after discounts (ex-tax), before returns");
  });

  it("projects the day once a quarter of it is usually in", async () => {
    vi.spyOn(todayApi, "get").mockResolvedValue({ ...TODAY, day_end: 150000 });
    await mount();
    expect(text("today-verdict")).toBe("Heading for about ₹1,50,000, above the forecast’s likely range.");
  });

  it("stands without a forecast, and the graph still stands on today's own numbers", async () => {
    vi.spyOn(todayApi, "get").mockResolvedValue({ ...TODAY, forecast: null, expected: null, day_end: null, profit: { ...TODAY.profit, contribution: null, profit: null } });
    await mount();
    expect(text("today-verdict")).toBe("No forecast for today yet.");
    expect(host.querySelector('[data-slot="today-forecast"]')).toBeNull();
    expect(host.querySelector('[data-slot="today-graph"]')).not.toBeNull();
  });

  it("writes axis money short", () => {
    expect([money(950), money(5600), money(150000), money(-90000)]).toEqual(["+₹950", "+₹5.6k", "+₹1.5L", "−₹90k"]);
  });
});
