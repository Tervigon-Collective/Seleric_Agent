import { afterEach, describe, expect, it } from "vitest";
import { readRoute, shouldOpenToday, writeRoute } from "../routing";

describe("URL routing", () => {
  const original = location.href;
  afterEach(() => history.replaceState({}, "", original));

  it("opens Today for a marketing user with no thread, and keeps a chat, office, or page link", () => {
    expect(shouldOpenToday(true, new URL("http://localhost/ui/"))).toBe(true);
    expect(shouldOpenToday(false, new URL("http://localhost/ui/"))).toBe(false);
    expect(shouldOpenToday(true, new URL("http://localhost/ui/?thread=t1"))).toBe(false);
    expect(shouldOpenToday(true, new URL("http://localhost/ui/?office=1"))).toBe(false);
    expect(shouldOpenToday(true, new URL("http://localhost/ui/?ops=campaigns"))).toBe(false);
  });

  it("round-trips conversation and office deep links through history", () => {
    history.replaceState({}, "", "/app?thread=t%2F1");
    expect(readRoute()).toMatchObject({ workspace: "conversation", threadId: "t/1" });

    writeRoute({ workspace: "office", missionId: "mission-1", threadId: null });
    expect(location.search).toContain("office=1");
    expect(location.search).toContain("mission=mission-1");
    expect(location.search).not.toContain("thread=");

    writeRoute({ workspace: "conversation", threadId: "thread-2", missionId: null });
    expect(readRoute()).toEqual({
      workspace: "conversation", threadId: "thread-2", missionId: null, opsPage: "dashboard",
    });
  });

  it("round-trips the ops dashboard; legacy monitoring opens Today", () => {
    history.replaceState({}, "", "/app?ops=monitoring");
    expect(readRoute()).toMatchObject({ workspace: "ops", opsPage: "dashboard" });

    writeRoute({ workspace: "ops", opsPage: "dashboard" });
    expect(readRoute()).toMatchObject({ workspace: "ops", opsPage: "dashboard" });

    writeRoute({ workspace: "conversation" });
    expect(location.search).not.toContain("ops=");
    expect(readRoute().workspace).toBe("conversation");
  });

  it("maps legacy notifications=1 and ops live/notifications tabs", () => {
    history.replaceState({}, "", "/app?notifications=1");
    expect(readRoute()).toMatchObject({ workspace: "ops", opsPage: "notifications" });

    writeRoute({ workspace: "ops", opsPage: "notifications" });
    expect(location.search).not.toContain("notifications=");
    history.replaceState({}, "", "/app?ops=live");
    expect(readRoute()).toMatchObject({ workspace: "ops", opsPage: "hot-debug" });

    writeRoute({ workspace: "ops", opsPage: "notifications" });
    expect(readRoute().opsPage).toBe("notifications");
  });

  it("opens the Schedules page and drops bot params on it", () => {
    history.replaceState({}, "", "/app?ops=bots&bot=b1&settings=schedules");
    writeRoute({ workspace: "ops", opsPage: "schedules" });
    expect(location.search).toBe("?ops=schedules");
    expect(readRoute()).toMatchObject({ workspace: "ops", opsPage: "schedules" });
  });

  it("drops the ops card anchor when the chat opens a thread", () => {
    history.replaceState({}, "", "/app?ops=dashboard#ops-performance-net_roas");
    writeRoute({ workspace: "conversation", threadId: "thread-3" });
    expect(location.hash).toBe("");
    expect(location.search).toContain("thread=thread-3");
  });

  it("keeps the anchor while still on the ops page", () => {
    history.replaceState({}, "", "/app?ops=dashboard#ops-performance-net_roas");
    writeRoute({ workspace: "ops", opsPage: "dashboard" });
    expect(location.hash).toBe("#ops-performance-net_roas");
  });
});
