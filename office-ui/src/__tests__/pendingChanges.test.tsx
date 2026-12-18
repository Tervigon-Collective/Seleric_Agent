import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { botsApi, type AdChangeRequest } from "../api/bots";
import { PendingChanges } from "../components/bots/PendingChanges";
import { BotProposalsProvider, matchPending, useApproverStore } from "../hooks/useBotProposals";
import { useSessionStore } from "../stores/session";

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
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.restoreAllMocks();
  useSessionStore.setState({ status: "loading", user: null });
  useApproverStore.setState({ approver: "" });
});

const owner = (email: string) => useSessionStore.setState({
  status: "ready",
  user: { full_name: "Ada", email, company_name: "Acme", is_admin: true },
});

const button = (name: string) => [...host.querySelectorAll("button")].find((b) => b.textContent === name)!;
const render = (ui: ReactNode) => act(async () => root.render(
  <BotProposalsProvider botId="bot_1">{ui}</BotProposalsProvider>,
));

it("approves as the signed-in owner, after confirming", async () => {
  owner("parveen@tervigon.com");
  vi.spyOn(botsApi, "proposals").mockResolvedValue({ proposals: [req], approvers: ["parveen@tervigon.com"], enabled: true });
  const decide = vi.spyOn(botsApi, "decideProposal").mockResolvedValue({ status: "executed" });
  vi.spyOn(window, "confirm").mockReturnValue(true);
  await render(<PendingChanges botId="bot_1" />);
  expect(host.textContent).toContain("₹20,000.00 → ₹15,000.00");
  expect(host.textContent).toContain("Approving as");
  expect(button("Approve").disabled).toBe(false);
  await act(async () => button("Approve").click());
  expect(decide).toHaveBeenCalledWith("bot_1", "lar_1", true, "parveen@tervigon.com");
});

it("blocks Approve when ad actions are off on the server", async () => {
  owner("a@x.com");
  vi.spyOn(botsApi, "proposals").mockResolvedValue({ proposals: [req], approvers: ["a@x.com"], enabled: false });
  await render(<PendingChanges botId="bot_1" />);
  expect(button("Approve").disabled).toBe(true);
  expect(button("Reject").disabled).toBe(false);
  expect(host.textContent).toContain("ADS_ACTIONS_ENABLED");
});

it("shows the uploaded creative before anyone approves (D-267)", async () => {
  const launch: AdChangeRequest = {
    ...req, request_id: "lar_2", summary: "Launch SEL-20261204-winter",
    calls: [{ tool: "meta_assets_upload_video", arguments: {} }, { tool: "meta_campaigns_create", arguments: {} }],
    creatives: [{ key: "creative_abc123", filename: "winter.mp4", content_type: "video/mp4", size_bytes: 3 * 1024 * 1024 }],
  };
  vi.spyOn(botsApi, "proposals").mockResolvedValue({ proposals: [launch], approvers: ["a@x.com"], enabled: true });
  const url = vi.spyOn(botsApi, "creativeUrl").mockResolvedValue("blob:winter");
  await render(<PendingChanges botId="bot_1" />);
  expect(url).toHaveBeenCalledWith("bot_1", "creative_abc123");
  const video = host.querySelector("video")!;
  expect(video.getAttribute("src")).toBe("blob:winter");
  expect(host.textContent).toContain("winter.mp4 (3.0 MB)");
});

it("labels small creatives in KB, not 0.0 MB", async () => {
  const launch: AdChangeRequest = {
    ...req, request_id: "lar_3", summary: "Launch SEL-TEST-20261204",
    calls: [{ tool: "meta_assets_upload_image", arguments: {} }],
    creatives: [{ key: "creative_tiny", filename: "sel-test-20261204.png", content_type: "image/png", size_bytes: 7163 }],
  };
  vi.spyOn(botsApi, "proposals").mockResolvedValue({ proposals: [launch], approvers: ["a@x.com"], enabled: true });
  vi.spyOn(botsApi, "creativeUrl").mockResolvedValue("blob:tiny");
  await render(<PendingChanges botId="bot_1" />);
  expect(host.textContent).toContain("sel-test-20261204.png (7.0 KB)");
  expect(host.textContent).not.toContain("0.0 MB");
});

it("matchPending picks the only pending row for a run, else the entity hit", () => {
  const a = { ...req, request_id: "lar_a", summary: "Cut TH-149 daily budget" };
  const b = { ...req, request_id: "lar_b", summary: "Cut DOG TOY daily budget", change: "DOG TOY CS-23NOV-NEW" };
  expect(matchPending([a], "run_a", { entity: "other", field: "daily budget", current: 1, proposed: 2, condition: "", reason: "" })?.request_id).toBe("lar_a");
  expect(matchPending([a, b], "run_a", { entity: "DOG TOY CS-23NOV-NEW", field: "daily budget", current: 1, proposed: 2, condition: "", reason: "" })?.request_id).toBe("lar_b");
  expect(matchPending([a, b], "run_a", { entity: "unknown", field: "daily budget", current: 1, proposed: 2, condition: "", reason: "" })).toBeNull();
});
