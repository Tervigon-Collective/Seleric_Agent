import { useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "cn";
import type { DomainView, MetricStatus, PlanBody, PlanView } from "../../api/monitoring";
import { BotProposalsProvider } from "../../hooks/useBotProposals";
import { type Advice, alertCampaign, useAdvice, useChanges, useOpenCritical, withdrawnToday } from "../../stores/decisions";
import { takenChanges, useLedgerStore } from "../../stores/ledger";
import { useMonitoringStore } from "../../stores/monitoring";
import { useShellStore } from "../../stores/shell";
import { KIND_LABEL, runLine, stamp } from "../bots/BotsWorkspace";
import { AlertIcon, MessageIcon } from "../icons";
import { ApprovalMessage, ApproverPicker, card, ChangeRow, FollowUpRow, openInBots, SectionHead } from "../marketing/parts";
import { collectAnomalies, headlineMetrics, type Anomaly } from "./anomalies";
import { formatValue } from "./format";
import { askSeleric, investigate } from "./investigate";
import { Answers, PlanInputs } from "./PlanPanel";

/**
 * D-278 Today, read top to bottom: ① On track (where the business stands, critical ad alerts counted by campaign,
 * and what the bots and the plan advise), ② Decide (only changes a named person can run on Meta from here), and
 * ③ Did it work (each change taken, read at 3, 24 and 72 hours). Why it is happening stays below.
 */

const ADS_MANAGER = "https://adsmanager.facebook.com/adsmanager/manage/campaigns";

const inr = (v: number | null | undefined) => formatValue(v, "INR");
const ended = (s: string) => (s.endsWith(".") ? s : `${s}.`);
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

function shortDay(iso: string | null | undefined): string {
  if (!iso) return "";
  const day = iso.slice(0, 10);
  const parsed = new Date(`${day}T00:00:00+05:30`);
  if (Number.isNaN(parsed.getTime())) return day;
  return parsed.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "Asia/Kolkata" });
}

function listed(domains: DomainView[]): { domain: DomainView; metric: NonNullable<DomainView["snapshot"]>["metrics"][number] }[] {
  const rows: { domain: DomainView; metric: NonNullable<DomainView["snapshot"]>["metrics"][number] }[] = [];
  for (const domain of domains) for (const metric of domain.snapshot?.metrics ?? []) rows.push({ domain, metric });
  return rows;
}

function named(row: { metric: { label: string | null; name: string | null; metric_id: string } }): string {
  return `${row.metric.label ?? ""} ${row.metric.name ?? ""} ${row.metric.metric_id}`.toLowerCase();
}

function findOne(domains: DomainView[], pred: (text: string) => boolean) {
  return listed(domains).find((row) => pred(named(row)));
}

function countOf(domains: DomainView[], status: MetricStatus): number {
  return listed(domains).filter((row) => row.domain.enabled && row.domain.snapshot && row.metric.status === status).length;
}

const TILES: ((text: string) => boolean)[] = [
  (text) => text.includes("net sales") && !text.includes("profit"),
  (text) => text.includes("net profit") && !text.includes("margin"),
  (text) => text.includes("ad spend"),
  (text) => /\broas\b/.test(text),
  (text) => text.includes("conversion"),
];

/** The sentence under "Where you stand". Only claims a figure the monitor actually returned. */
export function standLine(domains: DomainView[]): string {
  const profit = findOne(domains, (text) => text.includes("net profit") && !text.includes("margin"));
  const sales = findOne(domains, (text) => text.includes("net sales") && !text.includes("profit"));
  const spend = findOne(domains, (text) => text.includes("ad spend"));
  const alerts = countOf(domains, "alert");
  const bits: string[] = [];
  if (profit && profit.metric.value != null) {
    const iso = (profit.metric.observed_on ?? profit.domain.snapshot?.as_of ?? "").slice(0, 10);
    const today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
    const on = !iso ? "" : iso === today ? " so far today" : ` on ${shortDay(iso)}`;
    const amount = formatValue(Math.abs(profit.metric.value), profit.metric.unit, profit.metric.display);
    bits.push(profit.metric.value < 0 ? `You lost ${amount}${on}.` : `Net profit is ${formatValue(profit.metric.value, profit.metric.unit, profit.metric.display)}${on}.`);
  }
  if (sales?.metric.value && spend?.metric.value != null && sales.metric.value !== 0) {
    bits.push(`Ads took ${Math.round(Math.abs(spend.metric.value / sales.metric.value) * 100)}% of sales.`);
  }
  if (alerts > 0) bits.push(`${alerts} ${alerts === 1 ? "metric needs" : "metrics need"} attention.`);
  else if (bits.length === 0) bits.push("No metric needs attention.");
  if (bits.length >= 2 && alerts > 0) {
    const last = bits.pop()!.replace(/\.$/, "");
    const prev = bits.pop()!.replace(/\.$/, "");
    bits.push(`${prev}, and ${last.charAt(0).toLowerCase()}${last.slice(1)}.`);
  }
  return bits.join(" ");
}

