import { useEffect, useRef, useState } from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useMonitoringStore } from "../../stores/monitoring";
import type { DomainView } from "../../api/monitoring";
import { unseenCount, useNotificationsStore } from "../../stores/notifications";
import { useShellStore, type OpsPage } from "../../stores/shell";
import { NotificationsPanel } from "../notifications/NotificationCenter";
import { AnomalyFeed } from "./AnomalyFeed";
import { LiveMonitoringConfig } from "./LiveMonitoringConfig";
import { MetricCard } from "./MetricCard";
import { AutonomyButton, AutonomyProvider, MonitoringOverview } from "./MonitoringOverview";
import { ago } from "./format";

function DomainRefresh({ domain }: { domain: DomainView }) {
  const busy = useMonitoringStore((s) => s.busy[domain.id]);
  const refresh = useMonitoringStore((s) => s.refresh);
  const snap = domain.snapshot;
  return (
    <div className="flex flex-wrap items-center justify-end gap-2">
      {snap && (
        <span className={snap.stale ? "text-xs font-medium text-[var(--warning)]" : "text-xs text-muted-foreground"}>
          {freshnessLine([snap.as_of], snap.age_s)}{snap.stale ? " · out of date" : ""}
        </span>
      )}
      {snap && snap.status !== "OK" && <Badge variant="secondary">Some metrics could not be read</Badge>}
      {domain.pending && <Badge variant="secondary">Selection changed, waiting for numbers</Badge>}
      <Button variant="ghost" size="sm" className="font-normal text-muted-foreground" onClick={() => void refresh(domain.id)} disabled={!!busy || !domain.enabled}>
        {busy === "refreshing" ? "Refreshing…" : "Refresh"}
      </Button>
    </div>
  );
}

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

