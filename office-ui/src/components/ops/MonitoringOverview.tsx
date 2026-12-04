import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "cn";
import { monitoringApi, type DomainView, type MetricStatus, type PlanBody, type PlanView } from "../../api/monitoring";
import { useConversationStore } from "../../stores/conversation";
import { useShellStore } from "../../stores/shell";
import { collectAnomalies, headlineMetrics, type Anomaly } from "./anomalies";
import { formatValue } from "./format";
import { investigate } from "./investigate";
import { Answers, PlanInputs } from "./PlanPanel";

/**
 * Monitoring overview, laid out as the approved "Where / Why / Act" frame:
 * where the business stands, why, and the actions still open.
 * Numbers come from the live monitor and the recorded plan. The plan applies nothing.
 */

const ADS_MANAGER = "https://adsmanager.facebook.com/adsmanager/manage/campaigns";
const AUTONOMY_KEY = "seleric.monitoring.autonomy";

type Autonomy = "suggest" | "ask" | "auto";
type Mode = "manual" | "auto";

interface AutonomyState {
  mode: Autonomy;
  stopped: boolean;
  setMode: (mode: Autonomy) => void;
  setStopped: (stopped: boolean) => void;
}

const AutonomyContext = createContext<AutonomyState | null>(null);

function readAutonomy(): { mode: Autonomy; stopped: boolean } {
  try {
    const raw = localStorage.getItem(AUTONOMY_KEY);
    if (!raw) return { mode: "ask", stopped: false };
    const parsed = JSON.parse(raw) as { mode?: string; stopped?: boolean };
    const mode: Autonomy = parsed.mode === "suggest" || parsed.mode === "auto" ? parsed.mode : "ask";
    return { mode, stopped: parsed.stopped === true };
  } catch {
    return { mode: "ask", stopped: false };
  }
}

export function AutonomyProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState(readAutonomy);
  useEffect(() => {
    try { localStorage.setItem(AUTONOMY_KEY, JSON.stringify(state)); } catch { /* private mode */ }
  }, [state]);
  const value: AutonomyState = {
    mode: state.mode,
    stopped: state.stopped,
    setMode: (mode) => setState((s) => ({ ...s, mode, stopped: false })),
    setStopped: (stopped) => setState((s) => ({ ...s, stopped })),
  };
  return <AutonomyContext.Provider value={value}>{children}</AutonomyContext.Provider>;
}

function useAutonomy(): AutonomyState {
  const value = useContext(AutonomyContext);
  if (!value) throw new Error("AutonomyProvider is missing");
  return value;
}

const AUTONOMY_LABEL: Record<Autonomy, string> = {
  suggest: "Suggest only",
  ask: "Ask first",
  auto: "Auto within guardrails",
};

