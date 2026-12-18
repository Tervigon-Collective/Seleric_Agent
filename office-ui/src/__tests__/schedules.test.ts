import { describe, expect, it } from "vitest";
import type { Bot, BotTrigger } from "../api/bots";
import { scheduleRows } from "../components/bots/SchedulesPage";

const trig = (id: string, next: string | null, enabled = true, kind: BotTrigger["kind"] = "cron"): BotTrigger =>
  ({ trigger_id: id, kind, config: { cron: "0 18 * * *", timezone: "Asia/Kolkata" }, enabled, next_run_at: next, last_fired_at: null });

describe("scheduleRows", () => {
  it("lists only cron triggers across bots, soonest first, paused last", () => {
    const bots = [
      { bot_id: "a", name: "A", enabled: true, triggers: [trig("late", "2026-12-16T12:00:00Z"), trig("sig", null, true, "signal"), trig("off", "2026-12-15T01:00:00Z", false)] },
      { bot_id: "b", name: "B", enabled: true, triggers: [trig("soon", "2026-12-15T13:00:00Z")] },
      { bot_id: "c", name: "C", enabled: false, triggers: [trig("botoff", "2026-12-15T02:00:00Z")] },
    ] as unknown as Bot[];
    const ids = scheduleRows(bots).map((r) => r.t.trigger_id);
    expect(ids.slice(0, 2)).toEqual(["soon", "late"]);
    expect(new Set(ids.slice(2))).toEqual(new Set(["off", "botoff"]));
  });
});
