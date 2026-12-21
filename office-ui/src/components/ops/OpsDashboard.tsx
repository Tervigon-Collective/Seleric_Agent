import { useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "cn";
import { useBotsStore } from "../../stores/bots";
import { useMonitoringStore } from "../../stores/monitoring";
import { useShellStore } from "../../stores/shell";
import { BotsPanel } from "../bots/BotsWorkspace";
import { SchedulesPage } from "../bots/SchedulesPage";
import { CampaignsPage } from "../marketing/Campaigns";
import { MessageIcon } from "../icons";
import { PageHeader } from "../marketing/parts";
import { NotificationsPanel } from "../notifications/NotificationCenter";
import { TodaySettingsDialog } from "./TodaySettings";
import { TodayView } from "./TodayView";

import { ago } from "./format";

function shortDay(iso: string): string {
  const parsed = new Date(`${iso.slice(0, 10)}T00:00:00+05:30`);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "Asia/Kolkata" });
}

const clock = (iso: string) => new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" });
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

/**
 * D-278 Marketing pages, one per sidebar item: Today (numbers, decisions, follow-ups), Campaigns (with the Alert log
 * one button away) and Bots.
 */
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
  const [goalOpen, setGoalOpen] = useState(false);
  const ask = <Button type="button" aria-expanded={askOpen} onClick={() => setAskOpen(!askOpen)} className="bg-foreground text-background hover:bg-foreground/85"><MessageIcon />Ask Seleric</Button>;

  const frame = (body: ReactNode) => (
    <div className="flex min-h-full min-w-0 flex-col overflow-x-hidden bg-background px-5 pt-5 pb-10 text-foreground tabular-nums md:px-10 lg:pt-8">
      <div className="mx-auto flex min-h-0 w-full min-w-0 max-w-[1240px] flex-1 flex-col">{body}</div>
    </div>
  );

  if (opsPage === "campaigns") return frame(<CampaignsPage />);
  if (opsPage === "notifications") return frame(<>
    <PageHeader title="Alert log" crumb={{ label: "Campaigns", onClick: () => openOps("campaigns") }} sub="Every ad alert, open and resolved." />
    <NotificationsPanel />
  </>);
  if (opsPage === "bots") return <BotsPanel />; // three panes, full height: not in the page frame
  if (opsPage === "schedules") return frame(<SchedulesPage />);

  if (!state) {
    if (loading && !error) return frame(<div className="flex flex-col gap-3" role="status" aria-busy="true" aria-label="Loading the latest numbers">
      <Skeleton className="h-28 w-full" />
      <Skeleton className="h-16 w-full" />
      <Skeleton className="h-16 w-full" />
    </div>);
    return frame(<div className="py-8 text-muted-foreground">{error ? <p role="alert">{error}</p> : "No data yet."}</div>);
  }
  const live = state.domains.filter((d) => d.enabled && d.snapshot);
  const days = [...new Set(live.map((d) => d.snapshot!.as_of))].sort();
  const oldest = Math.max(0, ...live.map((d) => d.snapshot!.age_s));
  const refreshing = state.domains.some((d) => busy[d.id] === "refreshing");
  const freshness = live.length === 0 ? "" : freshnessLine(days, oldest);
  const lastBot = useBotsStore.getState().inbox.find((r) => r.outcome && r.outcome !== "skipped")?.created_at;
  const checked = live.map((d) => d.snapshot!.computed_at).sort()[0];
  const dateLine = new Date().toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "Asia/Kolkata" });
  return frame(<>
    <TodaySettingsDialog open={goalOpen} onOpenChange={setGoalOpen} />
    <PageHeader title="Today" sub={<>
      <span>{dateLine}</span>
      {live.length > 0 && <span className="inline-flex items-center gap-1.5 rounded-full border bg-card px-2.5 py-0.5 text-[12.5px]" title={freshness}>
        <span aria-hidden className={cn("size-1.5 rounded-full", days.length === 1 && days[0].slice(0, 10) === todayIst() ? "bg-[var(--success)]" : "bg-[var(--warning)]")} />
        {days.length === 1 && days[0].slice(0, 10) === todayIst() ? `Numbers checked ${clock(checked)}` : freshness}{lastBot ? ` · bots to ${clock(lastBot)}` : ""} IST
      </span>}
    </>} actions={<>
      <Button type="button" variant="ghost" size="sm" className="font-normal text-muted-foreground" disabled={refreshing} onClick={() => state.domains.filter((d) => d.enabled).forEach((d) => void refresh(d.id))}>{refreshing ? "Refreshing…" : "Refresh"}</Button>
      <Button type="button" variant="ghost" size="sm" className="font-normal text-muted-foreground" onClick={() => setGoalOpen(true)}>Daily goal</Button>
      {ask}
    </>} />
    {live.length === 0 && <p role="status" className="m-0 mb-6 text-sm text-muted-foreground">No monitored metrics yet. They appear after the first scheduled run, or press Refresh.</p>}
    <TodayView domains={state.domains} />
  </>);
}
