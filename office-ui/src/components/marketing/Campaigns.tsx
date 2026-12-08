import { useEffect, useMemo, useState } from "react";
import { Button, buttonVariants } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { cn } from "cn";
import type { LedgerDecision, LiveCampaign } from "../../api/bots";
import type { NotificationItem } from "../../api/notifications";
import { BotProposalsProvider } from "../../hooks/useBotProposals";
import { useBotsStore } from "../../stores/bots";
import { alertCampaign, changesToDecide } from "../../stores/decisions";
import { squash, splitLead, useLedgerStore } from "../../stores/ledger";
import { useNotificationsStore } from "../../stores/notifications";
import { useShellStore } from "../../stores/shell";
import { inr, stamp } from "../bots/BotsWorkspace";
import { BellIcon, MessageIcon, PlusIcon } from "../icons";
import { FindingCard } from "../notifications/NotificationCenter";
import { askSeleric } from "../ops/investigate";
import { ApprovalMessage, ApproverPicker, card, ChangeRow, changeTitle, followUps, openCampaign, PageHeader, Pill, setParam, useParam } from "./parts";

/**
 * D-278 Campaigns: every live Meta campaign with what is going on with it (open alerts, a change waiting for approval,
 * the last change and its reading). A campaign opens its whole story; the full alert log stays one button away.
 */

interface Row {
  name: string;
  live: LiveCampaign | null;
  alerts: NotificationItem[];
  decisions: LedgerDecision[]; // newest first
  waiting: LedgerDecision | null;
}

const STATE_PILL: Record<LedgerDecision["state"], { label: string; tone: "brand" | "green" | "muted" }> = {
  recommended: { label: "Recommended", tone: "brand" }, taken: { label: "Made", tone: "green" }, dropped: { label: "Dropped", tone: "muted" },
};

function useRows(): Row[] {
  const ledger = useLedgerStore((s) => s.ledger);
  const feed = useNotificationsStore((s) => s.feed);
  return useMemo(() => {
    const rows = new Map<string, Row>();
    const row = (name: string) => {
      const k = squash(name);
      if (!rows.has(k)) rows.set(k, { name, live: null, alerts: [], decisions: [], waiting: null });
      return rows.get(k)!;
    };
    for (const c of ledger?.campaigns ?? []) if (c.name) row(c.name).live = c;
    for (const d of ledger?.decisions ?? []) if (d.campaign_name) row(d.campaign_name).decisions.push(d);
    for (const i of feed?.items ?? []) {
      const name = alertCampaign(i);
      if (name && i.state !== "resolved") row(name).alerts.push(i);
    }
    for (const d of changesToDecide(ledger)) { const r = rows.get(squash(d.campaign_name)); if (r && !r.waiting) r.waiting = d; }
    for (const r of rows.values()) r.decisions.sort((a, b) => b.updated_at.localeCompare(a.updated_at));
    return [...rows.values()];
  }, [ledger, feed]);
}

const critical = (r: Row) => r.alerts.some((a) => a.severity === "critical");
const busy = (r: Row) => r.alerts.length > 0 || r.waiting !== null || r.decisions.some((d) => d.state === "taken");
const rank = (r: Row) => (r.waiting ? 0 : critical(r) ? 1 : r.alerts.length ? 2 : 3);

