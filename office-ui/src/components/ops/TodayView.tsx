import { useEffect, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "cn";
import type { DomainView, MetricStatus, PlanBody, PlanView } from "../../api/monitoring";

import { useBotsStore } from "../../stores/bots";
import { type Advice, alertCampaign, useAdvice, useDecideGroups, useOpenCritical, withdrawnToday } from "../../stores/decisions";
import { takenChanges, useLedgerStore } from "../../stores/ledger";
import { useMonitoringStore } from "../../stores/monitoring";
import { useShellStore } from "../../stores/shell";
import { useTodaySettingsStore } from "../../stores/todaySettings";
import { KIND_LABEL, runLine, stamp } from "../bots/BotsWorkspace";
import { InfoIcon, MessageIcon } from "../icons";
import { ApproverPicker, card, FollowUpRow, GroupView, openCampaign, openInBots, Pill, SectionHead } from "../marketing/parts";
import { Basis, gapSplit, GraphNotes, nowItems, Rest, Stand, useTodayStory, weekday, Where, Why as WhyCard } from "../causal/Today";
import type { TodayStory } from "../../api/causal";
import { collectAnomalies, type Anomaly } from "./anomalies";
import { ForecastMeter } from "./ForecastMeter";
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

/** Prefer order-date twins (metric_id …_order / labelled order date) over hybrid books lines. */
function findPrefer(domains: DomainView[], preds: Array<(text: string) => boolean>) {
  for (const pred of preds) {
    const hit = findOne(domains, pred);
    if (hit) return hit;
  }
  return undefined;
}

function countOf(domains: DomainView[], status: MetricStatus): number {
  return listed(domains).filter((row) => row.domain.enabled && row.domain.snapshot && row.metric.status === status).length;
}


/** The sentence under "Where you stand". Only claims a figure the monitor actually returned. */
export function standLine(domains: DomainView[]): string {
  const profit = findPrefer(domains, [
    (text) => text.includes("net_profit_order") || (text.includes("contribution before ads") && text.includes("order")),
    (text) => text.includes("net profit") && !text.includes("margin"),
  ]);
  const sales = findPrefer(domains, [
    (text) => text.includes("net sales") && !text.includes("profit") && !text.includes("books"),
    (text) => text.includes("net_sales") && !text.includes("profit"),
  ]);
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
    <li className="border-t">
      <Button variant="ghost" onClick={onClick} aria-expanded={a.kind === "plan" ? open : undefined}
        className="grid h-auto w-full grid-cols-[16px_minmax(0,1fr)_auto] items-start gap-3 rounded-none bg-muted/30 px-[22px] py-3 text-left font-normal whitespace-normal hover:bg-muted/60 max-md:grid-cols-[16px_minmax(0,1fr)] max-md:px-4">
        <InfoIcon className="mt-0.5 size-4 text-muted-foreground" />
        <span className="min-w-0 text-[13.5px]">{t.title}{a.kind === "plan" && <span className="text-muted-foreground"> · {t.meta.filter(Boolean).join(" · ")}</span>}</span>
        <span className="shrink-0 text-xs text-muted-foreground tabular-nums max-md:col-start-2">{a.kind === "brief" ? `${a.run.bot_name ?? "Bot"} · ${stamp(a.run.created_at)}` : open ? "Hide" : "Plan · show"}</span>
      </Button>
      {open && a.kind === "plan" && (a.key === "plan:cuts" && body ? <div className="pt-4"><PlanCuts view={a.plan} body={body} /></div> : (
        <div className="px-[22px] pt-3 pb-5 max-md:px-4">
          <p className="m-0 mb-3 text-[13px] text-muted-foreground">The plan cannot weigh every option without them: {a.plan.inputs.filter((i) => !i.current).map((i) => i.label).join(", ")}.</p>
          <PlanInputs bare inputs={a.plan.inputs} onSaved={setPlan} />
        </div>
      ))}
    </li>
  );
}

