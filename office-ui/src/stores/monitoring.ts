import { create } from "zustand";
import { ApiError } from "../api/http";
import {
  monitoringApi,
  type DomainView,
  type MonitoringState,
  type PlanView,
} from "../api/monitoring";

type Busy = "refreshing";

interface MonitoringStore {
  state: MonitoringState | null;
  /** The latest shadow plan and the figures it needs; read with the state so Today and the nav agree. */
  plan: PlanView | null;
  planError: string | null;
  setPlan: (plan: PlanView) => void;
  loading: boolean;
  error: string | null;
  busy: Record<string, Busy | undefined>;
  load: () => Promise<void>;
  refresh: (domain: string) => Promise<void>;
}

const message = (e: unknown) => (e instanceof ApiError ? e.detail : e instanceof Error ? e.message : "Request failed");

function replaceDomain(state: MonitoringState | null, next: DomainView): MonitoringState | null {
  return state && { ...state, domains: state.domains.map((d) => (d.id === next.id ? next : d)) };
}

export const useMonitoringStore = create<MonitoringStore>((set) => ({
  state: null,
  plan: null,
  planError: null,
  setPlan: (plan) => set({ plan, planError: null }),
  loading: false,
  error: null,
  busy: {},

  load: async () => {
    set({ loading: true, error: null });
    // The plan is slower and optional: it never holds up the numbers, and its failure is its own message.
    void monitoringApi.plan().then((plan) => set({ plan, planError: null }), (e) => set({ planError: message(e) }));
    try {
      set({ state: await monitoringApi.state(), loading: false });
    } catch (e) {
      set({ loading: false, error: message(e) });
    }
  },

  refresh: async (domain) => {
    set((s) => ({ busy: { ...s.busy, [domain]: "refreshing" } }));
    try {
      const next = await monitoringApi.refresh(domain);
      set((s) => ({ state: replaceDomain(s.state, next) }));
    } catch (e) {
      set({ error: message(e) });
    } finally {
      set((s) => {
        const busy = { ...s.busy };
        delete busy[domain];
        return { busy };
      });
    }
  },
}));