function tilesFor(domains: DomainView[]) {
  const preferred = TILES.map((pred) => findOne(domains, pred)).filter((row): row is NonNullable<typeof row> => !!row);
  if (preferred.length > 0) return preferred.map((row) => ({ id: `${row.domain.id}-${row.metric.metric_id}`, ...row }));
  return headlineMetrics(domains).map((row) => ({ id: row.id, domain: row.domain, metric: row.metric }));
}

function goalCopy(body: PlanBody): { title: string; text: string } {
  const left = body.any.goal.remaining;
  if (body.any.goal.reached === true) return { title: "The best plan reaches the goal", text: `Net sales average ${inr(body.no_change.sales_per_day.central)} a day before it.${body.goal.certified === false ? " Not certified: the goal's dates are not approved yet." : ""}` };
  if (body.any.goal.reached === null) return { title: "The goal is not known yet", text: "Whether the best plan reaches the goal is not known yet." };
  const least = body.bridge.company_profit === null ? "at least " : "";
  const cash = left.cash ? `, and ${inr(left.cash)} of cash` : "";
  return {
    title: "No plan reaches the goal",
    text: `Still ${inr(left.sales)} of sales and ${least}${inr(left.profit)} of profit a day short after the best plan${cash}.`,
  };
}

function Kicker({ children }: { children: ReactNode }) {
  return <h2 className="m-0 text-[12px] font-normal tracking-[0.06em] text-muted-foreground uppercase">{children}</h2>;
}

function Dot({ tone }: { tone: "alert" | "watch" | "good" | "muted" }) {
  const color = tone === "alert" ? "bg-destructive" : tone === "watch" ? "bg-[var(--warning)]" : tone === "good" ? "bg-[var(--success)]" : "bg-muted-foreground/50";
  return <span aria-hidden="true" className={cn("mt-[7px] size-2 shrink-0 rounded-full", color)} />;
}

/* ------------------------------------------------------------------ 1 · where you stand */

function Stand({ domains, body }: { domains: DomainView[]; body: PlanBody | null }) {
  const live = domains.filter((d) => d.enabled && d.snapshot);
  const metrics = live.flatMap((d) => d.snapshot?.metrics ?? []);
  const counts = {
    alert: countOf(domains, "alert"), watch: countOf(domains, "watch"), good: countOf(domains, "good"),
    ok: countOf(domains, "ok"), no_data: countOf(domains, "no_data"),
  };
  const tiles = tilesFor(domains);
  const goalPct = body && body.goal.net_sales > 0 ? Math.round((body.no_change.sales_per_day.central / body.goal.net_sales) * 100) : null;
  return (
    <section data-slot="ops-state" aria-label="Where you stand">
      <Kicker>Where you stand</Kicker>
      <p className="m-0 mt-1.5 text-[24px] leading-[1.25] font-medium tracking-[-0.02em] md:text-[26px]">{standLine(domains)}</p>
      {tiles.length > 0 && (
        <div data-slot="ops-headline" aria-label="Headline metrics" className="mt-4 flex flex-wrap">
          {tiles.map(({ id, metric }) => {
            const negative = metric.display === "currency" && metric.value != null && metric.value < 0;
            return (
              <div key={id} className="min-w-[88px] flex-1 border-t border-border py-2.5">
                <div className="text-[12px] text-muted-foreground">{metric.label || metric.name || metric.metric_id}</div>
                <div className={cn("text-[20px] font-medium tabular-nums md:text-[22px]", (metric.status === "alert" || negative) && "text-destructive")}>
                  {formatValue(metric.value, metric.unit, metric.display)}
                </div>
              </div>
            );
          })}
        </div>
      )}
      {body && goalPct != null && (
        <div className="mt-2">
          <div className="flex justify-between gap-4 text-[13px]">
            <span className="text-foreground">Goal {inr(body.goal.net_sales)} a day</span>
            <span className="text-muted-foreground">28-day average {inr(body.no_change.sales_per_day.central)} · {goalPct}%</span>
          </div>
          <div className="mt-1.5 h-1.5 rounded-sm bg-muted">
            <div className="h-1.5 rounded-sm bg-foreground" style={{ width: `${Math.min(100, Math.max(0, goalPct))}%` }} />
          </div>
        </div>
      )}
      <ul className="m-0 mt-3 flex list-none flex-wrap gap-x-5 gap-y-1.5 p-0 text-[13px] text-muted-foreground">
        {counts.alert > 0 && <li className="flex items-center gap-1.5"><span aria-hidden className="size-2 rounded-full bg-destructive" />{counts.alert} {counts.alert === 1 ? "needs" : "need"} attention</li>}
        {counts.watch > 0 && <li className="flex items-center gap-1.5"><span aria-hidden className="size-2 rounded-full bg-[var(--warning)]" />{counts.watch} watching</li>}
        {counts.good > 0 && <li className="flex items-center gap-1.5"><span aria-hidden className="size-2 rounded-full bg-[var(--success)]" />{counts.good} better</li>}
        {metrics.length > 0 && <li>{counts.ok} of {metrics.length} normal</li>}
        {counts.no_data > 0 && <li>{counts.no_data} without a verdict</li>}
      </ul>
    </section>
  );
}