/** Launch: the bot chats take a creative upload and file the campaign for named approval (D-267). */
function LaunchButton() {
  const bots = useBotsStore((s) => s.bots);
  useEffect(() => { if (!useBotsStore.getState().bots.length) void useBotsStore.getState().loadList(false); }, []);
  const open = (botId: string) => {
    const url = new URL(location.href);
    url.searchParams.set("bot", botId);
    url.searchParams.set("settings", "chat");
    history.replaceState(history.state, "", url);
    void useBotsStore.getState().select(botId);
    useShellStore.getState().openOps("bots");
  };
  if (bots.length <= 1) return <Button disabled={!bots.length} onClick={() => open(bots[0].bot_id)}><PlusIcon />Launch a campaign</Button>;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger className={buttonVariants()}><PlusIcon />Launch a campaign</DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-72">
        <DropdownMenuLabel className="font-normal text-muted-foreground">Upload the creative in a bot's chat. It files the campaign for your approval; nothing goes live before.</DropdownMenuLabel>
        {bots.map((b) => <DropdownMenuItem key={b.bot_id} onSelect={() => open(b.bot_id)}>Chat with {b.name}</DropdownMenuItem>)}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function lastChange(r: Row): string {
  const d = r.decisions.find((x) => x.state === "taken");
  if (!d) return "";
  const read = followUps(d).pop();
  return `${changeTitle(d).replace(` ${d.campaign_name}`, "").replace(` · `, " ")} · ${d.taken_at ? stamp(d.taken_at) : ""}${read ? ` · ${read.lead}` : ""}`;
}

function CampaignList({ rows }: { rows: Row[] }) {
  const [all, setAll] = useState(false);
  const attention = rows.filter(busy);
  const active = rows.filter((r) => r.live?.status === "ACTIVE" || busy(r));
  const shown = (all ? active : attention).sort((a, b) => rank(a) - rank(b) || (b.live?.daily_budget ?? 0) - (a.live?.daily_budget ?? 0));
  const checked = rows.find((r) => r.live?.checked_at)?.live?.checked_at;
  return (
    <>
      <PageHeader title="Campaigns" sub={checked ? <>Meta budgets as of {stamp(checked)}</> : "Meta campaigns"}
        actions={<>
          <Button variant="outline" onClick={() => useShellStore.getState().openOps("notifications")}><BellIcon />Alert log</Button>
          <LaunchButton />
        </>} />
      <div role="group" aria-label="Show campaigns" className="mb-3 flex gap-1">
        {[{ v: false, label: "Needs a look", n: attention.length }, { v: true, label: "All live", n: active.length }].map((o) => (
          <Button key={o.label} size="sm" variant="ghost" aria-pressed={all === o.v} onClick={() => setAll(o.v)}
            className={cn("h-8 rounded-full px-3 font-normal text-muted-foreground", all === o.v && "bg-accent font-medium text-foreground")}>
            {o.label} <span className="tabular-nums">{o.n}</span>
          </Button>
        ))}
      </div>
      {shown.length === 0 ? <p className={cn(card, "m-0 px-[22px] py-5 text-[13.5px] text-muted-foreground")}>No campaign has an open alert or a change in the last week.</p> : (
        <div className={cn(card, "overflow-hidden")}>
          <div className="grid grid-cols-[minmax(0,1fr)_110px] gap-4 border-b bg-muted/40 px-[22px] py-2 text-xs text-muted-foreground md:grid-cols-[minmax(0,1.3fr)_110px_minmax(0,1fr)_minmax(0,1.2fr)] max-md:px-4">
            <span>Campaign</span><span className="text-right">Daily budget</span><span className="max-md:hidden">Now</span><span className="max-md:hidden">Last change</span>
          </div>
          <ul className="m-0 list-none p-0">
            {shown.map((r) => (
              <li key={r.name} className="border-t first:border-t-0">
                <Button variant="ghost" onClick={() => openCampaign(r.name)}
                  className="grid h-auto w-full grid-cols-[minmax(0,1fr)_110px] items-center gap-4 rounded-none px-[22px] py-3 text-left font-normal whitespace-normal md:grid-cols-[minmax(0,1.3fr)_110px_minmax(0,1fr)_minmax(0,1.2fr)] max-md:px-4">
                  <span className="min-w-0 text-[13.5px] font-medium wrap-anywhere">{r.name}
                    {r.live && r.live.status !== "ACTIVE" && <span className="ml-2 text-xs font-normal text-muted-foreground">{r.live.status?.toLowerCase().replaceAll("_", " ")}</span>}
                  </span>
                  <span className="text-right text-[13.5px] tabular-nums">{r.live?.daily_budget != null ? inr(r.live.daily_budget) : "—"}</span>
                  <span className="flex flex-wrap gap-1.5 max-md:col-span-2">
                    {r.waiting && <Pill tone="brand">Change waiting</Pill>}
                    {r.alerts.length > 0 && <Pill tone={critical(r) ? "red" : "amber"}>{r.alerts.length} {r.alerts.length === 1 ? "alert" : "alerts"}</Pill>}
                    {!r.waiting && !r.alerts.length && <span className="text-xs text-muted-foreground">Quiet</span>}
                  </span>
                  <span className="text-xs text-muted-foreground max-md:col-span-2">{lastChange(r)}</span>
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  );
}

function History({ decisions }: { decisions: LedgerDecision[] }) {
  if (!decisions.length) return <p className={cn(card, "m-0 px-[22px] py-5 text-[13.5px] text-muted-foreground")}>No change recommended or made in the last week.</p>;
  return (
    <ol className={cn(card, "m-0 list-none overflow-hidden p-0")}>
      {decisions.map((d) => {
        const pill = STATE_PILL[d.state];
        const said = d.recommended_by[d.recommended_by.length - 1];
        return (
          <li key={d.decision_id} className="border-t px-[22px] py-4 first:border-t-0 max-md:px-4">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[14px] font-semibold">{changeTitle(d).replace(` ${d.campaign_name}`, "")}</span>
              <Pill tone={pill.tone}>{pill.label}</Pill>
              <span className="text-xs text-muted-foreground tabular-nums">{stamp(d.taken_at ?? d.updated_at)}{d.taken_by ? ` · ${d.taken_by}` : ""}</span>
            </div>
            {said?.reason && <p className="m-0 mt-1 text-[13px] text-muted-foreground">{said.bot} bot: {said.reason}</p>}
            {d.events.length > 0 && (
              <ul className="m-0 mt-2.5 list-none border-l-2 pl-4 text-[13px]">
                {d.events.map((e) => { const t = splitLead(e.text); return (
                  <li key={e.at + e.text} className="relative py-1"><span className="text-xs text-muted-foreground tabular-nums">{stamp(e.at)} · </span>{t.lead && <b className="font-medium">{t.lead}: </b>}{t.rest}</li>
                ); })}
              </ul>
            )}
          </li>
        );
      })}
    </ol>
  );
}

function CampaignDetail({ row }: { row: Row }) {
  const feed = useNotificationsStore((s) => s.feed);
  const back = () => setParam("campaign", null);
  const live = row.live;
  return (
    <>
      <PageHeader title={row.name} crumb={{ label: "Campaigns", onClick: back }}
        sub={<>
          {live?.daily_budget != null && <span className="font-medium text-foreground tabular-nums">{inr(live.daily_budget)} a day</span>}
          {live?.status && <Pill tone={live.status === "ACTIVE" ? "green" : "muted"}>{live.status.toLowerCase().replaceAll("_", " ")}</Pill>}
          {live?.checked_at && <span className="tabular-nums">seen on Meta {stamp(live.checked_at)}</span>}
        </>}
        actions={<Button variant="outline" onClick={() => void askSeleric(row.name, `How is the Meta campaign ${row.name} doing today against its usual, and what should I do about it? Show the evidence.`)}><MessageIcon />Ask Seleric</Button>} />
      <div className="flex flex-col gap-8">
        {row.waiting?.source && (
          <section aria-label="Waiting for approval">
            <h2 className="m-0 mb-3 flex flex-wrap items-center gap-3 text-[15px] font-semibold">Waiting for approval<span className="ml-auto flex items-center gap-2 font-normal"><ApproverPicker botId={row.waiting.source.bot_id} /></span></h2>
            <BotProposalsProvider botId={row.waiting.source.bot_id}>
              <div className={cn(card, "overflow-hidden")}><ul className="m-0 list-none p-0"><ChangeRow d={row.waiting} /></ul><ApprovalMessage /></div>
            </BotProposalsProvider>
          </section>
        )}
        <section aria-label="Open alerts">
          <h2 className="m-0 mb-3 text-[15px] font-semibold">Open alerts <span className="font-medium text-muted-foreground tabular-nums">{row.alerts.length}</span></h2>
          {row.alerts.length === 0 || !feed ? <p className={cn(card, "m-0 px-[22px] py-5 text-[13.5px] text-muted-foreground")}>No open alert on this campaign.</p>
            : <div className="flex flex-col gap-2">{row.alerts.map((i) => <FindingCard key={i.finding_id} item={i} now={feed.server_time} actionsEnabled={feed.actions_enabled} />)}</div>}
        </section>
        <section aria-label="History">
          <h2 className="m-0 mb-3 text-[15px] font-semibold">Changes this week</h2>
          <History decisions={row.decisions} />
        </section>
      </div>
    </>
  );
}

export function CampaignsPage() {
  const rows = useRows();
  const open = useParam("campaign");
  const row = open ? rows.find((r) => squash(r.name) === squash(open)) : undefined;
  if (open && row) return <CampaignDetail row={row} />;
  if (open && !useLedgerStore.getState().ledger) return <p role="status" className="text-sm text-muted-foreground">Loading…</p>;
  return <CampaignList rows={rows} />;
}
