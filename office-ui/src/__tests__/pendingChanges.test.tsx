import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { botsApi, type AdChangeRequest } from "../api/bots";
import { PendingChanges } from "../components/bots/PendingChanges";

const req: AdChangeRequest = {
  request_id: "lar_1", bot_run_id: "run_a", status: "previewed", summary: "Cut Snugsuit daily budget",
  reason: "ROAS 1.1 below its 1.8-2.6 range", change: "daily_budget: ₹20,000.00 → ₹15,000.00 (-25%)",
  calls: [{ tool: "meta_campaigns_update_budget", arguments: {} }], approved_by: null, result: null,
  created_at: new Date().toISOString(), expires_at: new Date(Date.now() + 3600e3).toISOString(),
};
let root: Root;
let host: HTMLDivElement;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.restoreAllMocks(); });

const button = (name: string) => [...host.querySelectorAll("button")].find((b) => b.textContent === name)!;

it("approves only with a chosen approver, after confirming", async () => {
  vi.spyOn(botsApi, "proposals").mockResolvedValue({ proposals: [req], approvers: ["parveen@tervigon.com"], enabled: true });
  const decide = vi.spyOn(botsApi, "decideProposal").mockResolvedValue({ status: "executed" });
  vi.spyOn(window, "confirm").mockReturnValue(true);
  await act(async () => root.render(<PendingChanges botId="bot_1" />));
  expect(host.textContent).toContain("₹20,000.00 → ₹15,000.00");
  expect(button("Approve").disabled).toBe(true);
  const select = host.querySelector("select")!;
  await act(async () => { select.value = "parveen@tervigon.com"; select.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(button("Approve").disabled).toBe(false);
  await act(async () => button("Approve").click());
  expect(decide).toHaveBeenCalledWith("bot_1", "lar_1", true, "parveen@tervigon.com");
});

it("blocks Approve when ad actions are off on the server", async () => {
  vi.spyOn(botsApi, "proposals").mockResolvedValue({ proposals: [req], approvers: ["a@x.com"], enabled: false });
  await act(async () => root.render(<PendingChanges botId="bot_1" />));
  const select = host.querySelector("select")!;
  await act(async () => { select.value = "a@x.com"; select.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(button("Approve").disabled).toBe(true);
  expect(button("Reject").disabled).toBe(false);
  expect(host.textContent).toContain("ADS_ACTIONS_ENABLED");
});
