import { useEffect, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { useIsMobile } from "@/hooks/use-mobile";
import { cn } from "cn";
import type { DomainView, MetricStatus, PlanBody, PlanView } from "../../api/monitoring";
import { BotProposalsProvider } from "../../hooks/useBotProposals";
import { useBotsStore } from "../../stores/bots";
import { type Decision, useDecisions } from "../../stores/decisions";
import { useMonitoringStore } from "../../stores/monitoring";
import { useNotificationsStore } from "../../stores/notifications";
import { useShellStore } from "../../stores/shell";
import { askPrompt, KIND_LABEL, RunDetail, runLine, stamp } from "../bots/BotsWorkspace";
import { ChevronLeftIcon, MessageIcon } from "../icons";
import { FindingCard } from "../notifications/NotificationCenter";
import { collectAnomalies, headlineMetrics, type Anomaly } from "./anomalies";
import { formatValue } from "./format";
import { askSeleric, investigate } from "./investigate";
import { Answers, PlanInputs } from "./PlanPanel";

/**
 * Monitoring's Today tab, read top to bottom: where the business stands, what needs a decision (bot briefs, recent
 * critical ad alerts and the plan, in one list), and why it is happening. Every item says where it came from and
 * over what window, so an hourly bot brief and the 28-day plan can be told apart when they disagree.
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

/* ------------------------------------------------------------------ 2 · needs your decision */

/** What a list row says: the decision, where it came from and over what window, and what is at stake. */
export function describe(d: Decision): { title: string; source: string; meta: string[]; tone: "alert" | "watch" | "muted" } {
  if (d.kind === "bot") {
    const recs = d.run.report?.proposals?.length ?? 0;
    return {
      title: runLine(d.run), source: `${d.run.bot_name ?? "Bot"} bot`, tone: d.approvable > 0 ? "alert" : "watch",
      meta: [stamp(d.run.created_at), KIND_LABEL[d.run.trigger_kind] ?? d.run.trigger_kind,
        d.approvable > 0 ? `${d.approvable} to approve` : recs > 0 ? plural(recs, "recommendation") : ""],
    };
  }
  if (d.kind === "alert") {
    const where = d.item.entity_name || d.item.path[d.item.path.length - 1] || "Account";
    return {
      title: `${d.item.title}: ${where}`, source: "Ad alert", tone: "alert",
      meta: [`critical since ${stamp(d.item.opened_at)}`, d.item.impact_inr ? `${inr(d.item.impact_inr)} at stake` : ""],
    };
  }
  const body = d.plan.plan?.body;
  if (d.key === "plan:cuts" && body) {
    const changes = body.any.best.changes;
    return {
      title: `${changes.every((c) => c.step === "lower") ? "Cut" : "Change"} ${plural(changes.length, "campaign")}`,
      source: "Plan", tone: "watch",
      meta: [`till ${shortDay(body.review_on)}`, `${body.any.best.profit >= 0 ? "+" : ""}${inr(body.any.best.profit)} expected`],
    };
  }
  const missing = d.plan.inputs.filter((i) => !i.current).length;
  return { title: `Add ${plural(missing, "missing figure")}`, source: "Plan", tone: "muted", meta: [evidenceWord(body ?? null) ? "unlocks a larger plan" : "not entered"] };
}

function DecisionRow({ d, selected, onOpen }: { d: Decision; selected: boolean; onOpen: () => void }) {
  const t = describe(d);
  return (
    <li>
      <Button variant="ghost" onClick={onOpen} aria-current={selected || undefined}
        className={cn("grid h-auto w-full grid-cols-[8px_minmax(0,1fr)] items-start gap-2.5 rounded-lg border border-transparent px-3 py-2.5 text-left font-normal whitespace-normal pointer-coarse:py-3.5",
          selected && "border-[var(--brand-soft-line)] bg-[var(--brand-soft)] hover:bg-[var(--brand-soft)]")}>
        <Dot tone={t.tone} />
        <span className="min-w-0">
          <span className="line-clamp-2 text-[13.5px] font-semibold">{t.title}</span>
          <span className="block text-xs text-muted-foreground tabular-nums">{[t.source, ...t.meta].filter(Boolean).join(" · ")}</span>
        </span>
      </Button>
    </li>
  );
}

/** Opens this run on the Bots tab, with the bot's other runs beside it. */
function openInBots(runId: string, botId: string) {
  const url = new URL(location.href);
  url.searchParams.set("run", runId);
  history.replaceState(history.state, "", url);
  void useBotsStore.getState().select(botId);
  useShellStore.getState().openOps("bots");
}

function PlanCuts({ view, body }: { view: PlanView; body: PlanBody }) {
  const rules = body.any.best;
  const saved = rules.changes.filter((c) => c.spend_per_day < 0).reduce((sum, c) => sum + Math.abs(c.spend_per_day), 0);
  const stop = body.any.wanted.replies.find((r) => r.reply !== "approve");
  // A reason every change shares (usually "Seleric may only change campaigns it created") is said once, below the list.
  const common = rules.changes.every((c) => c.blocked && c.blocked === rules.changes[0].blocked) ? rules.changes[0].blocked : null;
  const title = describe({ kind: "plan", key: "plan:cuts", plan: view, approvable: 0, impact: null, at: "" }).title;
  const ask = () => void askSeleric(`Plan · ${title}`, `The plan proposes: ${rules.changes.map((c) => `${c.step === "raise" ? "raise" : "cut"} ${c.name} by ${inr(Math.abs(c.spend_per_day))} a day`).join("; ")}. Check each against live data and tell me which to make.`);
  return (
    <article className="flex flex-col px-6 pt-5 pb-8 max-md:px-4">
      <p className="m-0 text-[13px] text-muted-foreground tabular-nums">Plan · made {stamp(view.plan!.created_at)} · review {shortDay(body.review_on)}</p>
      <h3 className="m-0 mt-2 text-2xl leading-tight font-bold tracking-tight">{title}</h3>
      <p className="m-0 mt-3 rounded-lg border border-[var(--brand-soft-line)] bg-[var(--brand-soft)] px-4 py-2.5 text-[15px]">
        <span className="font-semibold">Expected: </span>{`${rules.profit >= 0 ? "+" : ""}${inr(rules.profit)}`} profit over the test (bad case {inr(rules.adverse)}).{saved > 0 ? ` Saves ${inr(saved)} a day.` : ""}
      </p>
      {stop && <p className="m-0 mt-3 text-[13px] text-muted-foreground">{stop.role} {stop.reply === "needs_evidence" ? "needs evidence" : "refuses"} for a larger plan: {ended(stop.reason)}</p>}
      <div className="mt-4 flex flex-wrap gap-2">
        <Button onClick={() => window.open(ADS_MANAGER, "_blank", "noopener")}>Open in Ads Manager</Button>
        <Button variant="outline" onClick={ask}><MessageIcon />Ask Seleric</Button>
      </div>
      <ol className="m-0 mt-6 list-none divide-y rounded-lg border p-0 text-[13.5px]">
        {rules.changes.map((c) => (
          <li key={c.owner} className="flex gap-3 px-4 py-2.5">
            <span className="min-w-0 flex-1 wrap-anywhere"><b className="font-semibold">{c.step === "raise" ? "Raise" : "Cut"}</b> {c.name}{c.blocked && c.blocked !== common ? <span className="block text-xs text-[var(--warning)]">{c.blocked}</span> : null}</span>
            <span className="shrink-0 tabular-nums">{inr(c.spend_per_day)} a day</span>
          </li>
        ))}
      </ol>
      <p className="m-0 mt-3 text-xs text-muted-foreground">{common ? `${ended(common)} ` : ""}This plan is a record: make the changes in Ads Manager. The item clears when the next hourly plan sees them.</p>
    </article>
  );
}

function DecisionDetail({ d, onBack }: { d: Decision; onBack?: () => void }) {
  const feed = useNotificationsStore((s) => s.feed);
  const setPlan = useMonitoringStore((s) => s.setPlan);
  const back = onBack && <Button variant="ghost" className="mx-4 mt-3 -mb-2 pointer-coarse:h-11" onClick={onBack}><ChevronLeftIcon />Needs your decision</Button>;
  if (d.kind === "bot") {
    return (
      <BotProposalsProvider botId={d.run.bot_id}>
        {back}
        <RunDetail key={d.run.run_id} run={d.run} onAsk={() => void askSeleric(`${d.run.bot_name ?? "Bot"} · ${runLine(d.run)}`, askPrompt(d.run))} />
        <p className="m-0 border-t px-6 py-3 text-xs text-muted-foreground max-md:px-4">
          From the {d.run.bot_name ?? ""} bot. <Button variant="link" size="sm" className="h-auto p-0 text-xs" onClick={() => openInBots(d.run.run_id, d.run.bot_id)}>See all its runs</Button>
        </p>
      </BotProposalsProvider>
    );
  }
  if (d.kind === "alert") {
    return <>{back}<div className="px-2 pt-2">{feed && <FindingCard item={d.item} now={feed.server_time} actionsEnabled={feed.actions_enabled} />}</div></>;
  }
  const body = d.plan.plan?.body;
  if (d.key === "plan:cuts" && body) return <>{back}<PlanCuts view={d.plan} body={body} /></>;
  return (
    <>{back}
      <article className="flex flex-col gap-3 px-6 pt-5 pb-8 max-md:px-4">
        <p className="m-0 text-[13px] text-muted-foreground">Plan · only you know these numbers</p>
        <h3 className="m-0 text-2xl leading-tight font-bold tracking-tight">{describe(d).title}</h3>
        <p className="m-0 text-[15px] text-foreground/85">The plan cannot weigh every option without them: {d.plan.inputs.filter((i) => !i.current).map((i) => i.label).join(", ")}.</p>
        <PlanInputs bare inputs={d.plan.inputs} onSaved={setPlan} />
      </article>
    </>
  );
}

function Decisions() {
  const decisions = useDecisions();
  const narrow = useIsMobile(768);
  const [sel, setSel] = useState<string | null>(null);
  const current = decisions.find((d) => d.key === sel) ?? (narrow ? undefined : decisions[0]);
  const detailOnly = narrow && !!current;
  // New selection starts at the top of the detail pane (independent of the page scroll).
  useEffect(() => {
    if (!current) return;
    document.querySelector<HTMLElement>('[data-slot="ops-decision-detail"]')?.scrollTo({ top: 0 });
  }, [current?.key]);
  return (
    <section aria-label="Needs your decision" className="min-w-0">
      <Kicker>Needs your decision <span className="tabular-nums">{decisions.length}</span></Kicker>
      {decisions.length === 0 ? (
        <p className="m-0 mt-3 text-[13px] text-muted-foreground">Nothing needs a decision. The bots and the ad alerts keep watching; every run is on the Bots tab.</p>
      ) : (
        /* Desktop: both panes share a viewport-bounded height and scroll on their own, so reading a long
           brief never clips the title/actions off the top of the page scroll. Phones keep full-page stack. */
        <div className="mt-3 grid min-w-0 items-stretch gap-4 md:h-[calc(100dvh-7.5rem)] md:grid-cols-[minmax(280px,0.34fr)_minmax(0,1fr)]">
          <ul className={cn(
            "m-0 flex min-h-0 min-w-0 list-none flex-col gap-0.5 overflow-x-hidden p-0 md:-mx-2 md:overflow-y-auto md:overscroll-contain",
            detailOnly && "hidden",
          )}>
            {decisions.map((d) => <DecisionRow key={d.key} d={d} selected={d.key === current?.key} onOpen={() => setSel(d.key)} />)}
          </ul>
          {current && (
            <div
              data-slot="ops-decision-detail"
              className={cn(
                "@container/detail min-h-0 min-w-0 overflow-x-hidden rounded-lg border bg-card md:overflow-y-auto md:overscroll-contain",
                narrow && !detailOnly && "hidden",
              )}
            >
              <DecisionDetail key={current.key} d={current} onBack={narrow ? () => setSel(null) : undefined} />
            </div>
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
    <div className="flex flex-col gap-8">
      <Stand domains={domains} body={view?.plan?.body ?? null} />
      <Decisions />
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