/* ------------------------------------------------------------------ 1 · on track: advice and alerts, not decisions */

/** What an advice row says: the brief's headline or the plan's ask, where it came from and when. */
export function describeAdvice(a: Advice): { title: string; source: string; meta: string[] } {
  if (a.kind === "brief") {
    return { title: runLine(a.run), source: `${a.run.bot_name ?? "Bot"} bot`, meta: [stamp(a.run.created_at), KIND_LABEL[a.run.trigger_kind] ?? a.run.trigger_kind] };
  }
  const body = a.plan.plan?.body;
  if (a.key === "plan:cuts" && body) {
    const changes = body.any.best.changes;
    return {
      title: `${changes.every((c) => c.step === "lower") ? "Cut" : "Change"} ${plural(changes.length, "campaign")}`, source: "Plan",
      meta: [`till ${shortDay(body.review_on)}`, `${body.any.best.profit >= 0 ? "+" : ""}${inr(body.any.best.profit)} expected`],
    };
  }
  const missing = a.plan.inputs.filter((i) => !i.current).length;
  return { title: `Add ${plural(missing, "missing figure")}`, source: "Plan", meta: [evidenceWord(body ?? null) ? "unlocks a larger plan" : "not entered"] };
}

function PlanCuts({ view, body }: { view: PlanView; body: PlanBody }) {
  const rules = body.any.best;
  const saved = rules.changes.filter((c) => c.spend_per_day < 0).reduce((sum, c) => sum + Math.abs(c.spend_per_day), 0);
  const stop = body.any.wanted.replies.find((r) => r.reply !== "approve");
  // A reason every change shares (usually "Seleric may only change campaigns it created") is said once, below the list.
  const common = rules.changes.every((c) => c.blocked && c.blocked === rules.changes[0].blocked) ? rules.changes[0].blocked : null;
  const title = describeAdvice({ kind: "plan", key: "plan:cuts", plan: view, at: "" }).title;
  const ask = () => void askSeleric(`Plan · ${title}`, `The plan proposes: ${rules.changes.map((c) => `${c.step === "raise" ? "raise" : "cut"} ${c.name} by ${inr(Math.abs(c.spend_per_day))} a day`).join("; ")}. Check each against live data and tell me which to make.`);
  return (
    <div className="px-[22px] pb-5 max-md:px-4">
      <p className="m-0 rounded-lg border border-[var(--brand-soft-line)] bg-[var(--brand-soft)] px-4 py-2.5 text-[14px]">
        <span className="font-semibold">Expected: </span>{`${rules.profit >= 0 ? "+" : ""}${inr(rules.profit)}`} profit over the test (bad case {inr(rules.adverse)}).{saved > 0 ? ` Saves ${inr(saved)} a day.` : ""}
      </p>
      {stop && <p className="m-0 mt-3 text-[13px] text-muted-foreground">{stop.role} {stop.reply === "needs_evidence" ? "needs evidence" : "refuses"} for a larger plan: {ended(stop.reason)}</p>}
      <ol className="m-0 mt-3 list-none divide-y rounded-lg border p-0 text-[13.5px]">
        {rules.changes.map((c) => (
          <li key={c.owner} className="flex gap-3 px-4 py-2.5">
            <span className="min-w-0 flex-1 wrap-anywhere"><b className="font-semibold">{c.step === "raise" ? "Raise" : "Cut"}</b> {c.name}{c.blocked && c.blocked !== common ? <span className="block text-xs text-[var(--warning)]">{c.blocked}</span> : null}</span>
            <span className="shrink-0 tabular-nums">{inr(c.spend_per_day)} a day</span>
          </li>
        ))}
      </ol>
      <p className="m-0 mt-3 text-xs text-muted-foreground">{common ? `${ended(common)} ` : ""}The plan is advice made {stamp(view.plan!.created_at)}: make the changes in Ads Manager. It clears when the next hourly plan sees them.</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button size="sm" variant="outline" onClick={() => window.open(ADS_MANAGER, "_blank", "noopener")}>Open in Ads Manager</Button>
        <Button size="sm" variant="ghost" onClick={ask}><MessageIcon />Ask Seleric</Button>
      </div>
    </div>
  );
}