export function AutonomyButton() {
  const { mode, stopped, setMode, setStopped } = useAutonomy();
  const [open, setOpen] = useState(false);
  const label = stopped ? "Stopped" : AUTONOMY_LABEL[mode];
  return (
    <div className="relative">
      <Button
        type="button"
        variant="outline"
        aria-expanded={open}
        aria-haspopup="dialog"
        className={cn(
          "h-auto rounded-full px-3.5 py-1.5 text-[13px] font-normal",
          stopped && "border-destructive text-destructive hover:text-destructive",
        )}
        onClick={() => setOpen((v) => !v)}
      >
        Autonomy: {label}
      </Button>
      {open && (
        <>
          <button type="button" aria-label="Close autonomy" className="fixed inset-0 z-30 cursor-default bg-transparent" onClick={() => setOpen(false)} />
          <div role="dialog" aria-label="How much should Seleric do on its own" className="absolute top-[calc(100%+8px)] right-0 z-40 w-[36rem] max-w-[calc(100vw-20rem)] rounded-lg border bg-popover p-4 text-popover-foreground shadow-lg">
            <p className="m-0 text-[13px] text-muted-foreground">Set it once. Change it any time. The plan still applies nothing until you approve a change.</p>
            <div className="mt-3 flex flex-wrap gap-3">
              {(["suggest", "ask", "auto"] as const).map((id) => {
                const current = !stopped && mode === id;
                const copy = id === "suggest"
                  ? "Seleric diagnoses and recommends. You do everything."
                  : id === "ask"
                    ? "Seleric prepares each action and runs it only after you approve."
                    : "Seleric may run a read-only trace or draft a brief, then report it. Budget changes still wait for you.";
                return (
                  <Button
                    key={id}
                    type="button"
                    variant="outline"
                    aria-pressed={current}
                    onClick={() => { setMode(id); setOpen(false); }}
                    className={cn(
                      "h-auto min-w-[12rem] flex-1 flex-col items-start gap-1 rounded-lg p-4 text-left font-normal whitespace-normal",
                      current && "border-foreground bg-accent",
                    )}
                  >
                    <span className="flex w-full items-center justify-between gap-2 text-sm font-medium">
                      {AUTONOMY_LABEL[id]}
                      {current && <span className="text-[12px] font-normal text-[var(--success)]">Current</span>}
                    </span>
                    <span className="text-[13px] font-normal text-muted-foreground">{copy}</span>
                  </Button>
                );
              })}
            </div>
            <Button
              type="button"
              variant="destructive"
              className="mt-3 h-auto px-3.5 py-2 text-[13px]"
              onClick={() => setStopped(!stopped)}
            >
              {stopped ? "Allow actions again" : "Stop all automatic actions"}
            </Button>
          </div>
        </>
      )}
    </div>
  );
}

const inr = (v: number | null | undefined) => formatValue(v, "INR");
const ended = (s: string) => (s.endsWith(".") ? s : `${s}.`);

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

