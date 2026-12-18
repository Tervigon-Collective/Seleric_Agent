import type { OpsPage, Workspace } from "./stores/shell";

export interface AppRoute {
  workspace: Workspace;
  threadId: string | null;
  missionId: string | null;
  opsPage: OpsPage;
}

const OPS_PAGES = new Set(["dashboard", "campaigns", "notifications", "bots", "schedules", "hot-debug", "live"]);

/** A marketing user who opens the app with no thread, office, or page lands on Today. */
export function shouldOpenToday(marketing: boolean, url = new URL(location.href)): boolean {
  if (!marketing) return false;
  const route = readRoute(url);
  return route.workspace === "conversation" && !route.threadId;
}

export function readRoute(url = new URL(location.href)): AppRoute {
  const ops = url.searchParams.get("ops");
  // Legacy deep link: ?notifications=1 → Monitoring / Notifications tab.
  const legacyNotify = url.searchParams.get("notifications") === "1";
  const legacyBots = url.searchParams.has("bots"); // Bots used to be its own workspace; it is a Monitoring tab now
  return {
    workspace: legacyNotify || legacyBots || url.searchParams.has("ops")
      ? "ops"
      : url.searchParams.get("office") === "1" ? "office" : "conversation",
    threadId: url.searchParams.get("thread"),
    missionId: url.searchParams.get("mission"),
    // ?ops=live is a legacy link to the removed Live ads tab; ?ops=monitoring was Choose metrics.
    opsPage: legacyNotify ? "notifications"
      : ops === "live" || ops === "hot-debug" ? "hot-debug"
      : ops === "monitoring" ? "dashboard"
      : legacyBots && !ops ? "bots"
      : ops && OPS_PAGES.has(ops) && ops !== "live" ? ops as AppRoute["opsPage"] : "dashboard",
  };
}

export function writeRoute(route: Partial<AppRoute>, replace = false): void {
  const url = new URL(location.href);
  if (route.workspace) {
    url.searchParams.delete("notifications"); // legacy only for inbound deep links
    if (route.workspace === "office") url.searchParams.set("office", "1");
    else url.searchParams.delete("office");
    if (route.workspace === "ops") {
      const page = route.opsPage === "hot-debug" ? "live" : (route.opsPage ?? "dashboard");
      url.searchParams.set("ops", page);
    } else url.searchParams.delete("ops");
    url.searchParams.delete("bots"); // legacy only for inbound deep links
    // ?run= and ?settings= belong to the Bots tab
    if (route.workspace !== "ops" || route.opsPage !== "bots") { url.searchParams.delete("bot"); url.searchParams.delete("run"); url.searchParams.delete("settings"); }
    if (route.workspace !== "ops" || route.opsPage !== "campaigns") { url.searchParams.delete("campaign"); url.searchParams.delete("launch"); }
  }
  if ("threadId" in route) {
    if (route.threadId) url.searchParams.set("thread", route.threadId);
    else url.searchParams.delete("thread");
  }
  if ("missionId" in route) {
    if (route.missionId) url.searchParams.set("mission", route.missionId);
    else url.searchParams.delete("mission");
  }
  if (!url.searchParams.has("ops")) url.hash = ""; // #ops-<domain>-<metric> anchors belong to the Ops page; a chat thread carries none
  const next = `${url.pathname}${url.search}${url.hash}`;
  if (next === `${location.pathname}${location.search}${location.hash}`) return;
  history[replace ? "replaceState" : "pushState"]({}, "", next);
}
