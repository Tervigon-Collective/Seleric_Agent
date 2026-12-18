import { act } from "react";
import type { DataMessagePartProps } from "@assistant-ui/react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { SelericFeedback, SelericContext } from "../components/Transcript";
import { splitAnswerAndContext, splitNext } from "../providers/SelericAssistantRuntime";
import { conversationsApi } from "../api/conversations";
import { useConversationStore } from "../stores/conversation";
import { useShellStore } from "../stores/shell";
import { useSessionStore } from "../stores/session";

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  useConversationStore.getState().reset();
  useShellStore.getState().setWorkspace("conversation");
  useShellStore.setState({ sidebarOpen: true, detailsOpen: false, detailTab: "Debug" });
  useConversationStore.setState({ demoMode: true, error: null });
  useSessionStore.setState({ status: "ready", user: { full_name: "Test", email: "test@example.com", company_name: "Acme", is_admin: false }, load: async () => {} });
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.restoreAllMocks();
});

const feedbackProps = (data: { messageId: string; threadId: string; runId: string; final: boolean }) =>
  ({ data, type: "data-seleric-feedback", name: "seleric-feedback" }) as unknown as DataMessagePartProps;

const thread = (id: string, title: string | null) => ({
  id, workspace_id: "w", owner_user_id: "u", project_id: null,
  title, status: "ACTIVE" as const, metadata: {}, created_at: "now", updated_at: "now",
});