function AdviceRow({ a }: { a: Advice }) {
  const [open, setOpen] = useState(false);
  const setPlan = useMonitoringStore((s) => s.setPlan);
  const t = describeAdvice(a);
  const body = a.kind === "plan" ? a.plan.plan?.body : null;
  const onClick = a.kind === "brief" ? () => openInBots(a.run.run_id, a.run.bot_id) : () => setOpen((o) => !o);
  return (
    <li className="border-t first:border-t-0">
      <Button variant="ghost" onClick={onClick} aria-expanded={a.kind === "plan" ? open : undefined}
        className="flex h-auto w-full items-start justify-between gap-4 rounded-none px-[22px] py-3.5 text-left font-normal whitespace-normal max-md:px-4">
        <span className="min-w-0">
          <span className="block text-[13.5px] font-medium">{t.title}</span>
          <span className="block text-xs text-muted-foreground tabular-nums">{[t.source, ...t.meta].filter(Boolean).join(" · ")}</span>
        </span>
        <span className="shrink-0 text-xs text-muted-foreground">{a.kind === "brief" ? "Open the brief" : open ? "Hide" : "Show"}</span>
      </Button>
      {open && a.kind === "plan" && (a.key === "plan:cuts" && body ? <PlanCuts view={a.plan} body={body} /> : (
        <div className="px-[22px] pb-5 max-md:px-4">
          <p className="m-0 mb-3 text-[13px] text-muted-foreground">The plan cannot weigh every option without them: {a.plan.inputs.filter((i) => !i.current).map((i) => i.label).join(", ")}.</p>
          <PlanInputs bare inputs={a.plan.inputs} onSaved={setPlan} />
        </div>
      ))}
    </li>
  );
}

/** Critical ad alerts, said once and counted by campaign; each opens on its campaign. */
function AlertLine() {
  const critical = useOpenCritical();
  const campaigns = [...new Set(critical.map(alertCampaign).filter((c): c is string => !!c))];
  if (critical.length === 0) return null;
  return (
    <p role="status" className="m-0 mt-4 flex flex-wrap items-center gap-x-2 gap-y-1 rounded-lg bg-[var(--signal-soft)] px-3.5 py-2.5 text-[13px] text-[var(--danger)]">
      <AlertIcon className="size-4 shrink-0" />
      <b className="font-semibold">{plural(critical.length, "critical ad alert")}</b>
      {campaigns.length > 0 && <span>on {campaigns.slice(0, 3).join(", ")}{campaigns.length > 3 ? ` and ${campaigns.length - 3} more` : ""}.</span>}
      <Button variant="link" className="h-auto p-0 text-[13px] text-[var(--danger)] underline" onClick={() => useShellStore.getState().openOps("campaigns")}>See them on Campaigns</Button>
    </p>
  );
}

function AdviceList() {
  const advice = useAdvice();
  if (advice.length === 0) return null;
  return (
    <div className="mt-5">
      <h3 className="m-0 mb-2 text-[13px] font-medium text-muted-foreground">What the bots and the plan advise</h3>
      <ul className={cn(card, "m-0 list-none overflow-hidden p-0")}>{advice.map((a) => <AdviceRow key={a.key} a={a} />)}</ul>
    </div>
  );
}

/* ------------------------------------------------------------------ 2 · decide: changes a named person can run */

