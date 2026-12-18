import { create } from "zustand";
import { botsApi, type TodaySettings } from "../api/bots";

const FALLBACK: TodaySettings = { daily_goal_net_sales: 300_000, avg_days: 28 };

interface TodaySettingsStore {
  value: TodaySettings;
  version: number;
  loaded: boolean;
  load: () => Promise<void>;
  adopt: (value: TodaySettings, version: number) => void;
}

export const useTodaySettingsStore = create<TodaySettingsStore>((set) => ({
  value: FALLBACK,
  version: 0,
  loaded: false,
  load: async () => {
    try {
      const r = await botsApi.todaySettings();
      set({ value: r.value, version: r.version, loaded: true });
    } catch {
      set({ value: FALLBACK, version: 0, loaded: true });
    }
  },
  adopt: (value, version) => set({ value, version, loaded: true }),
}));