/** Recent days of a monitored figure, today's bar hatched because the day is not over. */
function DailyBars({ series, goal, label }: { series: { ts: string; value: number }[]; goal: number | null; label: string }) {
  const days = series.slice(-28);
  const top = Math.max(goal ?? 0, ...days.map((d) => d.value), 1);
  const avg = days.length > 1 ? days.slice(0, -1).reduce((a, d) => a + d.value, 0) / (days.length - 1) : null;
  return (
    <figure className="m-0 flex min-w-0 flex-col" aria-label={`${label}, last ${days.length} days`}>
      <div className="relative flex h-[150px] items-end gap-[3px]">
        {goal != null && <span className="absolute inset-x-0 border-t border-dashed border-[var(--brand)]" style={{ bottom: `${(goal / top) * 100}%` }}>
          <span className="absolute right-0 -top-5 text-[11.5px] text-[var(--brand-text)] tabular-nums">Goal · {inr(goal)}</span></span>}
        {avg != null && <span title={`${days.length - 1}-day average · ${inr(avg)}`} className="absolute inset-x-0 z-[1] border-t border-muted-foreground/60" style={{ bottom: `${(avg / top) * 100}%` }} />}
        {days.map((d, i) => {
          const today = i === days.length - 1;
          return <i key={d.ts} title={`${shortDay(d.ts)} · ${inr(d.value)}${today ? " so far" : ""}`} style={{ height: `${Math.max(1, (d.value / top) * 100)}%` }}
            className={cn("block min-w-0 flex-1 rounded-t-[2px]", today ? "bg-[repeating-linear-gradient(135deg,var(--brand)_0_3px,var(--brand-soft)_3px_6px)]" : "bg-foreground/80")} />;
        })}
      </div>
      <figcaption className="mt-1.5 flex justify-between text-[11.5px] text-muted-foreground tabular-nums">
        <span>{shortDay(days[0]?.ts)}</span><span>Today so far</span>
      </figcaption>
    </figure>
  );
}