function Decide() {
  const changes = useChanges();
  const withdrawn = withdrawnToday(useLedgerStore((s) => s.ledger));
  const error = useLedgerStore((s) => s.error);
  const bots = [...new Set(changes.map((d) => d.source!.bot_id))];
  return (
    <section aria-label="Decide">
      <SectionHead step={2} title="Decide" count={changes.length} right={changes.length > 0 && <ApproverPicker botId={bots[0] ?? null} />} />
      {error && <p role="alert" className="m-0 mb-3 text-[13px] text-destructive">{error}</p>}
      {changes.length === 0 ? (
        <p className={cn(card, "m-0 px-[22px] py-5 text-[13.5px] text-muted-foreground")}>Nothing to approve. Bots put a change here when it can be run on Meta from Seleric; their other advice is under On track.</p>
      ) : bots.map((botId) => (
        <BotProposalsProvider key={botId} botId={botId}>
          <div className={cn(card, "mb-3 overflow-hidden")}>
            <ul className="m-0 list-none p-0">{changes.filter((d) => d.source!.bot_id === botId).map((d) => <ChangeRow key={d.decision_id} d={d} />)}</ul>
            <ApprovalMessage />
          </div>
        </BotProposalsProvider>
      ))}
      {withdrawn.length > 0 && (
        <p className="m-0 mt-2 text-xs text-muted-foreground">
          {plural(withdrawn.length, "earlier proposal")} dropped today because the account moved on or no brief repeated {withdrawn.length === 1 ? "it" : "them"}: {withdrawn.slice(0, 3).map((d) => d.campaign_name).join(", ")}{withdrawn.length > 3 ? "…" : ""}.
        </p>
      )}
    </section>
  );
}

/* ------------------------------------------------------------------ 3 · did it work: taken changes and their readings */

const SHOWN = 6;

function DidItWork() {
  const ledger = useLedgerStore((s) => s.ledger);
  const taken = takenChanges(ledger);
  const [all, setAll] = useState(false);
  return (
    <section aria-label="Did it work">
      <SectionHead step={3} title="Did it work" count={taken.length}
        right={<span className="text-xs text-muted-foreground">Changes being read at 3, 24 and 72 hours. Finished ones stay on their campaign.</span>} />
      {taken.length === 0 ? (
        <p className={cn(card, "m-0 px-[22px] py-5 text-[13.5px] text-muted-foreground")}>No change is being followed up right now.</p>
      ) : (
        <div className={cn(card, "overflow-hidden")}>
          <ul className="m-0 list-none p-0">{(all ? taken : taken.slice(0, SHOWN)).map((d) => <FollowUpRow key={d.decision_id} d={d} />)}</ul>
          {taken.length > SHOWN && (
            <Button variant="ghost" className="w-full rounded-none border-t text-[13px] text-muted-foreground" onClick={() => setAll((v) => !v)}>
              {all ? "Show fewer" : `Show all ${taken.length}`}
            </Button>
          )}
        </div>
      )}
    </section>
  );
}

/* ------------------------------------------------------------------ 3 · why it is happening */

