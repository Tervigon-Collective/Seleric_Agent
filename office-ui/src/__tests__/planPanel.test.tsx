// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { monitoringApi, type PlanView } from "../api/monitoring";
import { PlanPanel } from "../components/ops/PlanPanel";

const option = (over = {}) => ({ changes: [], spend: 0, profit: 0, adverse: 0, replies: [], ...over });
const decision = (over = {}) => ({
  verdict: "act" as const, best: option({ changes: [{ campaign_id: "1", name: "HOODIE", step: "lower", spend_per_day: -600, blocked: null }], profit: 900 }),
  wanted: option({ replies: [{ role: "Inventory", reply: "needs_evidence", reason: "stock of A is missing" }] }), left_out: 0,
  goal: { reached: false, remaining: { sales: 251563, profit: 61356, cash: null } }, next: { owner: "Website", why: "conversion is low" }, ...over,
});
const view = {
  inputs: [{ key: "lowest_bank_balance", label: "Lowest expected bank balance", unit: "INR", owner: "Finance", help: null, value: null, as_of: null, valid_until: null, current: false }],
  plan: { plan_id: "p", created_at: "", body: {
    goal: { id: "G1", deadline: null, net_sales_per_day: 300000 }, position: { net_sales_per_day: 48437, net_sales_per_day_28d: 88189 },
    gap: { sales: 251563, profit: 61356, profit_is_minimum: true }, decision: decision(), within_rules: decision(),
    a06: { meters: [], share: { missing: ["meta_monthly_budget"], meets_share: null } }, assumptions: [], data_until: "2026-12-02", review_on: "2026-12-10" } },
} as PlanView;

afterEach(() => { vi.restoreAllMocks(); document.body.innerHTML = ""; });

it("says no plan reaches the goal, by how much, and who looks next", async () => {
  vi.spyOn(monitoringApi, "plan").mockResolvedValue(view);
  const container = document.body.appendChild(document.createElement("div"));
  const root = createRoot(container);
  await act(async () => root.render(<PlanPanel />));
  const text = container.textContent ?? "";
  expect(text).toContain("No plan compared reaches the goal.");
  expect(text).toContain("₹2,51,563 of sales and at least ₹61,356 of profit a day");
  expect(text).toContain("Next: Website, because conversion is low.");
  expect(text).toContain("Inventory needs evidence for a larger plan");
  expect(text).toContain("Unknown whether Meta does enough");
  expect(text).toContain("not entered");
  act(() => root.unmount());
});
