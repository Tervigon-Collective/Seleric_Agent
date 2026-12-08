import { useEffect, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { cn } from "cn";
import { botsApi, type Bot, type BotRun, type LedgerDecision } from "../../api/bots";
import { useApproverStore, useBotProposals } from "../../hooks/useBotProposals";
import { useBotsStore } from "../../stores/bots";
import { useConversationStore } from "../../stores/conversation";
import { splitLead, useLedgerStore } from "../../stores/ledger";
import { useShellStore } from "../../stores/shell";
import { inr, stamp } from "../bots/BotsWorkspace";
import { AlertIcon, CheckIcon, ChevronLeftIcon } from "../icons";

/* ------------------------------------------------------------------ navigation between the Marketing pages */

/** One URL parameter per page (?campaign=, ?bot=); a push so Back returns to the list. */
export function setParam(name: string, value: string | null, push = true) {
  const url = new URL(location.href);
  if (value) url.searchParams.set(name, value); else url.searchParams.delete(name);
  if (url.href === location.href) return;
  if (push) history.pushState({ marketing: name }, "", url); else history.replaceState(history.state, "", url);
  window.dispatchEvent(new PopStateEvent("popstate", { state: history.state }));
}
export const readParam = (name: string) => new URL(location.href).searchParams.get(name);

/** Follow one URL parameter, including Back and Forward. */
export function useParam(name: string): string | null {
  const [v, setV] = useState(() => readParam(name));
  useEffect(() => {
    const pop = () => setV(readParam(name));
    window.addEventListener("popstate", pop);
    return () => window.removeEventListener("popstate", pop);
  }, [name]);
  return v;
}

export function openCampaign(name: string) {
  const { workspace, opsPage } = useShellStore.getState();
  const here = workspace === "ops" && opsPage === "campaigns";
  useShellStore.getState().openOps("campaigns");
  // Routing writes ?ops=campaigns first (a new history entry when coming from another page); the campaign then joins
  // that entry, so Back returns to where the user came from.
  queueMicrotask(() => setParam("campaign", name, here));
}

/** Opens one run on the Bots page, with its bot's other runs beside it. */
export function openInBots(runId: string, botId: string) {
  const url = new URL(location.href);
  url.searchParams.set("bot", botId);
  url.searchParams.set("run", runId);
  history.replaceState(history.state, "", url);
  void useBotsStore.getState().select(botId);
  useShellStore.getState().openOps("bots");
}

/** A decision's thread opens in the chat; it carries the change and its impact readings. */
export function openThread(id: string) {
  useShellStore.getState().setWorkspace("conversation");
  void useConversationStore.getState().selectThread(id);
}

/* ------------------------------------------------------------------ page chrome */

export function PageHeader({ title, sub, crumb, actions }: { title: ReactNode; sub?: ReactNode; crumb?: { label: string; onClick: () => void }; actions?: ReactNode }) {
  return (
    <header className="mb-7 flex flex-wrap items-end justify-between gap-x-4 gap-y-3">
      <div className="min-w-0">
        {crumb && (
          <Button variant="link" className="mb-1 h-auto gap-1 p-0 text-[12.5px] font-normal text-muted-foreground hover:text-foreground hover:no-underline" onClick={crumb.onClick}>
            <ChevronLeftIcon className="size-3.5" />{crumb.label}
          </Button>
        )}
        <h1 className="m-0 text-[26px] leading-tight font-semibold tracking-[-0.022em] wrap-anywhere">{title}</h1>
        {sub && <div className="mt-1 flex flex-wrap items-center gap-2 text-[13.5px] text-muted-foreground">{sub}</div>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

export function SectionHead({ step, title, count, right }: { step?: number; title: string; count?: number; right?: ReactNode }) {
  return (
    <div className="mb-3 flex min-h-9 flex-wrap items-center gap-3">
      <h2 className="m-0 flex items-center gap-2.5 text-[15px] font-semibold">
        {step != null && <span aria-hidden className="grid size-[22px] place-items-center rounded-full border bg-card text-[11.5px] font-semibold text-muted-foreground">{step}</span>}
        {title}{count != null && <span className="font-medium text-muted-foreground tabular-nums">{count}</span>}
      </h2>
      {right && <div className="ml-auto flex flex-wrap items-center gap-2.5">{right}</div>}
    </div>
  );
}

export const card = "rounded-[10px] border bg-card shadow-[0_1px_2px_rgba(16,24,40,.04)]";

export function Pill({ tone, children }: { tone: "red" | "amber" | "green" | "muted" | "brand"; children: ReactNode }) {
  const t = { red: "bg-[var(--signal-soft)] text-[var(--danger)]", amber: "bg-[var(--warning-soft)] text-[var(--warning)]", green: "bg-[var(--success-soft)] text-[var(--success)]",
    muted: "bg-muted text-muted-foreground", brand: "bg-[var(--brand-soft)] text-[var(--brand-text)]" }[tone];
  return <span className={cn("inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11.5px] leading-4 font-medium whitespace-nowrap", t)}>{children}</span>;
}

/* ------------------------------------------------------------------ a change: old budget → new */

const VERB: Record<LedgerDecision["change"], string> = { cut: "Cut", raise: "Raise", pause: "Pause", resume: "Restart", launch: "Launch" };

export function changeValues(d: LedgerDecision): { from: number | null; to: number | null } {
  const p = d.source?.proposal;
  const num = (v: unknown) => (typeof v === "number" ? v : null);
  return { from: num(p?.current) ?? d.before_value, to: num(p?.proposed) ?? d.after_value };
}

export function changeTitle(d: LedgerDecision): string {
  const { from, to } = changeValues(d);
  const value = from != null && to != null && d.change !== "pause" && d.change !== "resume" ? ` · ${inr(from)} → ${inr(to)} a day` : "";
  return `${VERB[d.change]} ${d.campaign_name || d.campaign_key}${value}`;
}

export function BudgetMeter({ from, to }: { from: number; to: number }) {
  const top = Math.max(from, to) || 1;
  const delta = to - from;
  return (
    <div aria-label={`Daily budget ${inr(from)} to ${inr(to)}`}>
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-[13px] text-muted-foreground line-through tabular-nums">{inr(from)}</span>
        <span className="text-[20px] font-semibold tracking-[-0.02em] tabular-nums">{inr(to)}<span className="text-xs font-normal text-muted-foreground"> /day</span></span>
      </div>
      <div className="relative mt-2 mb-1.5 h-1.5 rounded-full bg-muted">
        <i className="absolute inset-y-0 left-0 rounded-full bg-[var(--brand)]" style={{ width: `${(to / top) * 100}%` }} />
        <u aria-hidden className="absolute -top-[3px] h-3 w-0.5 rounded bg-border" style={{ left: `calc(${(from / top) * 100}% - 2px)` }} />
      </div>
      <div className={cn("text-[12.5px] font-medium tabular-nums", delta < 0 ? "text-[var(--danger)]" : "text-[var(--success)]")}>
        {delta < 0 ? "−" : "+"}{inr(Math.abs(delta))} a day · {delta < 0 ? "−" : "+"}{Math.round(Math.abs(delta / (from || 1)) * 100)}%
      </div>
    </div>
  );
}

/** The earlier proposal for the same campaign the newest brief replaced, when its value differed. */
function replaced(d: LedgerDecision): string | null {
  const said = d.recommended_by;
  if (said.length < 2) return null;
  const last = said[said.length - 1];
  const prev = [...said].reverse().find((s) => s.proposed != null && s.proposed !== last.proposed);
  if (!prev || prev.current == null || prev.proposed == null) return said.length > 2 ? `Repeated by ${said.length} briefs since ${stamp(said[0].at)}.` : null;
  return `Replaces the ${stamp(prev.at)} proposal (${inr(prev.current)} → ${inr(prev.proposed)}).`;
}

/** One change waiting for a named approver. Needs a BotProposalsProvider for its bot. */
export function ChangeRow({ d, compact = false }: { d: LedgerDecision; compact?: boolean }) {
  const { enabled, approver, busy, approveDecision, rejectDecision, matchFor } = useBotProposals();
  const src = d.source;
  if (!src) return null;
  const last = d.recommended_by[d.recommended_by.length - 1];
  const { from, to } = changeValues(d);
  const p = src.proposal;
  const pending = matchFor(src.run_id, p);
  const why = [p.condition && `${p.condition.replace(/\.$/, "")}.`, p.reason].filter(Boolean).join(" ");
  const swap = replaced(d);
  const label = changeTitle(d);
  const approve = async () => {
    await approveDecision(src.run_id, src.index, p, label);
    void useLedgerStore.getState().load();
    void useBotsStore.getState().loadInbox();
  };
  const reject = async () => {
    await rejectDecision(src.run_id, p);
    void useLedgerStore.getState().load();
  };
  const busyHere = busy === `decision:${src.run_id}:${src.index}`;
  return (
    <li className={cn("grid items-start gap-x-8 gap-y-3 border-t px-[22px] py-5 first:border-t-0 max-md:px-4",
      compact ? "grid-cols-1" : "grid-cols-1 md:grid-cols-[minmax(0,1fr)_220px] xl:grid-cols-[minmax(0,1.25fr)_240px_176px]")}>
      <div className="min-w-0">
        <Button variant="link" className="h-auto p-0 text-left text-[14px] font-semibold whitespace-normal text-foreground wrap-anywhere" onClick={() => openCampaign(d.campaign_name)}>{d.campaign_name || d.campaign_key}</Button>
        <div className="mt-0.5 text-xs text-muted-foreground tabular-nums">{last ? `${last.bot} bot · ${stamp(last.at)}` : ""}</div>
        {why && <p className="m-0 mt-1.5 max-w-[62ch] text-[13.5px] text-foreground/90">{why}</p>}
        {swap && <p className="m-0 mt-2 text-[12.5px] text-[var(--warning)]">{swap}</p>}
      </div>
      {from != null && to != null && d.change !== "pause" && d.change !== "resume"
        ? <BudgetMeter from={from} to={to} />
        : <div className="text-[18px] font-semibold">{VERB[d.change]} the campaign</div>}
      <div className={cn("flex flex-col gap-2", !compact && "md:col-span-2 md:flex-row md:items-center xl:col-span-1 xl:flex-col xl:items-stretch")}>
        <div className="flex gap-2">
          <Button size="sm" className="flex-1 pointer-coarse:h-11" aria-label={`Approve: ${label}`} disabled={!approver || !enabled || busy !== null} onClick={() => void approve()}>{busyHere ? "Running…" : "Approve"}</Button>
          {pending && <Button size="sm" variant="outline" className="flex-1 pointer-coarse:h-11" aria-label={`Reject: ${label}`} disabled={!approver || busy !== null} onClick={() => void reject()}>Reject</Button>}
        </div>
        <Button size="sm" variant="ghost" className="text-muted-foreground pointer-coarse:h-11" onClick={() => openInBots(src.run_id, src.bot_id)}>Open the brief</Button>
      </div>
    </li>
  );
}

/** Who approves, picked once for the session; the server also says whether ad actions are on. */
export function ApproverPicker({ botId }: { botId: string | null }) {
  const approver = useApproverStore((s) => s.approver);
  const setApprover = useApproverStore((s) => s.setApprover);
  const [approvers, setApprovers] = useState<string[]>([]);
  const [enabled, setEnabled] = useState(true);
  useEffect(() => {
    if (!botId) return;
    botsApi.proposals(botId).then((r) => { setApprovers(r.approvers); setEnabled(r.enabled); }).catch(() => undefined);
  }, [botId]);
  return (
    <>
      {!enabled && <span className="text-xs text-[var(--warning)]">Ad actions are off on this server</span>}
      {!approver && enabled && <span className="text-xs text-muted-foreground max-md:hidden">Pick your name to turn on Approve</span>}
      <label className="flex items-center gap-2 text-[12.5px] text-muted-foreground">
        Approving as
        <NativeSelect aria-label="Approver" value={approver} onChange={(e) => setApprover(e.target.value)} className="w-auto min-w-[10rem]">
          <NativeSelectOption value="">Choose your name</NativeSelectOption>
          {approvers.map((a) => <NativeSelectOption key={a} value={a}>{a}</NativeSelectOption>)}
        </NativeSelect>
      </label>
    </>
  );
}

/** What the approval returned (done, already done, failed), from the hook of this bot's group. */
export function ApprovalMessage() {
  const { message } = useBotProposals();
  return message ? <p role="status" className="m-0 border-t px-[22px] py-2.5 text-[12.5px] text-muted-foreground max-md:px-4">{message}</p> : null;
}

/* ------------------------------------------------------------------ did it work: taken → 3 h → 24 h → 72 h */

const CHECKS = [3, 24, 72];

export function followUps(d: LedgerDecision): { lead: string; rest: string; at: string }[] {
  return d.events.map((e) => ({ ...splitLead(e.text), at: e.at })).filter((e) => e.lead.endsWith("follow-up"));
}

export function FollowUpRow({ d, now = Date.now() }: { d: LedgerDecision; now?: number }) {
  const taken = d.taken_at ? Date.parse(d.taken_at) : now;
  const reads = followUps(d);
  const latest = reads[reads.length - 1];
  const steps = [{ label: d.change === "launch" ? "Live" : "Made", done: true },
    ...CHECKS.map((h) => ({ label: `${h} h`, done: d.checkpoints.includes(h), due: now >= taken + h * 3600e3 }))];
  const nowAt = steps.findIndex((s) => !s.done);
  const by = d.taken_by?.startsWith("Meta") ? "seen on Meta" : d.taken_by ? `approved by ${d.taken_by}` : "";
  return (
    <li className="grid grid-cols-1 items-center gap-x-8 gap-y-3 border-t px-[22px] py-4 first:border-t-0 md:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)] max-md:px-4">
      <div className="min-w-0">
        <Button variant="link" className="h-auto p-0 text-left text-[14px] font-semibold whitespace-normal text-foreground wrap-anywhere" onClick={() => openCampaign(d.campaign_name)}>{d.campaign_name || d.campaign_key}</Button>
        <div className="mt-0.5 text-[12.5px] text-muted-foreground tabular-nums">{changeTitle(d).replace(`${d.campaign_name} `, "").replace(` ${d.campaign_name}`, "")} · {d.taken_at ? stamp(d.taken_at) : ""}{by ? ` · ${by}` : ""}</div>
      </div>
      <div className="min-w-0">
        <ol className="m-0 grid list-none grid-cols-4 p-0" aria-label="Follow-up readings">
          {steps.map((s, i) => (
            <li key={s.label} className={cn("relative flex flex-col items-center gap-1.5 text-center text-xs text-muted-foreground",
              s.done && "text-foreground", i === nowAt && "font-medium text-[var(--brand-text)]")}>
              {i > 0 && <span aria-hidden className={cn("absolute top-[7px] right-1/2 h-0.5 w-full", steps[i].done ? "bg-[var(--success)]" : "bg-border")} />}
              <span aria-hidden className={cn("relative z-[1] size-4 rounded-full border-2 bg-card", s.done ? "border-[var(--success)] bg-[var(--success)]" : i === nowAt ? "border-[var(--brand)] shadow-[0_0_0_4px_var(--brand-soft)]" : "border-border")} />
              {s.label}{i === nowAt ? " · next" : ""}
            </li>
          ))}
        </ol>
        <p className="m-0 mt-2.5 text-[12.5px] text-muted-foreground">
          {latest ? <><span className="font-medium text-foreground">{latest.lead}:</span> {latest.rest}</> : "First reading 3 hours after the change."}
          {d.thread_id && <> <Button variant="link" className="h-auto p-0 text-[12.5px]" onClick={() => openThread(d.thread_id!)}>Follow-up thread</Button></>}
        </p>
      </div>
    </li>
  );
}

/* ------------------------------------------------------------------ bots: today by hour, and whether the cap bit */

const AUTO = new Set(["cron", "signal", "watch", "webhook"]);
const istDay = (iso: string) => new Date(iso).toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
/** Runs since IST midnight: the hour grid and the run cap are per IST day, as the server counts them. */
export const ranToday = (runs: BotRun[], now = new Date()) => runs.filter((r) => istDay(r.created_at) === istDay(now.toISOString()));
const istHour = (iso: string) => Number(new Date(iso).toLocaleString("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", hour12: false })) % 24;

export type RunKind = "flag" | "calm" | "unv" | "fail" | "skip" | "run";
export const kindOf = (r: Pick<BotRun, "status" | "outcome">): RunKind =>
  r.status === "skipped" || r.outcome === "skipped" ? "skip" : r.status === "failed" ? "fail" : r.status === "queued" || r.status === "running" ? "run"
    : r.outcome === "action_needed" ? "flag" : r.outcome === "unverified" ? "unv" : "calm";
export const KIND: Record<RunKind, { label: string; fill: string }> = {
  flag: { label: "Flagged", fill: "bg-[var(--brand)]" },
  unv: { label: "Could not verify", fill: "bg-[var(--warning)]" },
  fail: { label: "Failed", fill: "bg-[var(--danger)]" },
  calm: { label: "Calm", fill: "bg-muted-foreground/35" },
  run: { label: "Running", fill: "bg-[var(--brand)]/40" },
  skip: { label: "Skipped", fill: "bg-card ring-1 ring-inset ring-muted-foreground/45" },
};
const ORDER: RunKind[] = ["flag", "fail", "unv", "run", "calm", "skip"];

export function countKinds(runs: BotRun[]): Record<RunKind, number> {
  const c: Record<RunKind, number> = { flag: 0, calm: 0, unv: 0, fail: 0, skip: 0, run: 0 };
  for (const r of runs) c[kindOf(r)]++;
  return c;
}

/** Today's runs, one block per run in its IST hour, most important at the bottom; the current hour is outlined. */
export function HourGrid({ runs, tall = false, now = new Date() }: { runs: BotRun[]; tall?: boolean; now?: Date }) {
  const hour = istHour(now.toISOString());
  const by: BotRun[][] = Array.from({ length: 24 }, () => []);
  for (const r of runs) by[istHour(r.created_at)].push(r);
  return (
    <div>
      <div role="img" aria-label={`Runs per hour today: ${runs.length} in all`} className={cn("grid grid-cols-24 items-end gap-[3px]", tall ? "h-[76px]" : "h-14")} style={{ gridTemplateColumns: "repeat(24,minmax(0,1fr))" }}>
        {by.map((list, h) => (
          <div key={h} title={`${String(h).padStart(2, "0")}:00 · ${list.length} run${list.length === 1 ? "" : "s"}`}
            className={cn("flex h-full flex-col-reverse gap-0.5 overflow-hidden rounded px-px py-0.5",
              h === hour ? "ring-1 ring-foreground" : "bg-foreground/[0.03]",
              h > hour && "bg-[repeating-linear-gradient(135deg,transparent_0_4px,rgba(16,24,40,.04)_4px_5px)]")}>
            {[...list].sort((a, b) => ORDER.indexOf(kindOf(a)) - ORDER.indexOf(kindOf(b))).reverse().map((r) => (
              <i key={r.run_id} className={cn("block shrink-0 rounded-[2px]", tall ? "h-2.5" : "h-[7px]", KIND[kindOf(r)].fill)} />
            ))}
          </div>
        ))}
      </div>
      <div className="mt-1 grid text-[11px] text-muted-foreground tabular-nums" style={{ gridTemplateColumns: "repeat(24,minmax(0,1fr))" }}>
        {by.map((_, h) => <span key={h}>{h % 3 ? "" : String(h).padStart(2, "0")}</span>)}
      </div>
    </div>
  );
}

export function KindLegend({ runs }: { runs: BotRun[] }) {
  const c = countKinds(runs);
  const shown = (["flag", "calm", "unv", "fail", "skip"] as RunKind[]).filter((k) => k !== "fail" || c.fail > 0);
  return (
    <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1.5 text-xs text-muted-foreground">
      {shown.map((k) => (
        <span key={k} className="inline-flex items-center gap-1.5"><i aria-hidden className={cn("size-[9px] rounded-[2px]", KIND[k].fill)} />{KIND[k].label} <b className="font-semibold text-foreground tabular-nums">{c[k]}</b></span>
      ))}
    </div>
  );
}

/** Whether the bot is doing its job today: the run cap (scheduled runs only, as the server counts) and the next run. */
export function BotHealth({ bot, runs, className }: { bot: Bot; runs: BotRun[]; className?: string }) {
  const limit = bot.limits?.max_scheduled_runs_per_day;
  const skipped = runs.filter((r) => kindOf(r) === "skip").sort((a, b) => a.created_at.localeCompare(b.created_at));
  const used = runs.filter((r) => AUTO.has(r.trigger_kind) && kindOf(r) !== "skip").length;
  const next = bot.next_run_at ? stamp(bot.next_run_at) : null;
  if (!bot.enabled) {
    return <p className={cn("m-0 flex gap-2.5 rounded-lg bg-muted px-3 py-2.5 text-[13px] text-muted-foreground", className)}>Paused. It runs nothing until it is switched on.</p>;
  }
  if (skipped.length) {
    return (
      <p role="status" className={cn("m-0 flex items-start gap-2.5 rounded-lg bg-[var(--warning-soft)] px-3 py-2.5 text-[13px] text-[var(--warning)]", className)}>
        <AlertIcon className="mt-0.5 size-4 shrink-0" />
        <span><b className="font-semibold">Hit its limit{limit ? ` of ${limit} scheduled runs` : ""} at {stamp(skipped[0].created_at)}.</b> {skipped.length} later {skipped.length === 1 ? "run was" : "runs were"} skipped. Raise the limit in Settings › Advanced.</span>
      </p>
    );
  }
  return (
    <p className={cn("m-0 flex items-start gap-2.5 rounded-lg bg-[var(--success-soft)] px-3 py-2.5 text-[13px] text-[var(--success)]", className)}>
      <CheckIcon className="mt-0.5 size-4 shrink-0" />
      <span><b className="font-semibold">Running normally.</b> {used}{limit ? ` of ${limit}` : ""} scheduled runs today{next ? ` · next at ${next}` : ""}.</span>
    </p>
  );
}