describe("answer feedback", () => {
  const data = { messageId: "m1", threadId: "t1", runId: "r1", final: true };

  it("renders nothing for streaming drafts with transient ids", () => {
    act(() => root.render(<SelericFeedback {...feedbackProps({ ...data, final: false })} />));
    expect(container.querySelector('[data-slot="message-feedback"]')).toBeNull();
  });

  it("restores the saved vote and submits a new one", async () => {
    useConversationStore.setState({ demoMode: false });
    vi.spyOn(conversationsApi, "getFeedback").mockResolvedValue({
      id: "f1", workspace_id: "w", owner_user_id: "u", thread_id: "t1",
      message_id: "m1", run_id: "r1", rating: "up", note: "",
      supersedes_id: null, created_at: "now",
    });
    const submit = vi.spyOn(conversationsApi, "submitFeedback").mockResolvedValue({
      id: "f2", workspace_id: "w", owner_user_id: "u", thread_id: "t1",
      message_id: "m1", run_id: "r1", rating: "down", note: "",
      supersedes_id: "f1", created_at: "now",
    });
    act(() => root.render(<SelericFeedback {...feedbackProps(data)} />));
    await act(async () => undefined);
    const up = container.querySelector('[aria-label="Mark answer helpful"]') as HTMLButtonElement;
    expect(up.getAttribute("aria-pressed")).toBe("true");
    const down = container.querySelector(
      '[aria-label="Report a problem with this answer"]',
    ) as HTMLButtonElement;
    act(() => down.click());
    expect(submit).toHaveBeenCalledWith("t1", "m1", { rating: "down", note: "", runId: "r1" });
  });

  it("paints the verdict optimistically before the network settles", async () => {
    useConversationStore.setState({ demoMode: false });
    vi.spyOn(conversationsApi, "getFeedback").mockResolvedValue(null);
    let resolve!: (value: Awaited<ReturnType<typeof conversationsApi.submitFeedback>>) => void;
    vi.spyOn(conversationsApi, "submitFeedback").mockReturnValue(
      new Promise((r) => { resolve = r; }),
    );
    act(() => root.render(<SelericFeedback {...feedbackProps(data)} />));
    await act(async () => undefined);
    act(() => (container.querySelector(
      '[aria-label="Mark answer helpful"]',
    ) as HTMLButtonElement).click());
    // Highlight is applied without waiting for the pending request.
    const up = container.querySelector('[aria-label="Mark answer helpful"]') as HTMLButtonElement;
    expect(up.getAttribute("aria-pressed")).toBe("true");
    expect(container.querySelector('[data-slot="message-feedback"]')).toBeTruthy();
    const input = container.querySelector('[data-slot="message-feedback"] form input') as HTMLInputElement;
    expect(input).toBeTruthy();
    await act(async () => {
      resolve({
        id: "f2", workspace_id: "w", owner_user_id: "u", thread_id: "t1",
        message_id: "m1", run_id: "r1", rating: "up", note: "",
        supersedes_id: null, created_at: "now",
      });
    });
  });

  it("sends an optional note with a verdict", async () => {
    useConversationStore.setState({ demoMode: false });
    vi.spyOn(conversationsApi, "getFeedback").mockResolvedValue(null);
    const submit = vi.spyOn(conversationsApi, "submitFeedback").mockResolvedValue({
      id: "f2", workspace_id: "w", owner_user_id: "u", thread_id: "t1",
      message_id: "m1", run_id: "r1", rating: "down", note: "wrong metric",
      supersedes_id: null, created_at: "now",
    });
    act(() => root.render(<SelericFeedback {...feedbackProps(data)} />));
    await act(async () => undefined);
    // The comment box opens with the verdict so a note can be attached.
    act(() => (container.querySelector(
      '[aria-label="Report a problem with this answer"]',
    ) as HTMLButtonElement).click());
    expect(submit).toHaveBeenLastCalledWith("t1", "m1", { rating: "down", note: "", runId: "r1" });
    const input = container.querySelector('[data-slot="message-feedback"] form input') as HTMLInputElement;
    expect(input).toBeTruthy();
    act(() => {
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value")?.set;
      setter?.call(input, "wrong metric");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    act(() => (container.querySelector('[data-slot="message-feedback"] form') as HTMLFormElement).requestSubmit());
    expect(submit).toHaveBeenLastCalledWith(
      "t1", "m1", { rating: "down", note: "wrong metric", runId: "r1" },
    );
  });

  it("offers the comment box for a helpful vote too", async () => {
    useConversationStore.setState({ demoMode: false });
    vi.spyOn(conversationsApi, "getFeedback").mockResolvedValue(null);
    const submit = vi.spyOn(conversationsApi, "submitFeedback").mockResolvedValue({
      id: "f2", workspace_id: "w", owner_user_id: "u", thread_id: "t1",
      message_id: "m1", run_id: "r1", rating: "up", note: "clear breakdown",
      supersedes_id: null, created_at: "now",
    });
    act(() => root.render(<SelericFeedback {...feedbackProps(data)} />));
    await act(async () => undefined);
    act(() => (container.querySelector(
      '[aria-label="Mark answer helpful"]',
    ) as HTMLButtonElement).click());
    const input = container.querySelector('[data-slot="message-feedback"] form input') as HTMLInputElement;
    expect(input).toBeTruthy();
    act(() => {
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value")?.set;
      setter?.call(input, "clear breakdown");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    act(() => (container.querySelector('[data-slot="message-feedback"] form') as HTMLFormElement).requestSubmit());
    expect(submit).toHaveBeenLastCalledWith(
      "t1", "m1", { rating: "up", note: "clear breakdown", runId: "r1" },
    );
  });

  it("votes locally in demo mode without calling the API", async () => {
    useConversationStore.setState({ demoMode: true });
    const get = vi.spyOn(conversationsApi, "getFeedback");
    const submit = vi.spyOn(conversationsApi, "submitFeedback");
    act(() => root.render(<SelericFeedback {...feedbackProps(data)} />));
    await act(async () => undefined);
    act(() => (container.querySelector(
      '[aria-label="Mark answer helpful"]',
    ) as HTMLButtonElement).click());
    const up = container.querySelector('[aria-label="Mark answer helpful"]') as HTMLButtonElement;
    expect(up.getAttribute("aria-pressed")).toBe("true");
    expect(get).not.toHaveBeenCalled();
    expect(submit).not.toHaveBeenCalled();
    expect(container.querySelector(".feedback-error")).toBeNull();
  });
});

describe("answer context footer", () => {
  it("lifts the Period/Currency/Data-as-of line out of the answer", () => {
    const raw = [
      "Total sales were INR 143,282 on 2026-10-08.",
      "",
      "Period: 2026-10-08..2026-10-08 · Currency: INR · Data as of 2026-10-09",
    ].join("\n");
    const { answer, context } = splitAnswerAndContext(raw);
    expect(answer).toBe("Total sales were INR 143,282 on 2026-10-08.");
    expect(context).toContain("Period:");
    expect(context).toContain("Data as of 2026-10-09");
  });

  it("leaves answers without metadata untouched", () => {
    const raw = "Hello world, no footer here.";
    expect(splitAnswerAndContext(raw)).toEqual({ answer: raw, context: null });
  });

  it("renders context as a muted line and nothing when empty", () => {
    const props = (text: string) =>
      ({ data: { text }, type: "data-seleric-context", name: "seleric-context" }) as unknown as DataMessagePartProps;
    act(() => root.render(<SelericContext {...props("Period: 2026-10-08 · Currency: INR")} />));
    expect(container.querySelector('[data-slot="message-context"]')?.textContent).toContain("Period:");
    act(() => root.render(<SelericContext {...props("  ")} />));
    expect(container.querySelector('[data-slot="message-context"]')).toBeNull();
  });
});

describe("sharing and keyboard polish", () => {
  it("offers copy-link only when a conversation is selected", () => {
    useConversationStore.setState({ selectedThreadId: null, threads: [] });
    act(() => root.render(<App />));
    expect(container.querySelector('[aria-label="Copy link to this conversation"]')).toBeNull();
    expect(container.querySelector('[aria-label="Link copied"]')).toBeNull();

    useConversationStore.setState({
      selectedThreadId: "t1",
      threads: [thread("t1", "Sales")],
      messages: { t1: [] },
    });
    act(() => root.render(<App />));
    expect(container.querySelector('[aria-label="Copy link to this conversation"]')).toBeTruthy();
  });

  it("Escape folds the inspector, then the sidebar", () => {
    useShellStore.setState({ sidebarOpen: true, detailsOpen: true });
    act(() => root.render(<App />));
    expect(container.querySelector('[aria-label="Conversation details"]')).toBeTruthy();
    act(() => window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })));
    expect(container.querySelector('[aria-label="Conversation details"]')).toBeNull();
    expect(container.querySelector('[aria-label="Conversations"]')).toBeTruthy();
    act(() => window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })));
    expect(container.querySelector('[aria-label="Conversations"]')).toBeNull();
  });
});

describe("next-step button", () => {
  it("lifts a trailing Next: question out of the answer", () => {
    expect(splitNext("Sales are up.\n\nNext: Want the split by channel?")).toEqual({
      answer: "Sales are up.", next: "Want the split by channel?",
    });
  });
  it("leaves answers without a Next line alone", () => {
    expect(splitNext("Sales are up.")).toEqual({ answer: "Sales are up.", next: null });
  });
});
