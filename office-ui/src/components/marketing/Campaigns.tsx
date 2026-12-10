import { useEffect, useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "cn";
import type { LedgerDecision, LiveCampaign } from "../../api/bots";
import type { NotificationItem, Severity } from "../../api/notifications";
import { useBotsStore } from "../../stores/bots";
import { alertCampaign, type DecideGroup, type DecideOption, useDecideGroups } from "../../stores/decisions";
import { squash, splitLead, useLedgerStore, isDelivering } from "../../stores/ledger";
import { useNotificationsStore } from "../../stores/notifications";
import { useShellStore } from "../../stores/shell";
import { inr, stamp } from "../bots/BotsWorkspace";
import { BellIcon, InfoIcon, MessageIcon, PlusIcon, SearchIcon } from "../icons";
import { FindingCard } from "../notifications/NotificationCenter";
import { askSeleric } from "../ops/investigate";
import { ApproverPicker, card, changeValues, GroupView, openCampaign, PageHeader, Pill, setParam, useParam } from "./parts";
import { LaunchPage } from "./Launch";
import { EntityGauge, meterBasis } from "./meter";
import { useMeterStore } from "../../stores/meter";

/**
 * D-278 Campaigns: every live Meta campaign with what is going on with it (open alerts, a change waiting for approval,
 * the latest event). A campaign opens its whole story on one timeline; the full alert log stays one button away.
 */

export interface CampaignRow {
  name: string;
  live: LiveCampaign | null;
  alerts: NotificationItem[];
  decisions: LedgerDecision[]; // newest first
  /** D-280: what is waiting for approval on it, the same entry Decide shows (one or more bots' options). */
  decide: DecideGroup | null;
}

const SEVERITIES: Severity[] = ["critical", "warning", "info"];
const SEV_TONE: Record<Severity, "red" | "amber" | "muted"> = { critical: "red", warning: "amber", info: "muted" };
const SEV_DOT: Record<Severity, string> = { critical: "bg-[var(--signal)]", warning: "bg-[var(--warning)]", info: "bg-muted-foreground/50" };

export function useCampaignRows(): CampaignRow[] {
  const ledger = useLedgerStore((s) => s.ledger);
  const feed = useNotificationsStore((s) => s.feed);
  const groups = useDecideGroups();
  return useMemo(() => {
    const rows = new Map<string, CampaignRow>();
    const row = (name: string) => {
      const k = squash(name);
      if (!rows.has(k)) rows.set(k, { name, live: null, alerts: [], decisions: [], decide: null });
      return rows.get(k)!;
    };
    for (const c of ledger?.campaigns ?? []) if (c.name) row(c.name).live = c;
    for (const d of ledger?.decisions ?? []) if (d.campaign_name) row(d.campaign_name).decisions.push(d);
    for (const i of feed?.items ?? []) {
      const name = alertCampaign(i);
      if (name && i.state !== "resolved") row(name).alerts.push(i);
    }
    const byKey = new Map<string, CampaignRow>();
    for (const r of rows.values()) {
      if (r.live) byKey.set(r.live.key, r);
      for (const d of r.decisions) byKey.set(d.campaign_key, r);
    }
    // Ledger, live campaigns and filed changes are all keyed "id=<Meta campaign id>" (decisions.py, proposals.target).
    for (const g of groups) { const r = byKey.get(g.key) ?? rows.get(squash(g.name)); if (r) r.decide = g; }
    for (const r of rows.values()) r.decisions.sort((a, b) => b.updated_at.localeCompare(a.updated_at));
    return [...rows.values()];
  }, [ledger, feed, groups]);
}

const worst = (r: CampaignRow): Severity | null => SEVERITIES.find((s) => r.alerts.some((a) => a.severity === s)) ?? null;
const waits = (r: CampaignRow) => !!r.decide;
const rank = (r: CampaignRow) => (waits(r) ? 0 : worst(r) === "critical" ? 1 : r.alerts.length ? 2 : 3);

/** The newest thing said about a campaign: an alert opening or a ledger event. */
function latest(r: CampaignRow): { text: string; at: string } | null {
  const said = [
    ...r.alerts.map((a) => ({ text: a.title, at: a.opened_at })),
    ...r.decisions.flatMap((d) => d.events.map((e) => { const t = splitLead(e.text); return { text: t.lead || plain(t.rest), at: e.at }; })),
  ];
  return said.sort((a, b) => b.at.localeCompare(a.at))[0] ?? null;
}

function SeverityPills({ alerts }: { alerts: NotificationItem[] }) {
  return (
    <span className="flex flex-wrap gap-1.5">
      {SEVERITIES.map((s) => {
        const n = alerts.filter((a) => a.severity === s).length;
        return n ? <Pill key={s} tone={SEV_TONE[s]}>{n} {s}</Pill> : null;
      })}
    </span>
  );
}

function WaitingPill({ o }: { o: DecideOption }) {
  if (o.kind === "filed") {
    const t = o.r.target;
    return <Pill tone="brand">{t?.change === "pause" ? "Pause" : t?.change === "resume" ? "Restart" : t?.change === "budget" && t.after != null ? `→ ${inr(t.after)}` : "New"}</Pill>;
  }
  const { from, to } = changeValues(o.d);
  const text = from != null && to != null && o.d.change !== "pause" && o.d.change !== "resume" ? `${inr(from)} → ${inr(to)}`
    : o.d.change === "pause" ? "Pause" : o.d.change === "resume" ? "Restart" : "Launch";
  return <Pill tone="brand">{text}</Pill>;
}

type Filter = "attention" | "alerts" | "all";

function CampaignList({ rows }: { rows: CampaignRow[] }) {
  const [filter, setFilter] = useState<Filter>("attention");
  const [query, setQuery] = useState("");
  const live = rows.filter((r) => isDelivering(r.live) || waits(r) || r.alerts.length);
  const sets: Record<Filter, CampaignRow[]> = {
    attention: live.filter((r) => waits(r) || worst(r) === "critical"),
    alerts: live.filter((r) => r.alerts.length > 0),
    all: live,
  };
  const q = squash(query);
  const shown = sets[filter].filter((r) => !q || squash(r.name).includes(q))
    .sort((a, b) => rank(a) - rank(b) || (b.live?.daily_budget ?? 0) - (a.live?.daily_budget ?? 0) || a.name.localeCompare(b.name));
  const checked = rows.find((r) => r.live?.checked_at)?.live?.checked_at;
  const tabs: { v: Filter; label: string }[] = [{ v: "attention", label: "Needs attention" }, { v: "alerts", label: "Has alerts" }, { v: "all", label: "All" }];
  const cols = "md:grid-cols-[minmax(0,1.25fr)_76px_132px_minmax(0,0.95fr)_minmax(0,0.75fr)_minmax(0,1.1fr)]";
  const meter = useMeterStore((m) => m.campaign);
  const graded = new Map((meter?.entities ?? []).map((e) => [squash(e.name), e]));
  return (
    <>
      <PageHeader title="Campaigns" sub="Meta · alerts, bot notes and changes live on each campaign"
        actions={<>
          <Button variant="outline" onClick={() => useShellStore.getState().openOps("notifications")}><BellIcon />Alert log</Button>
          <Button onClick={() => setParam("launch", "1")}><PlusIcon />Launch campaign</Button>
        </>} />
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div role="group" aria-label="Show campaigns" className="inline-flex rounded-lg bg-muted p-1">
          {tabs.map((t) => (
            <Button key={t.v} size="sm" variant="ghost" aria-pressed={filter === t.v} onClick={() => setFilter(t.v)}
              className={cn("h-8 rounded-md px-3 font-normal text-muted-foreground hover:bg-transparent", filter === t.v && "bg-card font-medium text-foreground shadow-sm hover:bg-card")}>
              {t.label} <span className="tabular-nums text-muted-foreground">{sets[t.v].length}</span>
            </Button>
          ))}
        </div>
        <label className="relative w-full sm:w-[260px]">
          <SearchIcon className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Find a campaign" aria-label="Find a campaign" className="h-10 bg-card pl-9" />
        </label>
      </div>
      {shown.length === 0 ? (
        <p className={cn(card, "m-0 px-[22px] py-5 text-[13.5px] text-muted-foreground")}>
          {q ? "No campaign matches." : filter === "attention" ? "Nothing needs attention: no change is waiting and no campaign has a critical alert." : "No campaign here."}
        </p>
      ) : (
        <div className={cn(card, "overflow-hidden")}>
          <div className={cn("hidden gap-3 border-b px-4 py-2 text-[11.5px] text-muted-foreground md:grid", cols)}>
            <span>Campaign</span><span className="text-right">Daily budget</span>
            <span title={meter?.entities ? meterBasis(meter) : undefined}>Last {meter?.settings.days ?? ""} days</span>
            <span>Waiting for you</span><span>Open alerts</span><span>Latest</span>
          </div>
          <ul className="m-0 list-none p-0">
            {shown.map((r) => {
              const sev = worst(r);
              const last = latest(r);
              return (
                <li key={r.name} className="border-t first:border-t-0">
                  <Button variant="ghost" onClick={() => openCampaign(r.name)}
                    className={cn("grid h-auto w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1.5 rounded-none px-4 py-2 text-left font-normal whitespace-normal", cols)}>
                    <span className="flex min-w-0 items-center gap-2 text-[13px] font-medium">
                      <span aria-hidden className={cn("size-1.5 shrink-0 rounded-full", sev ? SEV_DOT[sev] : "bg-transparent")} />
                      <span className="wrap-anywhere">{r.name}</span>
                      {r.live && !isDelivering(r.live) && (
                        <span className="text-xs font-normal text-muted-foreground">
                          {r.live.delivering === false ? "not delivering" : (r.live.status?.toLowerCase().replaceAll("_", " ") || "off")}
                        </span>
                      )}
                    </span>
                    <span className="text-right text-[13px] tabular-nums">{r.live?.daily_budget != null ? inr(r.live.daily_budget) : "—"}</span>
                    <span className="max-md:col-span-2">{meter?.entities && (graded.get(squash(r.name))
                      ? <EntityGauge e={graded.get(squash(r.name))!} m={meter} size="xs" /> : <span className="text-[11.5px] text-muted-foreground">No spend in the window</span>)}</span>
                    <span className="flex flex-wrap gap-1 max-md:col-span-2">
                      {r.decide && <WaitingPill o={r.decide.options[0]} />}
                      {(r.decide?.options.length ?? 0) > 1 && <Pill tone="amber">Bots disagree</Pill>}
                    </span>
                    <span className="max-md:col-span-2"><SeverityPills alerts={r.alerts} /></span>
                    <span className="flex min-w-0 gap-1.5 text-[12px] max-md:col-span-2">
                      {last && <><span className="truncate">{last.text}</span><span className="shrink-0 text-muted-foreground tabular-nums">{stamp(last.at)}</span></>}
                    </span>
                  </Button>
                </li>
              );
            })}
          </ul>
        </div>
      )}
      <p className="m-0 mt-3 flex gap-2 text-[12.5px] text-muted-foreground">
        <InfoIcon className="mt-0.5 size-4 shrink-0" />
        <span>Budgets are Meta's{checked ? `, read by the campaign watch at ${stamp(checked)}` : ""}. Needs attention means a change is waiting for you or a critical alert is open.</span>
      </p>
    </>
  );
}

/** Ledger lines are written as markdown for chat; the timeline shows them as plain text. */
const plain = (t: string) => t.replaceAll("**", "");

type Moment = { at: string; title: string; detail: string; source: string; dot: string };

const DOT: Record<LedgerDecision["state"], string> = {
  recommended: "bg-[var(--brand)]", taken: "bg-[var(--success)]", dropped: "border-2 border-muted-foreground/40 bg-card",
};

/** One timeline: every ledger event and every open alert of the campaign, newest first. */
function moments(r: CampaignRow): Moment[] {
  const out: Moment[] = [];
  for (const d of r.decisions) {
    const said = d.recommended_by[d.recommended_by.length - 1];
    for (const e of d.events) {
      const t = splitLead(e.text);
      out.push({ at: e.at, title: t.lead || plain(t.rest), detail: t.lead ? plain(t.rest) : "", dot: DOT[d.state],
        source: [said?.bot ? `${said.bot} bot` : d.taken_by ?? "", r.decide?.options.some((o) => o.kind === "change" && o.d === d) ? "waiting for you" : ""].filter(Boolean).join(" · ") });
    }
  }
  for (const a of r.alerts) out.push({ at: a.opened_at, title: a.title, detail: a.summary, dot: SEV_DOT[a.severity], source: `Alert · ${a.state}` });
  return out.sort((a, b) => b.at.localeCompare(a.at));
}

function Timeline({ list }: { list: Moment[] }) {
  const [all, setAll] = useState(false);
  if (!list.length) return <p className={cn(card, "m-0 px-[22px] py-5 text-[13.5px] text-muted-foreground")}>Nothing recorded this week.</p>;
  const shown = all ? list : list.slice(0, 12);
  return (
    <div className={cn(card, "px-[22px] py-5 max-md:px-4")}>
      <ol className="m-0 list-none p-0">
        {shown.map((m, i) => (
          <li key={`${m.at}${m.title}${i}`} className="grid grid-cols-[104px_14px_minmax(0,1fr)] gap-x-3 max-sm:grid-cols-[14px_minmax(0,1fr)]">
            <span className="pt-px text-[12.5px] text-muted-foreground tabular-nums max-sm:hidden">{stamp(m.at)}</span>
            <span className="relative flex justify-center">
              <i aria-hidden className={cn("relative z-[1] mt-1 size-2.5 rounded-full", m.dot)} />
              {i < shown.length - 1 && <span aria-hidden className="absolute top-4 bottom-0 w-px bg-border" />}
            </span>
            <div className="min-w-0 pb-5">
              <p className="m-0 text-[14px] font-semibold wrap-anywhere"><span className="font-normal text-muted-foreground sm:hidden">{stamp(m.at)} · </span>{m.title}</p>
              {m.detail && <p className="m-0 mt-0.5 text-[13px] text-foreground/80">{m.detail}</p>}
              {m.source && <p className="m-0 mt-0.5 text-xs text-muted-foreground">{m.source}</p>}
            </div>
          </li>
        ))}
      </ol>
      {list.length > 12 && <Button variant="ghost" size="sm" className="text-muted-foreground" onClick={() => setAll((v) => !v)}>{all ? "Show fewer" : `Show all ${list.length}`}</Button>}
    </div>
  );
}

function AlertCard({ item }: { item: NotificationItem }) {
  const feed = useNotificationsStore((s) => s.feed);
  const [open, setOpen] = useState(false);
  return (
    <li className={cn(card, "overflow-hidden")}>
      <Button variant="ghost" aria-expanded={open} onClick={() => setOpen((o) => !o)} className="h-auto w-full flex-col items-start gap-1 rounded-none px-4 py-3 text-left font-normal whitespace-normal">
        <span className="flex flex-wrap items-center gap-2"><Pill tone={SEV_TONE[item.severity]}>{item.severity[0].toUpperCase() + item.severity.slice(1)}</Pill><b className="text-[14px] font-semibold">{item.title}</b></span>
        <span className="text-xs text-muted-foreground">{(item.path.length ? item.path : [item.entity_name]).join(" › ")} · since {stamp(item.opened_at)}</span>
      </Button>
      {open && feed && <div className="border-t px-1 pb-1"><FindingCard item={item} now={feed.server_time} actionsEnabled={feed.actions_enabled} /></div>}
    </li>
  );
}

function CampaignDetail({ row }: { row: CampaignRow }) {
  const live = row.live;
  const list = moments(row);
  const bots = useBotsStore((s) => s.bots);
  const botName = (id: string) => bots.find((b) => b.bot_id === id)?.name ?? "Bot";
  return (
    <>
      <PageHeader title={row.name} crumb={{ label: "Campaigns", onClick: () => setParam("campaign", null) }}
        sub={<>
          <span>Meta campaign{live?.daily_budget != null ? ` · daily budget ${inr(live.daily_budget)}` : ""}</span>
          {live && !isDelivering(live) && (
            <Pill tone="muted">{live.delivering === false ? "not delivering" : (live.status?.toLowerCase().replaceAll("_", " ") || "off")}</Pill>
          )}
          {live?.checked_at && <span className="tabular-nums">· read {stamp(live.checked_at)}</span>}
        </>}
        actions={<Button className="bg-foreground text-background hover:bg-foreground/85" onClick={() => void askSeleric(row.name, `How is the Meta campaign ${row.name} doing today against its usual, and what should I do about it? Show the evidence.`)}><MessageIcon />Ask about this campaign</Button>} />
      <div className="grid items-start gap-x-6 gap-y-8 lg:grid-cols-[minmax(0,1fr)_360px]">
        <section aria-label="History">
          <h2 className="m-0 mb-3 text-[15px] font-semibold">History <span className="font-medium text-muted-foreground tabular-nums">{list.length}</span></h2>
          <Timeline list={list} />
        </section>
        <div className="flex flex-col gap-8">
          {waits(row) && (
            <section aria-label="Waiting for approval">
              <h2 className="m-0 mb-3 text-[15px] font-semibold">Waiting for you</h2>
              <div className={cn(card, "mb-2 overflow-hidden")}><GroupView g={row.decide!} name={botName} compact /></div>
              <div className="flex flex-wrap justify-end gap-2"><ApproverPicker botId={row.decide!.options[0].botId} /></div>
            </section>
          )}
          <CampaignAds name={row.name} />
          <section aria-label="Open alerts">
            <h2 className="m-0 mb-3 text-[15px] font-semibold">Open alerts <span className="font-medium text-muted-foreground tabular-nums">{row.alerts.length}</span></h2>
            {row.alerts.length === 0 ? <p className={cn(card, "m-0 px-4 py-3.5 text-[13.5px] text-muted-foreground")}>No open alert on this campaign.</p>
              : <ul className="m-0 flex list-none flex-col gap-2 p-0">{row.alerts.map((i) => <AlertCard key={i.finding_id} item={i} />)}</ul>}
          </section>
        </div>
      </div>
    </>
  );
}

/** D-281: the campaign's ads, each graded against every Meta ad over the same window. */
function CampaignAds({ name }: { name: string }) {
  const m = useMeterStore((s) => s.ad);
  useEffect(() => { void useMeterStore.getState().load("ad"); }, []);
  const ads = (m?.entities ?? []).filter((e) => squash(e.campaign) === squash(name));
  if (!m?.entities) return null;
  return (
    <section aria-label="Ads">
      <h2 className="m-0 mb-1 text-[15px] font-semibold">Ads <span className="font-medium text-muted-foreground tabular-nums">{ads.length}</span></h2>
      <p className="m-0 mb-3 text-[12px] text-muted-foreground">Bad, average and good = {meterBasis(m)}.</p>
      {ads.length === 0 ? <p className={cn(card, "m-0 px-4 py-3.5 text-[13.5px] text-muted-foreground")}>No ad spent in the window.</p> : (
        <ul className={cn(card, "m-0 list-none overflow-hidden p-0")}>
          {ads.map((e) => (
            <li key={e.id} className="grid grid-cols-[minmax(0,1fr)_164px] items-center gap-3 border-t px-4 py-3 first:border-t-0">
              <span className="min-w-0"><span className="block truncate text-[13.5px] font-medium" title={`${e.name} · ad ${e.id}`}>{e.name}</span>
                <span className="block text-[12px] text-muted-foreground tabular-nums">{inr(e.spend)} spent</span>
                {ads.filter((x) => x.name === e.name).length > 1 && <span className="block text-[12px] whitespace-nowrap text-muted-foreground tabular-nums">ad …{e.id.slice(-6)}</span>}</span>
              <EntityGauge e={e} m={m} />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function CampaignsPage() {
  const rows = useCampaignRows();
  const open = useParam("campaign");
  const launch = useParam("launch");
  const ledger = useLedgerStore((s) => s.ledger);
  // Launch needs the bots that can file changes; the list carries their run tools once loaded.
  useEffect(() => { if (!useBotsStore.getState().bots.length) void useBotsStore.getState().loadList(false); }, []);
  useEffect(() => { void useMeterStore.getState().load("campaign"); }, []);
  if (launch) return <LaunchPage />;
  const row = open ? rows.find((r) => squash(r.name) === squash(open)) : undefined;
  if (open && row) return <CampaignDetail row={row} />;
  if (open && !ledger) return <p role="status" className="text-sm text-muted-foreground">Loading…</p>;
  return <CampaignList rows={rows} />;
}
