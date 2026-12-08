import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useMonitoringStore } from "../../stores/monitoring";
import { unseenCount, useNotificationsStore } from "../../stores/notifications";
import { useShellStore, type OpsPage } from "../../stores/shell";
import { NotificationsPanel } from "../notifications/NotificationCenter";
import { lazy, Suspense } from "react";
import { useDecisions } from "../../stores/decisions";
import { TodayView } from "./TodayView";

const BotsPanel = lazy(() => import("../bots/BotsWorkspace").then((m) => ({ default: m.BotsPanel })));
import { ago } from "./format";

function shortDay(iso: string): string {
  const parsed = new Date(`${iso.slice(0, 10)}T00:00:00+05:30`);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "Asia/Kolkata" });
}

const todayIst = () => new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });

function freshnessLine(days: string[], oldest: number): string {
  const only = days.length === 1 ? days[0].slice(0, 10) : null;
  const when = only === todayIst()
    ? "Today so far"
    : days.length === 1
      ? `Data to ${shortDay(days[0])}`
      : `Data to ${shortDay(days[0])} – ${shortDay(days[days.length - 1])}`;
  return `${when} · checked ${ago(oldest)}`;
}

const NAV = "h-auto flex-none rounded-none bg-transparent px-3 py-2 text-sm font-normal text-muted-foreground shadow-none select-none hover:bg-transparent hover:text-foreground data-active:bg-transparent! data-active:font-medium data-active:text-foreground data-active:shadow-none after:bottom-0! after:h-0.5! after:bg-brand! after:transition-none dark:bg-transparent dark:text-muted-foreground dark:data-active:border-transparent! dark:data-active:bg-transparent! dark:data-active:text-foreground";

/** Tab value = the OpsPage it shows; Choose metrics (monitoring) is a page of its own and keeps Today underneath. */
const tabFromOps = (page: OpsPage) => (page === "notifications" || page === "bots" ? page : "dashboard");

export function OpsDashboard() {
  const state = useMonitoringStore((s) => s.state);
  const loading = useMonitoringStore((s) => s.loading);
  const error = useMonitoringStore((s) => s.error);
  const openOps = useShellStore((s) => s.openOps);
  const opsPage = useShellStore((s) => s.opsPage);
  const askOpen = useShellStore((s) => s.askOpen);
  const setAskOpen = useShellStore((s) => s.setAskOpen);
  const refresh = useMonitoringStore((s) => s.refresh);
  const busy = useMonitoringStore((s) => s.busy);
  const unseen = useNotificationsStore((s) => unseenCount(s.feed, s.seen));
  const decisions = useDecisions().length;
  const [tab, setTab] = useState(() => tabFromOps(opsPage));
  const picked = useRef(tab);

  useEffect(() => {
    if (opsPage === "monitoring") return;
    picked.current = tabFromOps(opsPage);
    setTab(picked.current);
  }, [opsPage]);

  const selectTab = (value: string) => {
    // Tabs change on mouse down, so a double-click arrives before the next render.
    if (!value || value === picked.current) return;
    picked.current = value;
    setTab(value);
    if (opsPage !== value) openOps(value as OpsPage);
  };

  if (!state) {
    if (loading && !error) return <div className="flex flex-col gap-3" role="status" aria-busy="true" aria-label="Loading the latest numbers">
      <Skeleton className="h-28 w-full" />
      <Skeleton className="h-16 w-full" />
      <Skeleton className="h-16 w-full" />
    </div>;
    return <div className="py-8 text-muted-foreground">{error ? <p role="alert">{error}</p> : "No data yet."}</div>;
  }
  const live = state.domains.filter((d) => d.enabled && d.snapshot);
  const days = [...new Set(live.map((d) => d.snapshot!.as_of))].sort();
  const oldest = Math.max(0, ...live.map((d) => d.snapshot!.age_s));
  const refreshing = state.domains.some((d) => busy[d.id] === "refreshing");
  const freshness = live.length === 0 ? "" : freshnessLine(days, oldest);
  return (
    <div className="flex min-h-full min-w-0 flex-col overflow-x-hidden bg-background px-5 pt-3 pb-6 text-foreground tabular-nums md:px-8 lg:pt-4">
      <div className="mx-auto flex min-h-0 w-full min-w-0 max-w-[1600px] flex-1 flex-col">
      <Tabs value={tab} onValueChange={selectTab} className="flex min-h-0 min-w-0 flex-1 flex-col gap-3">
        <header className="flex shrink-0 min-w-0 flex-col gap-2">
          <div className="flex min-w-0 flex-wrap items-center justify-between gap-x-4 gap-y-2">
            <h1 className="m-0 text-[22px] font-semibold tracking-[-0.02em]">Monitoring</h1>
            <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2">
              {freshness && <span className="text-[12px] text-muted-foreground">{freshness}</span>}
              <Button type="button" variant="ghost" size="sm" className="font-normal text-muted-foreground" disabled={refreshing} onClick={() => state.domains.filter((d) => d.enabled).forEach((d) => void refresh(d.id))}>{refreshing ? "Refreshing…" : "Refresh"}</Button>
              <Button type="button" variant="ghost" size="sm" className="font-normal text-muted-foreground" onClick={() => openOps("monitoring")}>Choose metrics</Button>
              <Button type="button" aria-expanded={askOpen} onClick={() => setAskOpen(!askOpen)}>Ask Seleric</Button>
            </div>
          </div>
          <TabsList variant="line" className="h-auto w-full justify-start gap-1 rounded-none border-b bg-transparent p-0" aria-label="Monitoring sections">
            <TabsTrigger value="dashboard" className={NAV}>Today{decisions > 0 ? <span className="tabular-nums text-[var(--danger)]">{decisions}</span> : null}</TabsTrigger>
            <TabsTrigger value="bots" className={NAV}>Bots</TabsTrigger>
            <TabsTrigger value="notifications" className={NAV}>
              Alerts{unseen > 0 ? <span className="tabular-nums text-[var(--warning)]">{unseen}</span> : null}
            </TabsTrigger>
          </TabsList>
        </header>
        <TabsContent value="dashboard" forceMount className="mt-0 data-[state=inactive]:hidden">
          {live.length === 0 && <p role="status" className="m-0 mb-6 text-sm text-muted-foreground">No numbers yet. They appear after the first scheduled run, or press Refresh. Switched-off domains are under Choose metrics.</p>}
          <TodayView domains={state.domains} />
        </TabsContent>
        <TabsContent value="bots" className="mt-0 flex min-h-0 flex-1 flex-col data-[state=inactive]:hidden">
          <Suspense fallback={<p className="text-sm text-muted-foreground">Loading bots…</p>}><BotsPanel /></Suspense>
        </TabsContent>
        <TabsContent value="notifications" forceMount className="mt-0 data-[state=inactive]:hidden">
          <NotificationsPanel />
        </TabsContent>
      </Tabs>
      </div>
    </div>
  );
}
