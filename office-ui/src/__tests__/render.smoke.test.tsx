/**
 * Headless render smoke test — the closest thing to "open it in a browser"
 * without a browser. Stubs a 2D canvas context, mounts the whole <App/> with
 * the live office shell and asserts that rendering and the animation loop do
 * not throw even when no mission is currently available.
 */
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { isWalkable } from "../office/navmesh";
import { blankAgents, blankLegacyAgents } from "../office/agents";
import { useShellStore } from "../stores/shell";
import { useSessionStore } from "../stores/session";

// --- minimal 2D context stub ------------------------------------------------
function stubCtx(): CanvasRenderingContext2D {
  const noop = () => {};
  const handler: ProxyHandler<Record<string, unknown>> = {
    get: (t, prop) => {
      if (prop === "measureText") return () => ({ width: 10 });
      if (prop === "canvas") return { width: 1200, height: 800 };
      if (typeof prop === "string" && prop in t) return t[prop];
      return noop;
    },
    set: (t, prop, val) => {
      if (typeof prop === "string") t[prop] = val;
      return true;
    },
  };
  return new Proxy({}, handler) as unknown as CanvasRenderingContext2D;
}

let root: Root;
let container: HTMLDivElement;
const errors: string[] = [];

beforeEach(() => {
  useShellStore.getState().setWorkspace("office");
  useSessionStore.setState({ status: "ready", user: { full_name: "Test", email: "test@example.com", company_name: "Acme", is_admin: false }, load: async () => {} });
  errors.length = 0;
  vi.spyOn(console, "error").mockImplementation((...a: unknown[]) => {
    errors.push(a.map((x) => String(x)).join(" "));
  });
  (HTMLCanvasElement.prototype as unknown as { getContext: () => unknown }).getContext = () => stubCtx();
  const g = globalThis as unknown as Record<string, unknown>;
  if (!("ResizeObserver" in globalThis)) {
    g.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    };
  }
  g.requestAnimationFrame = (cb: FrameRequestCallback) =>
    setTimeout(() => cb(performance.now()), 16) as unknown as number;
  g.cancelAnimationFrame = (h: number) => clearTimeout(h as unknown as ReturnType<typeof setTimeout>);

  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.restoreAllMocks();
});

describe("render smoke", () => {
  it(
    "mounts the live office and runs its animation loop without throwing",
    { timeout: 30000 },
    async () => {
      act(() => root.render(<App />));
      // The office workspace is a lazy chunk; poll with act() on real timers before faking them.
      await vi.waitFor(async () => {
        await act(async () => {});
        expect(container.querySelector("canvas.office-canvas")).toBeTruthy();
      }, { timeout: 10000 });
      vi.useFakeTimers();

      // let providers connect + the rAF loop spin
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2000);
        await vi.dynamicImportSettled(); // the workspaces are code-split behind lazy()
      });
      vi.useRealTimers();

      // no React render errors
      const reactErrors = errors.filter((e) =>
        /(is not a function|Cannot read|undefined is not|Maximum update depth)/.test(e),
      );
      expect(reactErrors, JSON.stringify(reactErrors)).toHaveLength(0);

      // the office rendered a canvas
      expect(container.querySelector("canvas.office-canvas")).toBeTruthy();
      expect(container.textContent).not.toContain("Demo fixture");
    },
  );

  it("agent roster is the V3 single agent (legacy roster kept for old snapshots)", () => {
    expect(blankAgents().map((a) => a.agentId)).toEqual(["seleric_agent"]);
    const legacy = blankLegacyAgents().map((a) => a.agentId);
    expect(legacy).toHaveLength(14);
    for (const need of ["coordinator", "performance_agent", "skeptic_agent", "technical_agent"]) {
      expect(legacy).toContain(need);
    }
  });
});

// keep isWalkable import meaningful — spot-check the office desks
it("all office desk homes are on walkable floor", async () => {
  const { DESKS } = await import("../office/layout");
  for (const d of DESKS) expect(isWalkable(d.home.x, d.home.y), d.agentId).toBe(true);
});