interface Act {
  id: string;
  title: string;
  impact: string;
  why: string;
  lines: { key: string; label: string; amount: string }[];
  canAuto: boolean;
  preferAuto: boolean;
  autoWhy: string;
  manualCta: string;
  autoCta: string;
  manualDone: string;
  autoDone: string;
  run: (auto: boolean) => Promise<boolean> | boolean;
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

function Kicker({ children }: { children: string }) {
  return <div className="text-[12px] tracking-[0.06em] text-muted-foreground uppercase">{children}</div>;
}

function Dot({ tone }: { tone: "alert" | "watch" | "good" }) {
  const color = tone === "alert" ? "bg-destructive" : tone === "watch" ? "bg-[var(--warning)]" : "bg-[var(--success)]";
  return <span aria-hidden="true" className={cn("mt-[7px] size-2 shrink-0 rounded-full", color)} />;
}

export function MonitoringOverview({ domains }: { domains: DomainView[] }) {
  const { mode: autonomy, stopped } = useAutonomy();
  const [view, setView] = useState<PlanView | null>(null);
  const [planError, setPlanError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [chosen, setChosen] = useState<Record<string, Mode>>({});
  const [done, setDone] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [figuresOpen, setFiguresOpen] = useState(false);

  useEffect(() => {
    let cancelled = false;
    monitoringApi.plan().then(
      (next) => { if (!cancelled) { setView(next); setLoaded(true); } },
      (err) => { if (!cancelled) { setPlanError(err instanceof Error ? err.message : "Could not load the plan"); setLoaded(true); } },
    );
    return () => { cancelled = true; };
  }, []);

  const body = view?.plan?.body ?? null;
  const live = domains.filter((d) => d.enabled && d.snapshot);
  const metrics = live.flatMap((d) => d.snapshot?.metrics ?? []);
  const alerts = collectAnomalies(domains).filter((a) => a.metric.status === "alert");
  const counts = {
    alert: countOf(domains, "alert"),
    watch: countOf(domains, "watch"),
    good: countOf(domains, "good"),
    ok: countOf(domains, "ok"),
    no_data: countOf(domains, "no_data"),
  };
  const tiles = tilesFor(domains);
  const line = standLine(domains);

  const actions = buildActions({
    body,
    inputs: view?.inputs ?? [],
    alerts,
    openFigures: () => setFiguresOpen(true),
  });

  const modeOf = (act: Act): Mode => {
    if (stopped || autonomy === "suggest" || !act.canAuto) return "manual";
    if (act.id in chosen) return chosen[act.id];
    if (autonomy === "auto") return "auto";
    return act.preferAuto ? "auto" : "manual";
  };

  const run = async (act: Act) => {
    const auto = modeOf(act) === "auto";
    setBusy(act.id);
    try {
      const finished = await act.run(auto);
      if (finished) setDone((current) => ({ ...current, [act.id]: true }));
    } finally {
      setBusy(null);
    }
  };

  const goal = body ? goalCopy(body) : null;
  const sales = body?.no_change.sales_per_day;
  const pace = sales ? {
    title: "If nothing changes",
    text: `Net sales average ${inr(sales.central)} a day over 28 days.${sales.low != null && sales.high != null ? ` Recent weeks ran from ${inr(sales.low)} to ${inr(sales.high)}.` : ""}`,
  } : null;
  const young = body?.assumptions.find((item) => /under a month/i.test(item));
  const evidence = body?.any.wanted.replies.find((reply) => reply.reply !== "approve");
  const third = young
    ? { title: "New campaigns may fall", text: ended(young) }
    : evidence
      ? { title: `${evidence.role} needs evidence`, text: ended(evidence.reason) }
      : null;
  const cards = [pace, goal, third].filter((card): card is { title: string; text: string } => !!card);
  const goalPct = body && body.goal.net_sales > 0
    ? Math.round((body.no_change.sales_per_day.central / body.goal.net_sales) * 100)
    : null;
  const openCount = actions.filter((act) => !done[act.id]).length;
  const goalsMissing = planError != null && /goal records/i.test(planError);
  const diagnosis = [
    ...alerts.slice(0, 3).map((anomaly) => ({
      key: anomaly.id,
      tone: "alert" as const,
      title: anomaly.metric.label || anomaly.metric.name || anomaly.metric.metric_id,
      text: anomalyText(anomaly),
      tag: "Needs a trace",
    })),
    ...(body?.any.next ? [{
      key: "next",
      tone: "watch" as const,
      title: `${body.any.next.owner} is the next lever`,
      text: ended(body.any.next.why),
      tag: "Goal gap",
    }] : []),
  ];

  return (
    <div className="flex flex-wrap items-start gap-8">
      <main className="flex min-w-0 flex-[1_1_360px] flex-col gap-10">
        <section data-slot="ops-state" aria-label="Where you stand">
          <Kicker>1 · Where you stand</Kicker>
          <h2 className="m-0 mt-2 text-[26px] leading-[1.3] font-medium tracking-[-0.02em]">{line}</h2>
          {tiles.length > 0 && (
            <div data-slot="ops-headline" aria-label="Headline metrics" className="mt-6 flex flex-wrap">
              {tiles.map(({ id, metric }) => {
                const negative = metric.display === "currency" && metric.value != null && metric.value < 0;
                return (
                  <div key={id} className="min-w-[88px] flex-1 border-t border-border py-3">
                    <div className="text-[12px] text-muted-foreground">{metric.label || metric.name || metric.metric_id}</div>
                    <div className={cn("text-[22px] font-medium tabular-nums", (metric.status === "alert" || negative) && "text-destructive")}>
                      {formatValue(metric.value, metric.unit, metric.display)}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
          {body && goalPct != null && (
            <div className="mt-3">
              <div className="flex justify-between gap-4 text-[13px]">
                <span className="text-foreground">Goal {inr(body.goal.net_sales)} a day</span>
                <span className="text-muted-foreground">28-day average {inr(body.no_change.sales_per_day.central)} · {goalPct}%</span>
              </div>
              <div className="mt-2 h-1 rounded-sm bg-muted">
                <div className="h-1 rounded-sm bg-foreground" style={{ width: `${Math.min(100, Math.max(0, goalPct))}%` }} />
              </div>
            </div>
          )}
          <ul className="m-0 mt-4 flex list-none flex-wrap gap-x-5 gap-y-2 p-0 text-[13px] text-muted-foreground">
            {counts.alert > 0 && <li className="flex items-center gap-1.5"><span aria-hidden className="size-2 rounded-full bg-destructive" />{counts.alert} {counts.alert === 1 ? "needs" : "need"} attention</li>}
            {counts.watch > 0 && <li className="flex items-center gap-1.5"><span aria-hidden className="size-2 rounded-full bg-[var(--warning)]" />{counts.watch} watching</li>}
            {counts.good > 0 && <li className="flex items-center gap-1.5"><span aria-hidden className="size-2 rounded-full bg-[var(--success)]" />{counts.good} better</li>}
            {metrics.length > 0 && <li>{counts.ok} of {metrics.length} normal</li>}
            {counts.no_data > 0 && <li>{counts.no_data} without a verdict</li>}
          </ul>
        </section>

        <section aria-label="Diagnosis">
          <Kicker>2 · Diagnosis</Kicker>
          {diagnosis.length === 0 ? (
            <p className="m-0 mt-3 text-[13px] text-muted-foreground">Nothing is outside its normal range the wrong way.</p>
          ) : (
            <div className="mt-3">
              {diagnosis.map((row, index) => (
                <div key={row.key} className={cn("flex gap-5 border-t border-border py-4", index === diagnosis.length - 1 && "border-b")}>
                  <Dot tone={row.tone} />
                  <div className="min-w-0 flex-1">
                    <div className="font-medium">{row.title}</div>
                    <div className="text-[13px] text-muted-foreground">{row.text}</div>
                  </div>
                  <span className="shrink-0 text-[12px] whitespace-nowrap text-muted-foreground">{row.tag}</span>
                </div>
              ))}
            </div>
          )}
        </section>

        <section aria-label="Insights">
          <Kicker>3 · Insights</Kicker>
          {planError && <p role={goalsMissing ? "status" : "alert"} className={cn("m-0 mt-3 text-[13px]", goalsMissing ? "text-muted-foreground" : "text-destructive")}>{goalsMissing ? "Company goals are not connected yet, so there is no plan to show. The numbers above are still live." : planError}</p>}
          {loaded && !body && !planError && <p className="m-0 mt-3 text-[13px] text-muted-foreground">No plan yet. One is made every hour.</p>}
          {cards.length > 0 && (
            <div className="mt-3 flex flex-wrap gap-4">
              {cards.map((card) => (
                <div key={card.title} className="min-w-[240px] flex-1 rounded-lg border bg-card p-[18px]">
                  <div className="font-medium">{card.title}</div>
                  <div className="mt-1 text-[13px] text-muted-foreground">{card.text}</div>
                </div>
              ))}
            </div>
          )}
          {body && (
            <details className="mt-4 text-[13px] text-muted-foreground">
              <summary className="cursor-pointer">How this plan was made</summary>
              <div className="mt-2"><Answers body={body} /></div>
              <ul className="mt-2 grid list-disc gap-1 pl-4">{body.assumptions.map((item) => <li key={item}>{item}</li>)}</ul>
              <p className="mt-2 mb-0">{metaLine(body)}</p>
            </details>
          )}
        </section>
      </main>

      <aside data-slot="ops-act" aria-label="Act" className="box-border flex w-[460px] max-w-full min-w-0 flex-[0_1_460px] flex-col gap-5 rounded-lg border bg-card p-6">
        <div>
          <Kicker>4 · Act</Kicker>
          <div className="mt-1.5 text-[18px] font-medium">{openCount} {openCount === 1 ? "action" : "actions"} open</div>
          <div className="text-[13px] text-muted-foreground">Choose who does each one. Nothing runs until you approve.</div>
        </div>
        {actions.length === 0 && loaded && <p className="m-0 border-t border-border pt-4 text-[13px] text-muted-foreground">Nothing to act on.</p>}
        {actions.map((act) => {
          const auto = modeOf(act) === "auto";
          const finished = !!done[act.id];
          const autoOff = !act.canAuto || stopped || autonomy === "suggest";
          return (
            <div key={act.id} className="flex flex-col gap-2.5 border-t border-border pt-[18px]">
              <div className="flex items-start justify-between gap-3">
                <div className="font-medium">{act.title}</div>
                <span className="shrink-0 text-[12px] whitespace-nowrap text-muted-foreground">{act.impact}</span>
              </div>
              <div className="text-[13px] text-muted-foreground">{act.why}</div>
              {act.lines.length > 0 && (
                <ul className="m-0 grid list-none gap-0.5 p-0 text-[13px] text-muted-foreground">
                  {act.lines.map((row) => (
                    <li key={row.key} className="flex gap-3">
                      <span className="min-w-0 truncate">{row.label}</span>
                      <span className="ml-auto shrink-0 tabular-nums">{row.amount}</span>
                    </li>
                  ))}
                </ul>
              )}
              {finished ? (
                <div className="flex items-center justify-between gap-3 text-[13px] text-[var(--success)]">
                  <span>{auto ? act.autoDone : act.manualDone}</span>
                  <Button type="button" variant="link" className="h-auto p-0 text-[12px] font-normal text-muted-foreground underline" onClick={() => setDone((current) => ({ ...current, [act.id]: false }))}>Undo</Button>
                </div>
              ) : (
                <>
                  <div className="flex self-start rounded-lg border border-border p-0.5" role="group" aria-label={`Who does ${act.title}`}>
                    <Button type="button" variant="ghost" className={cn("h-auto rounded-md px-3 py-1.5 text-[13px] font-normal", !auto ? "bg-muted text-foreground hover:bg-muted hover:text-foreground" : "text-muted-foreground")} onClick={() => setChosen((current) => ({ ...current, [act.id]: "manual" }))}>I'll do it</Button>
                    <Button type="button" variant="ghost" disabled={autoOff} className={cn("h-auto rounded-md px-3 py-1.5 text-[13px] font-normal", auto ? "bg-muted text-foreground hover:bg-muted hover:text-foreground" : "text-muted-foreground")} onClick={() => setChosen((current) => ({ ...current, [act.id]: "auto" }))}>Seleric does it</Button>
                  </div>
                  <div className="text-[12px] text-muted-foreground">{auto ? `${act.autoWhy} You approve first; it runs within guardrails.` : act.canAuto ? "You do it yourself and mark it done." : act.autoWhy}</div>
                  <div>
                    <Button type="button" disabled={busy === act.id} onClick={() => void run(act)}>
                      {busy === act.id ? "Working…" : auto ? act.autoCta : act.manualCta}
                    </Button>
                  </div>
                  {act.id === "figures" && figuresOpen && view && (
                    <PlanInputs bare inputs={view.inputs} onSaved={(next) => { setView(next); if (next.inputs.every((input) => input.current)) setDone((current) => ({ ...current, figures: true })); }} />
                  )}
                </>
              )}
            </div>
          );
        })}
        <p className="m-0 border-t border-border pt-3.5 text-[12px] text-muted-foreground">Seleric may only change Meta campaigns it created, so budget changes here are a record until you make them in Ads Manager. A trace or a draft opens in chat, and you approve anything that would change the account.</p>
      </aside>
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

function buildActions({ body, inputs, alerts, openFigures }: {
  body: PlanBody | null;
  inputs: PlanView["inputs"];
  alerts: Anomaly[];
  openFigures: () => void;
}): Act[] {
  const actions: Act[] = [];
  const rules = body?.any.best;
  if (rules && rules.changes.length > 0) {
    const saved = rules.changes.filter((change) => change.spend_per_day < 0).reduce((sum, change) => sum + Math.abs(change.spend_per_day), 0);
    const stops = body!.any.wanted.replies.filter((reply) => reply.reply !== "approve");
    actions.push({
      id: "cuts",
      title: `${rules.changes.every((change) => change.step === "lower") ? "Cut" : "Change"} ${rules.changes.length} ${rules.changes.length === 1 ? "campaign" : "campaigns"}`,
      impact: `${rules.profit >= 0 ? "+" : ""}${inr(rules.profit)} expected`,
      why: `${saved > 0 ? `Saves ${inr(saved)} a day. ` : ""}Expected profit over the test: ${inr(rules.profit)} (bad case ${inr(rules.adverse)}).${stops[0] ? ` ${stops[0].role} ${stops[0].reply === "needs_evidence" ? "needs evidence" : "refuses"} for a larger plan: ${ended(stops[0].reason)}` : ""}`,
      lines: rules.changes.map((change) => ({
        key: change.owner,
        label: `${change.step === "raise" ? "Raise" : "Cut"} ${change.name}`,
        amount: `${inr(change.spend_per_day)} a day`,
      })),
      canAuto: false,
      preferAuto: false,
      autoWhy: "This plan is a record. You make the change in Ads Manager.",
      manualCta: "Open in Ads Manager",
      autoCta: "Open in Ads Manager",
      manualDone: "Marked done. Make the change in Ads Manager.",
      autoDone: "Marked done. Make the change in Ads Manager.",
      run: () => { window.open(ADS_MANAGER, "_blank", "noopener"); return true; },
    });
  }
  if (alerts.length > 0) {
    const first = alerts[0];
    const title = first.metric.label || first.metric.name || first.metric.metric_id;
    const names = alerts.slice(0, 3).map((anomaly) => anomaly.metric.label || anomaly.metric.name || anomaly.metric.metric_id);
    actions.push({
      id: "trace",
      title: alerts.length === 1 ? `Trace ${title}` : `Trace ${alerts.length} metrics outside range`,
      impact: first.metric.judgement?.expected != null ? `${formatValue(first.metric.value, first.metric.unit, first.metric.display)} vs ${formatValue(first.metric.judgement.expected, first.metric.unit, first.metric.display)}` : formatValue(first.metric.value, first.metric.unit, first.metric.display),
      why: `${names.join(", ")}. Finds what is driving ${alerts.length === 1 ? "it" : "them"}. Read only.`,
      lines: [],
      canAuto: true,
      preferAuto: true,
      autoWhy: "Read only, so it is safe to run now.",
      manualCta: "Mark as handled",
      autoCta: "Run trace",
      manualDone: "Marked handled.",
      autoDone: "Seleric is tracing. The result opens in chat.",
      run: async (auto) => {
        if (!auto) return true;
        await investigate(first);
        return true;
      },
    });
  }
  if (body?.any.next) {
    const next = body.any.next;
    actions.push({
      id: "next",
      title: `Plan the next step for ${next.owner}`,
      impact: "Goal gap",
      why: ended(next.why),
      lines: [],
      canAuto: true,
      preferAuto: false,
      autoWhy: "Seleric drafts the brief in chat. Nothing goes live.",
      manualCta: "Mark as planned",
      autoCta: "Draft brief",
      manualDone: "Marked as planned.",
      autoDone: "Draft opened in chat for your review.",
      run: async (auto) => {
        if (!auto) return true;
        useShellStore.getState().askAbout(`${next.owner} · ${next.why}`);
        await useConversationStore.getState().createThread();
        await useConversationStore.getState().submit(`Draft a test brief for ${next.owner}: ${ended(next.why)} Nothing goes live. I will review it before anything changes.`);
        return true;
      },
    });
  }
  const missing = inputs.filter((input) => !input.current);
  if (missing.length > 0) {
    actions.push({
      id: "figures",
      title: `Add ${missing.length} missing ${missing.length === 1 ? "figure" : "figures"}`,
      impact: evidenceWord(body) ? "Unlocks a larger plan" : "Not entered",
      why: missing.map((input) => input.label).join(", ") + ".",
      lines: [],
      canAuto: false,
      preferAuto: false,
      autoWhy: "Only you know these numbers.",
      manualCta: "Enter figures",
      autoCta: "Enter figures",
      manualDone: "Figures saved.",
      autoDone: "Figures saved.",
      run: () => { openFigures(); return false; },
    });
  }
  return actions;
}

function evidenceWord(body: PlanBody | null): boolean {
  return !!body?.any.wanted.replies.some((reply) => reply.reply === "needs_evidence");
}
