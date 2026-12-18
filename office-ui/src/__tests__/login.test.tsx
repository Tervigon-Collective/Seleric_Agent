import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { SettingsMenu } from "../components/AppFrame";
import { LoginScreen } from "../components/LoginScreen";
import { useSessionStore, type SessionUser } from "../stores/session";

const user = (is_admin: boolean): SessionUser => ({
  full_name: "Ada Lovelace",
  email: "ada@example.com",
  company_name: "Acme",
  is_admin,
});

describe("dashboard sign-in", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    useSessionStore.setState({ status: "loading", user: null });
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    vi.unstubAllGlobals();
    useSessionStore.setState({ status: "loading", user: null });
  });

  it("focuses the email field", () => {
    act(() => { root.render(<LoginScreen />); });
    expect(document.activeElement?.id).toBe("login-email");
  });

  it("does not load threads while signed out", async () => {
    const urls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      urls.push(url);
      const status = url.includes("/v1/auth/me") || url.includes("/v1/auth/refresh") ? 401 : 200;
      return new Response(JSON.stringify({ detail: "Authentication required" }), {
        status,
        headers: { "Content-Type": "application/json" },
      });
    }));

    await act(async () => {
      root.render(<App />);
    });
    await act(async () => {
      await Promise.resolve();
    });

    expect(container.textContent).toMatch(/Sign in with your Dashboard account/);
    expect(urls.some((url) => url.includes("/v1/threads"))).toBe(false);
  });

  it("hides diagnostics for someone who is not an admin", async () => {
    useSessionStore.setState({ status: "ready", user: user(false) });
    await act(async () => {
      root.render(<SettingsMenu />);
    });
    const trigger = () => container.querySelector('[aria-label="Settings"]');
    expect(trigger()?.getAttribute("data-diagnostics")).toBe("hidden");
    expect(container.textContent).toContain("Ada Lovelace");

    useSessionStore.setState({ status: "ready", user: user(true) });
    await act(async () => {
      root.render(<SettingsMenu />);
    });
    expect(trigger()?.getAttribute("data-diagnostics")).toBe("shown");
  });
});
