// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { monitoringApi, type PlanView } from "../api/monitoring";
import { MeterTable } from "../components/bots/MeterTable";
import { PlanPanel } from "../components/ops/PlanPanel";

const option = (over = {}) => ({ kind: "nothing", changes: [], spend: 0, profit: 0, adverse: 0, replies: [], ...over });
const decision = (over = {}) => ({
  best: option({ changes: [{ owner: "1", name: "HOODIE", step: "lower", spend_per_day: -600, blocked: null }], profit: 900 }),
  wanted: option({ replies: [{ role: "Inventory", reply: "needs_evidence", reason: "stock of A is missing" }] }),
  feasibility: "none_among_compared", search: { compared: 12, left_out: ["SMALL"] },
  goal: { remaining: { sales: 251563, profit: 61356, cash: null } }, next: { owner: "Website", why: "conversion is low" }, ...over,
});
const input = { key: "cash_balance", label: "Expected bank balance on a date", unit: "INR", owner: "Finance", help: null, dated: true, people: ["Asha"], current: false, value: null, as_of: null, valid_until: null, entered_by: null, entries: [] };
const view = {
  inputs: [input],
  plan: { plan_id: "p", created_at: "", body: {
    goal: { label: "G1", net_sales: 300000, certified: false }, no_change: { not_approved: ["start"], sales_per_day: { low: 50000, central: 88189, high: 120000 } },
    any: decision(), eligible: decision({ best: option() }), omitted: [], meta_share: { verdict: "needs_evidence", cpa: 1287, break_even_cpa: 1054 },
    bridge: { company_profit: null }, evidence_quality: { level: "scenario", missing: ["cash_balance"], why: "orders are averages" }, applied_by: "A person in Ads Manager.", assumptions: [], data_until: "2026-12-02", review_on: "2026-12-10" } },
} as unknown as PlanView;

afterEach(() => { vi.restoreAllMocks(); document.body.innerHTML = ""; });

async function show(node: React.ReactNode) {
  const container = document.body.appendChild(document.createElement("div"));
  const root = createRoot(container);
  await act(async () => root.render(node));
  return container;
}

it("keeps feasibility, eligibility and evidence apart, and names the gap and who looks next", async () => {
  vi.spyOn(monitoringApi, "plan").mockResolvedValue(view);
  const text = (await show(<PlanPanel />)).textContent ?? "";
  expect(text).toContain("None of the 12 plans compared reaches the goal.");
  expect(text).toContain("Nothing by Seleric. A person in Ads Manager.");
  expect(text).toContain("An estimate: orders are averages. Missing figures: 1.");
  expect(text).toContain("₹2,51,563 of sales and at least ₹61,356 of profit a day, before overhead");
  expect(text).toContain("Next: Website, because conversion is low.");
  expect(text).toContain("Not compared: SMALL.");
  expect(text).toContain("Inventory needs evidence");
});

it("saves a dated figure with the person and source", async () => {
  vi.spyOn(monitoringApi, "plan").mockResolvedValue(view);
  const add = vi.spyOn(monitoringApi, "addPlanInput").mockResolvedValue(view);
  const el = await show(<PlanPanel />);
  const fill = (id: string, value: string) => act(() => {
    const node = el.querySelector<HTMLInputElement | HTMLSelectElement>(`#${id}`)!;
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(node), "value")!.set!.call(node, value);
    node.dispatchEvent(new Event(node instanceof HTMLSelectElement ? "change" : "input", { bubbles: true }));
  });
  fill("plan-for", "2026-12-10"); fill("plan-value", "900000"); fill("plan-date", "2026-12-03"); fill("plan-person", "Asha"); fill("plan-source", "Bank");
  await act(async () => el.querySelector("form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })));
  expect(add).toHaveBeenCalledWith({ key: "cash_balance", value: 900000, as_of: "2026-12-03", for_date: "2026-12-10", entered_by: "Asha", source: "Bank" });
});

it("shows a metric without a target or data as unknown, not as healthy", async () => {
  const text = (await show(<MeterTable view={{ period: "last_7d", worst_campaigns: [], entities: [{ name: "Meta", meters: [
    { id: "cpa", label: "Cost per order", unit: "INR", value: 1156, normal: 1500, reason: null, vs_goal: "Critical", vs_normal: "Excellent" },
    { id: "age", label: "Creative age", unit: "days", value: null, normal: null, reason: "input_missing", vs_goal: null, vs_normal: null }] }] }} />)).textContent ?? "";
  expect(text).toContain("Cost per order₹1,156₹1,500CriticalExcellent");
  expect(text).toContain("Creative age–––no data source");
});
