import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { modelSettingsApi, type ModelSettings as Settings } from "../api/modelSettings";
import { ModelSettings } from "../components/ModelSettings";

const settings: Settings = {
  version: 3,
  can_save_keys: true,
  providers: [{ id: "openai", name: "OpenAI", base_url: "https://api.openai.com/v1" }, { id: "compatible", name: "OpenAI-compatible server", base_url: "" }],
  connections: [{ id: "azure", provider: "azure", label: "Azure (server)", base_url: "", builtin: true, key_hint: "" }],
  main: [],
  helper: [],
  defaults: { main: [{ connection: "azure", model: "gpt-5-mini" }], helper: [] },
  max_fallbacks: 10,
  thinking_levels: ["minimal", "low", "medium", "high"],
};

let container: HTMLDivElement;
let root: Root;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const button = (text: string) => [...document.querySelectorAll("button")].find((b) => (b.textContent || "").includes(text))!;

beforeEach(() => {
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  vi.spyOn(modelSettingsApi, "get").mockResolvedValue(settings);
  vi.spyOn(modelSettingsApi, "models").mockResolvedValue({ models: ["gpt-5-mini", "gpt-4o-code"] });
});
afterEach(() => { act(() => root.unmount()); container.remove(); vi.restoreAllMocks(); });

describe("Settings → Models", () => {
  it("shows the server default, then saves a main model with a fallback and thinking on the first only", async () => {
    const save = vi.spyOn(modelSettingsApi, "saveRoles").mockImplementation(async (b) => ({ ...settings, ...b, version: 4 }));
    await act(async () => root.render(<ModelSettings open onClose={() => {}} />));
    await flush();
    expect(document.body.textContent).toContain("Server default: Azure (server) · gpt-5-mini");
    await act(async () => button("Choose model").click());
    await flush();
    await act(async () => button("Add fallback").click());
    await flush();
    const modelSelects = [...document.querySelectorAll<HTMLSelectElement>('select[aria-label="Model"]')];
    expect(modelSelects).toHaveLength(2);
    expect([...modelSelects[0].options].map((o) => o.value)).toEqual(["gpt-5-mini", "gpt-4o-code"]);
    expect(modelSelects[0].value).toBe("gpt-5-mini");
    expect(document.querySelectorAll('select[aria-label="Thinking"]')).toHaveLength(1);
    await act(async () => button("Save").click());
    await flush();
    expect(save).toHaveBeenCalledWith({
      version: 3,
      main: [{ connection: "azure", model: "gpt-5-mini" }, { connection: "azure", model: "gpt-5-mini" }],
      helper: [],
    });
    expect(document.body.textContent).toContain("Saved");
  });

  it("switches the model dropdown to that provider's list", async () => {
    vi.spyOn(modelSettingsApi, "get").mockResolvedValue({
      ...settings,
      connections: [
        { id: "claude", provider: "claude-code", label: "Claude subscription", base_url: "", builtin: false, key_hint: "pro" },
        { id: "azure", provider: "azure", label: "Azure (server)", base_url: "", builtin: true, key_hint: "" },
      ],
      main: [{ connection: "claude", model: "gpt-6.2-astra", thinking: "medium" }],
    });
    vi.spyOn(modelSettingsApi, "models").mockImplementation(async (id) => (
      id === "claude" ? { models: ["sonnet", "opus", "haiku", "fable"] } : { models: ["gpt-5-mini", "gpt-4o-code"] }
    ));
    await act(async () => root.render(<ModelSettings open onClose={() => {}} />));
    await flush();
    await flush();
    const model = document.querySelector<HTMLSelectElement>('select[aria-label="Model"]')!;
    expect([...model.options].map((o) => o.value)).toEqual(["sonnet", "opus", "haiku", "fable"]);
    expect(model.value).toBe("sonnet");
  });

  it("offers ChatGPT sign-in and Claude Code instead of an API key", async () => {
    vi.spyOn(modelSettingsApi, "get").mockResolvedValue({
      ...settings,
      providers: [
        { id: "chatgpt", name: "ChatGPT subscription", base_url: "https://api.openai.com/v1", auth: "oauth" },
        { id: "claude-code", name: "Claude subscription", base_url: "", auth: "cli" },
        { id: "openai", name: "OpenAI", base_url: "https://api.openai.com/v1", auth: "key" },
      ],
    });
    await act(async () => root.render(<ModelSettings open onClose={() => {}} />));
    await flush();
    await act(async () => button("Add provider").click());
    expect(document.body.textContent).toContain("Sign in with ChatGPT");
    expect(document.querySelector('input[aria-label="API key"]')).toBeNull();
    const select = document.querySelector<HTMLSelectElement>('select[aria-label="Provider"]')!;
    await act(async () => { select.value = "claude-code"; select.dispatchEvent(new Event("change", { bubbles: true })); });
    expect(document.body.textContent).toContain("Use Claude Code");
    await act(async () => { select.value = "openai"; select.dispatchEvent(new Event("change", { bubbles: true })); });
    expect(document.querySelector('input[aria-label="API key"]')).not.toBeNull();
  });

  it("asks for a server URL only for a compatible server and never shows the typed key back", async () => {
    await act(async () => root.render(<ModelSettings open onClose={() => {}} />));
    await flush();
    await act(async () => button("Add provider").click());
    expect(document.querySelector('input[aria-label="Server URL"]')).toBeNull();
    expect(document.querySelector<HTMLInputElement>('input[aria-label="API key"]')!.type).toBe("password");
  });
});