function tabFromOps(page: OpsPage): string {
  if (page === "notifications" || page === "live") return page;
  return "overview";
}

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
  const notice = useMonitoringStore((s) => s.notice);
  const unseen = useNotificationsStore((s) => unseenCount(s.feed, s.seen));
  const [tab, setTab] = useState(() => tabFromOps(opsPage));
  const picked = useRef(tab);

  useEffect(() => {
    if (opsPage === "notifications" || opsPage === "live") {
      picked.current = opsPage;
      setTab(opsPage);
    } else if (opsPage === "dashboard") {
      const keep = picked.current;
      if (keep === "anomalies" || keep === "domains" || keep === "overview") setTab(keep);
      else { picked.current = "overview"; setTab("overview"); }
    }
  }, [opsPage]);

  const selectTab = (value: string) => {
    // Tabs change on mouse down, so a double-click arrives before the next render.
    if (!value || value === picked.current) return;
    picked.current = value;
    setTab(value);
    if (value === "notifications" || value === "live") {
      if (opsPage !== value) openOps(value);
    } else if (opsPage !== "dashboard") openOps("dashboard");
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
    <AutonomyProvider>
    <div className="min-h-full bg-background px-6 pt-8 pb-20 text-foreground tabular-nums md:px-12">
      <div className="mx-auto flex max-w-[1264px] flex-col">
      <Tabs value={tab} onValueChange={selectTab} className="gap-8">
        <header className="flex flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <h1 className="m-0 text-[22px] font-semibold tracking-[-0.02em]">Monitoring</h1>
            <div className="flex flex-wrap items-center gap-3">
              {freshness && <span className="text-[12px] text-muted-foreground">{freshness}</span>}
              <Button type="button" variant="ghost" size="sm" className="font-normal text-muted-foreground" disabled={refreshing} onClick={() => state.domains.filter((d) => d.enabled).forEach((d) => void refresh(d.id))}>{refreshing ? "Refreshing…" : "Refresh"}</Button>
              <Button type="button" variant="ghost" size="sm" className="font-normal text-muted-foreground" onClick={() => openOps("monitoring")}>Choose metrics</Button>
              <AutonomyButton />
              <Button type="button" aria-expanded={askOpen} onClick={() => setAskOpen(!askOpen)}>Ask Seleric</Button>
            </div>
          </div>
          <TabsList variant="line" className="h-auto w-full justify-start gap-1 rounded-none border-b bg-transparent p-0" aria-label="Monitoring sections">
            <TabsTrigger value="overview" className={NAV}>Overview</TabsTrigger>
            <TabsTrigger value="anomalies" className={NAV}>Anomalies</TabsTrigger>
            <TabsTrigger value="live" className={NAV}>Live ads</TabsTrigger>
            <TabsTrigger value="notifications" className={NAV}>
              Activity{unseen > 0 ? <span className="tabular-nums text-[var(--warning)]">{unseen}</span> : null}
            </TabsTrigger>
            <TabsTrigger value="domains" className={NAV}>Domains</TabsTrigger>
          </TabsList>
        </header>
        <TabsContent value="overview" forceMount className="data-[state=inactive]:hidden">
          <MonitoringOverview domains={state.domains} />
        </TabsContent>
        <TabsContent value="anomalies" forceMount className="data-[state=inactive]:hidden">
          <AnomalyFeed domains={state.domains} />
        </TabsContent>
        <TabsContent value="domains" forceMount className="data-[state=inactive]:hidden">
      <section aria-label="All metrics by domain" className="flex min-w-0 flex-col gap-4">
        {state.domains.map((d) => {
          const needs = d.counts.alert ?? 0;
          const count = d.snapshot ? `${d.snapshot.metrics.length} metrics` : d.enabled ? "No numbers yet" : "Switched off";
          return (
            <section key={d.id} id={`ops-${d.id}`} aria-label={d.title} className="scroll-mt-3 overflow-hidden rounded-lg border bg-card">
              <header className="flex flex-wrap items-start justify-between gap-3 px-5 py-4">
                <div className="min-w-0">
                  <h2 className="m-0 text-base font-medium">{d.title}</h2>
                  <p className="m-0 mt-1 text-sm text-muted-foreground">{count}{needs > 0 ? ` · ${needs} need attention` : ""}</p>
                </div>
                <DomainRefresh domain={d} />
              </header>
              {notice[d.id]?.kind === "error" && <Alert variant="destructive" role="alert" className="mx-5 mb-4 w-auto"><AlertDescription>{notice[d.id]?.text}</AlertDescription></Alert>}
              {!d.enabled ? (
                <p className="m-0 border-t px-5 py-4 text-sm text-muted-foreground">Monitoring for this domain is switched off. <Button variant="link" size="sm" onClick={() => openOps("monitoring")}>Choose metrics</Button></p>
              ) : !d.snapshot ? (
                <p className="m-0 border-t px-5 py-4 text-sm text-muted-foreground">No numbers yet. They appear after the first scheduled run, or press Refresh.</p>
              ) : (
                <>
                  {d.snapshot.signals.length > 0 && (
                    <ul className="m-0 grid list-none gap-1 border-t px-5 py-3 text-sm text-destructive">{d.snapshot.signals.map((x) => <li key={x}>{x}</li>)}</ul>
                  )}
                  <div className="grid grid-cols-[repeat(auto-fill,minmax(220px,1fr))] border-t">
                    {d.snapshot.metrics.map((m) => <MetricCard key={m.metric_id} metric={m} domainId={d.id} />)}
                  </div>
                  {d.snapshot.metrics.length === 0 && <p className="m-0 border-t px-5 py-4 text-sm text-muted-foreground">No metrics selected. Choose some in Choose metrics.</p>}
                </>
              )}
            </section>
          );
        })}
      </section>
        </TabsContent>
        <TabsContent value="notifications" forceMount className="data-[state=inactive]:hidden">
          <NotificationsPanel onConfigure={() => selectTab("live")} />
        </TabsContent>
        <TabsContent value="live" forceMount className="data-[state=inactive]:hidden">
          <LiveMonitoringConfig />
        </TabsContent>
      </Tabs>
      </div>
    </div>
    </AutonomyProvider>
  );
}