function Why({ domains, view, planError }: { domains: DomainView[]; view: PlanView | null; planError: string | null }) {
  const body = view?.plan?.body ?? null;
  const alerts = collectAnomalies(domains).filter((a) => a.metric.status === "alert");
  const goal = body ? goalCopy(body) : null;
  const sales = body?.no_change.sales_per_day;
  const pace = sales ? {
    title: "If nothing changes",
    text: `Net sales average ${inr(sales.central)} a day over 28 days.${sales.low != null && sales.high != null ? ` Recent weeks ran from ${inr(sales.low)} to ${inr(sales.high)}.` : ""}`,
  } : null;
  const young = body?.assumptions.find((item) => /under a month/i.test(item));
  const evidence = body?.any.wanted.replies.find((reply) => reply.reply !== "approve");
  const third = young ? { title: "New campaigns may fall", text: ended(young) }
    : evidence ? { title: `${evidence.role} needs evidence`, text: ended(evidence.reason) } : null;
  const cards = [pace, goal, third].filter((card): card is { title: string; text: string } => !!card);
  const goalsMissing = planError != null && /goal records/i.test(planError);
  const next = body?.any.next;
  const rows: { key: string; tone: "alert" | "watch"; title: string; text: string; tag: string; act: ReactNode }[] = [
    ...alerts.slice(0, 3).map((anomaly) => ({
      key: anomaly.id, tone: "alert" as const, tag: "Outside its normal range",
      title: anomaly.metric.label || anomaly.metric.name || anomaly.metric.metric_id, text: anomalyText(anomaly),
      act: <Button size="sm" variant="outline" onClick={() => void investigate(anomaly)}>Find the cause</Button>,
    })),
    ...(next ? [{
      key: "next", tone: "watch" as const, tag: "Goal gap", title: `${next.owner} is the next lever`, text: ended(next.why),
      act: <Button size="sm" variant="outline" onClick={() => void askSeleric(`${next.owner} · ${next.why}`, `Draft a test brief for ${next.owner}: ${ended(next.why)} Nothing goes live. I will review it before anything changes.`)}>Draft a brief</Button>,
    }] : []),
  ];
  return (
    <section aria-label="Diagnosis">
      <Kicker>Why it's happening</Kicker>
      {rows.length === 0 ? (
        <p className="m-0 mt-3 text-[13px] text-muted-foreground">Nothing is outside its normal range the wrong way.</p>
      ) : (
        <div className="mt-3">
          {rows.map((row, index) => (
            <div key={row.key} className={cn("flex flex-wrap items-start gap-x-5 gap-y-2 border-t border-border py-4", index === rows.length - 1 && "border-b")}>
              <Dot tone={row.tone} />
              <div className="min-w-0 flex-1">
                <div className="font-medium">{row.title} <span className="ml-1 text-[12px] font-normal text-muted-foreground">{row.tag}</span></div>
                <div className="text-[13px] text-muted-foreground">{row.text}</div>
              </div>
              {row.act}
            </div>
          ))}
        </div>
      )}
      {planError && <p role={goalsMissing ? "status" : "alert"} className={cn("m-0 mt-4 text-[13px]", goalsMissing ? "text-muted-foreground" : "text-destructive")}>{goalsMissing ? "Company goals are not connected yet, so there is no plan to show. The numbers above are still live." : planError}</p>}
      {view && !body && !planError && <p className="m-0 mt-4 text-[13px] text-muted-foreground">No plan yet. One is made every hour.</p>}
      {cards.length > 0 && (
        <div className="mt-4 grid gap-4 sm:grid-cols-[repeat(auto-fit,minmax(240px,1fr))]">
          {cards.map((card) => (
            <div key={card.title} className="rounded-lg border bg-card p-[18px]">
              <div className="font-medium">{card.title}</div>
              <div className="mt-1 text-[13px] text-muted-foreground">{card.text}</div>
            </div>
          ))}
        </div>
      )}
      {body && (
        <details className="mt-4 text-[13px] text-muted-foreground">
          <summary className="cursor-pointer">How the plan was made</summary>
          <div className="mt-2"><Answers body={body} /></div>
          <ul className="mt-2 grid list-disc gap-1 pl-4">{body.assumptions.map((item) => <li key={item}>{item}</li>)}</ul>
          <p className="mt-2 mb-0">{metaLine(body)}</p>
        </details>
      )}
    </section>
  );
}

export function TodayView({ domains }: { domains: DomainView[] }) {
  const view = useMonitoringStore((s) => s.plan);
  const planError = useMonitoringStore((s) => s.planError);
  return (
    <div className="flex flex-col gap-10">
      <section aria-label="On track">
        <SectionHead step={1} title="On track" />
        <Stand domains={domains} body={view?.plan?.body ?? null} />
        <AlertLine />
        <AdviceList />
      </section>
      <Decide />
      <DidItWork />
      <Why domains={domains} view={view} planError={planError} />
    </div>
  );
}

function anomalyText(anomaly: Anomaly): string {
  const metric = anomaly.metric;
  const value = formatValue(metric.value, metric.unit, metric.display);
  const expected = metric.judgement?.expected != null ? formatValue(metric.judgement.expected, metric.unit, metric.display) : null;
  if (expected) return `${value} against ${expected} expected, in ${anomaly.domain.title}.`;
  return metric.judgement?.reason ? `${ended(metric.judgement.reason)} In ${anomaly.domain.title}.` : `In ${anomaly.domain.title}.`;
}

function metaLine(body: PlanBody): string {
  const share = body.meta_share;
  if (share.verdict === "needs_evidence") return "Unknown whether Meta does enough: its monthly budget and profit target are not entered.";
  if (share.verdict === "met") return "At today's costs Meta meets its assigned share.";
  return `At today's costs Meta does not meet its assigned share.${share.shortfall != null ? ` Meta falls ${inr(share.shortfall)} a month short of its profit target.` : ""}`;
}

function evidenceWord(body: PlanBody | null): boolean {
  return !!body?.any.wanted.replies.some((reply) => reply.reply === "needs_evidence");
}