function OnTrack({ domains, body, live }: { domains: DomainView[]; body: PlanBody | null; live: TodayStory | null }) {
  const critical = useOpenCritical();
  const advice = useAdvice();
  const today = useTodaySettingsStore((s) => s.value);
  const sales = findPrefer(domains, [
    (text) => text.includes("net sales") && !text.includes("profit") && !text.includes("books"),
    (text) => text.includes("net_sales") && !text.includes("profit"),
  ]);
  const profit = findPrefer(domains, [
    (text) => text.includes("net_profit_order") || text.includes("contribution before ads"),
    (text) => text.includes("net profit") && !text.includes("margin"),
  ]);
  const spend = findOne(domains, (text) => text.includes("ad spend"));
  const roas = findPrefer(domains, [
    (text) => text.includes("mer_order") || (text.includes(" mer") && text.includes("order")),
    (text) => text.includes("net roas"),
  ]);
  // Pace goal from Today settings (Settings → Today goal); plan G1 is the enterprise record, not this bar.
  const goal = today.daily_goal_net_sales > 0 ? today.daily_goal_net_sales : null;
  const avgDays = today.avg_days;
  const value = sales?.metric.value ?? null;
  const pct = goal && value != null ? Math.round((value / goal) * 100) : null;
  const share = value && spend?.metric.value != null ? spend.metric.value / value : null;
  const campaigns = [...new Set(critical.map(alertCampaign).filter((c): c is string => !!c))];
  const since = critical.map((i) => i.opened_at).sort()[0];
  // with today's live figures shown above, profit and ad spend come from there only
  const tiles = [
    !live && profit && { label: profit.metric.label || profit.metric.name || "Net profit", value: formatValue(profit.metric.value, profit.metric.unit, profit.metric.display),
      tone: profit.metric.value == null ? "" : profit.metric.value < 0 ? "text-destructive" : "text-[var(--success)]" },
    !live && spend && { label: spend.metric.label || spend.metric.name || "Ad spend", value: formatValue(spend.metric.value, spend.metric.unit, spend.metric.display), tone: "" },
    roas && { label: roas.metric.label || roas.metric.name || "Net ROAS", value: formatValue(roas.metric.value, roas.metric.unit, "multiple"), tone: "" },
    share != null && { label: "Ads share of sales", value: `${Math.round(share * 100)}%`, tone: "", note: "ad spend ÷ net sales" },
  ].filter((t): t is { label: string; value: string; tone: string; note?: string } => !!t);
  return (
    <section aria-label="On track">
      <SectionHead step={1} title="On track?" right={pct != null && <Pill tone={pct >= 100 ? "green" : "muted"}>{pct}% of today's goal so far</Pill>} />
      {live && <div className="mb-4"><Stand d={live} wd={weekday(live.day)} /></div>}
      <div data-slot="ops-state" className={cn(card, "overflow-hidden")}>
        {sales && (
          <div className="grid gap-x-10 gap-y-6 px-[22px] pt-6 pb-5 md:grid-cols-[minmax(240px,300px)_minmax(0,1fr)] max-md:px-4">
            <div className="flex flex-col justify-end">
              <div className="text-[13px] text-muted-foreground">{sales.metric.label || sales.metric.name || "Net sales"} so far</div>
              <div className="mt-1 text-[34px] leading-none font-semibold tracking-[-0.03em] tabular-nums">{formatValue(value, sales.metric.unit, sales.metric.display)}</div>
              {goal != null && <>
                <div className="mt-2 text-[13px] text-muted-foreground">of {inr(goal)} daily goal</div>
                <div className="mt-3 h-1.5 rounded-full bg-muted"><div className="h-1.5 rounded-full bg-foreground" style={{ width: `${Math.min(100, pct ?? 0)}%` }} /></div>
              </>}
              {body && <div className="mt-2 text-[12px] text-muted-foreground">{avgDays}-day average {inr(body.no_change.sales_per_day.central)} a day</div>}
            </div>
            {sales.metric.series.length > 1 && <DailyBars series={sales.metric.series} goal={goal} label={sales.metric.label || "Net sales"} />}
          </div>
        )}
        <ForecastMeter forecast={!live} />
        {tiles.length > 0 && (
          <div data-slot="ops-headline" className="grid border-t sm:grid-cols-2 lg:grid-cols-4">
            {tiles.map((t, i) => (
              <div key={t.label} className={cn("px-[22px] py-4 max-md:px-4", i > 0 && "border-t sm:border-t-0 sm:border-l", i === 2 && "sm:border-l-0 lg:border-l sm:border-t lg:border-t-0", i === 3 && "sm:border-t lg:border-t-0")}>
                <div className="text-[13px] text-muted-foreground">{t.label}</div>
                <div className={cn("mt-1 text-[22px] font-semibold tracking-[-0.02em] tabular-nums", t.tone)}>{t.value}</div>
                {t.note && <div className="text-[12px] text-muted-foreground">{t.note}</div>}
              </div>
            ))}
          </div>
        )}
        {critical.length > 0 && (
          <div role="status" className="flex flex-wrap items-center gap-x-2 gap-y-1 border-t px-[22px] py-3 text-[13.5px] max-md:px-4">
            <span aria-hidden className="size-2 rounded-full bg-[var(--signal)]" />
            <b className="font-semibold">{plural(critical.length, "critical alert")}</b>
            {campaigns.length > 0 && <span>on {plural(campaigns.length, "campaign")}{since ? `, open since ${stamp(since)}` : ""}</span>}
            <Button variant="link" className="ml-auto h-auto p-0 text-[13px]" onClick={() => useShellStore.getState().openOps("campaigns")}>View campaigns →</Button>
          </div>
        )}
        {advice.length > 0 && <ul aria-label="What the bots and the plan advise" className="m-0 list-none p-0">{advice.map((a) => <AdviceRow key={a.key} a={a} />)}</ul>}
        {!sales && tiles.length === 0 && <p className="m-0 px-[22px] py-5 text-[13.5px] text-muted-foreground">{standLine(domains)}</p>}
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ 2 · decide: changes a named person can run */

function Decide() {
  const groups = useDecideGroups();
  const allBots = useBotsStore((s) => s.bots);
  // Bot names for filed requests; the list is otherwise loaded by Campaigns and Bots.
  useEffect(() => { if (!useBotsStore.getState().bots.length) void useBotsStore.getState().loadList(false); }, []);
  const withdrawn = withdrawnToday(useLedgerStore((s) => s.ledger));
  const error = useLedgerStore((s) => s.error);
  const name = (id: string) => allBots.find((b) => b.bot_id === id)?.name ?? "Bot";
  const firstBot = groups[0]?.options[0]?.botId ?? null;
  return (
    <section aria-label="Decide">
      <SectionHead step={2} title="Decide" count={groups.length} right={groups.length > 0 && <ApproverPicker botId={firstBot} />} />
      {error && <p role="alert" className="m-0 mb-3 text-[13px] text-destructive">{error}</p>}
      {groups.length === 0 ? (
        <p className={cn(card, "m-0 px-[22px] py-5 text-[13.5px] text-muted-foreground")}>Nothing to approve. Bots put a change here when it can be run on Meta from Seleric; their other advice is under On track.</p>
      ) : (
        <div className={cn(card, "overflow-hidden")}>
          {groups.map((g) => <div key={g.key} className="border-t first:border-t-0"><GroupView g={g} name={name} /></div>)}
        </div>
      )}
      <p className="m-0 mt-3 flex max-w-[78ch] gap-2 text-[12.5px] text-muted-foreground">
        <InfoIcon className="mt-0.5 size-4 shrink-0" />
        <span>Only changes that run on Meta when approved, one per campaign. A newer brief replaces an older proposal; Reject holds a change off until tomorrow.
          {withdrawn.length > 0 && <> Dropped today: {withdrawn.slice(0, 3).map((d, i) => <span key={d.decision_id}>{i > 0 && ", "}<Button variant="link" className="h-auto p-0 text-[12.5px] text-muted-foreground underline" onClick={() => openCampaign(d.campaign_name)}>{d.campaign_name}</Button></span>)}{withdrawn.length > 3 ? ` and ${withdrawn.length - 3} more` : ""}.</>}
        </span>
      </p>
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
      <SectionHead step={3} title="Did it work?" count={taken.length}
        right={<span className="text-xs text-muted-foreground">Budget changes, launches and pauses from the last 4 days, the newest per campaign, judged on orders at 24 and 72 hours.</span>} />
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

function Why({ domains, view, planError, today }: { domains: DomainView[]; view: PlanView | null; planError: string | null; today: TodayStory | null }) {
  const g = today ? gapSplit(today) : null;
  const body = view?.plan?.body ?? null;
  const avgDays = useTodaySettingsStore((s) => s.value.avg_days);
  const alerts = collectAnomalies(domains).filter((a) => a.metric.status === "alert");
  const goal = body ? goalCopy(body) : null;
  const sales = body?.no_change.sales_per_day;
  const pace = sales ? {
    title: "If nothing changes",
    text: `Net sales average ${inr(sales.central)} a day over ${avgDays} days.${sales.low != null && sales.high != null ? ` Recent weeks ran from ${inr(sales.low)} to ${inr(sales.high)}.` : ""}`,
  } : null;
  const young = body?.assumptions.find((item) => /under a month/i.test(item));
  const evidence = body?.any.wanted.replies.find((reply) => reply.reply !== "approve");
  const third = young ? { title: "New campaigns may fall", text: ended(young) }
    : evidence ? { title: `${evidence.role} needs evidence`, text: ended(evidence.reason) } : null;
  const cards = [pace, goal, third].filter((card): card is { title: string; text: string } => !!card);
  const goalsMissing = planError != null && /goal records/i.test(planError);
  const next = body?.any.next;
  const rows: { key: string; tone: "alert" | "watch"; title: string; text: string; tag: string; act?: ReactNode }[] = [
    ...alerts.slice(0, 3).map((anomaly) => ({
      key: anomaly.id, tone: "alert" as const, tag: "Outside its normal range",
      title: anomaly.metric.label || anomaly.metric.name || anomaly.metric.metric_id, text: anomalyText(anomaly),
      act: <Button size="sm" variant="outline" onClick={() => void investigate(anomaly)}>Find the cause</Button>,
    })),
    ...(today && g ? nowItems(today, g).map((x) => ({ key: x.key, tone: "watch" as const, tag: x.tag, title: x.title, text: x.text })) : []),
    ...(next ? [{
      key: "next", tone: "watch" as const, tag: "Goal gap", title: `${next.owner} is the next lever`, text: ended(next.why),
      act: <Button size="sm" variant="outline" onClick={() => void askSeleric(`${next.owner} · ${next.why}`, `Draft a test brief for ${next.owner}: ${ended(next.why)} Nothing goes live. I will review it before anything changes.`)}>Draft a brief</Button>,
    }] : []),
  ];
  return (
    <section aria-label="Diagnosis">
      <Kicker>Why it's happening</Kicker>
      {today && g && <div className="mt-3"><WhyCard d={today} g={g} wd={weekday(today.day)} /></div>}
      {rows.length === 0 ? (
        // with today's graph above, a red share and "nothing outside its range" would read as a contradiction
        !today && <p className="m-0 mt-3 text-[13px] text-muted-foreground">Nothing is outside its normal range the wrong way.</p>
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
      {today && g && (
        <div className="mt-4 grid gap-2">
          {([["Where today’s sales came from: by hour, by source, by campaign", <Where d={today} />],
            ["The rest of today, and what today’s data can’t say", <Rest d={today} g={g} />],
            ["How these are worked out", <div className="grid max-w-[80ch] gap-2 text-[12.5px] leading-relaxed text-muted-foreground"><p className="m-0"><GraphNotes d={today} wd={weekday(today.day)} /></p><Basis d={today} /></div>]] as const).map(([label, body]) => (
            <details key={label} className="group">
              <summary className="cursor-pointer py-1 text-[13.5px] font-medium">{label}</summary>
              <div className="mt-2">{body}</div>
            </details>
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
  useEffect(() => { void useTodaySettingsStore.getState().load(); }, []);
  const { data: today } = useTodayStory(); // today's live figures and cause-and-effect; the tab stands without them
  return (
    <div className="flex flex-col gap-12">
      <OnTrack domains={domains} body={view?.plan?.body ?? null} live={today} />
      <Decide />
      <DidItWork />
      <Why domains={domains} view={view} planError={planError} today={today} />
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
