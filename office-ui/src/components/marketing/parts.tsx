import { useEffect, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { cn } from "cn";
import { botsApi, type AdChangeRequest, type Bot, type BotRun, type LedgerDecision, type Verdict } from "../../api/bots";
import { CreativePreview } from "../bots/PendingChanges";
import { cronText } from "../bots/BotSettingsPage";
import { BotProposalsProvider, matchPending, useApproverStore, useBotProposals } from "../../hooks/useBotProposals";
import type { DecideGroup, DecideOption } from "../../stores/decisions";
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

function Actions({ label, approve, reject, reasoning, busy, compact }: {
  label: string; approve: () => void; reject: () => void; reasoning: () => void; busy: boolean; compact: boolean;
}) {
  const { enabled, approver, busy: anyBusy } = useBotProposals();
  return (
    <div className={cn("flex flex-col gap-2", !compact && "md:col-span-2 xl:col-span-1")}>
      <div className="flex gap-2">
        <Button size="sm" className="flex-1 pointer-coarse:h-11" aria-label={`Approve: ${label}`} disabled={!approver || !enabled || anyBusy !== null} onClick={approve}>{busy ? "Running…" : "Approve"}</Button>
        <Button size="sm" variant="outline" className="flex-1 pointer-coarse:h-11" aria-label={`Reject: ${label}`} disabled={!approver || anyBusy !== null} onClick={reject}>Reject</Button>
      </div>
      <Button size="sm" variant="ghost" className="text-muted-foreground pointer-coarse:h-11" onClick={reasoning}>View reasoning</Button>
    </div>
  );
}

const rowGrid = (compact: boolean) => cn("grid items-start gap-x-8 gap-y-4 border-t px-[22px] py-5 first:border-t-0 max-md:px-4",
  compact ? "grid-cols-1 px-[18px]" : "grid-cols-1 md:grid-cols-[minmax(0,1fr)_220px] xl:grid-cols-[minmax(0,1.25fr)_240px_176px]");

/** How a row sits in Decide: alone (titled by its campaign) or as one bot's option in a campaign's card (D-280). */
interface RowPlace { compact?: boolean; inGroup?: boolean; onApproved?: () => Promise<void> }

/** One change waiting for a named approver. Needs a BotProposalsProvider for its bot. */
export function ChangeRow({ d, compact = false, inGroup = false, onApproved }: { d: LedgerDecision } & RowPlace) {
  const { approver, busy, approveDecision, matchFor, decide, setMessage } = useBotProposals();
  const src = d.source;
  if (!src) return null;
  const last = d.recommended_by[d.recommended_by.length - 1];
  const { from, to } = changeValues(d);
  const p = src.proposal;
  const why = [p.condition && (p.condition.endsWith(".") ? p.condition : `${p.condition}.`), p.reason].filter(Boolean).join(" ");
  const swap = replaced(d);
  const label = changeTitle(d);
  const refresh = () => { void useLedgerStore.getState().load(); void useBotsStore.getState().loadInbox(); };
  const approve = async () => { if (await approveDecision(src.run_id, src.index, p, label)) await onApproved?.(); refresh(); };
  const reject = async () => {
    const pending = matchFor(src.run_id, p);
    try {
      if (pending) await decide(pending, false);
      await botsApi.rejectDecision(d.decision_id, approver);
      setMessage(`Rejected: ${label}. Briefs will not reopen it today.`);
    } catch (e) { setMessage(e instanceof Error ? e.message : "Could not reject"); }
    refresh();
  };
  return (
    <li className={rowGrid(compact)}>
      <div className="min-w-0">
        {inGroup ? <p className="m-0 text-[14px] font-semibold">{last ? `${last.bot} bot` : "A bot"}<span className="font-normal text-muted-foreground tabular-nums"> · {last ? stamp(last.at) : ""}</span></p> : <>
          {compact ? <p className="m-0 text-[14px] font-semibold wrap-anywhere">{d.campaign_name || d.campaign_key}</p>
            : <Button variant="link" className="h-auto p-0 text-left text-[14px] font-semibold whitespace-normal text-foreground wrap-anywhere" onClick={() => openCampaign(d.campaign_name)}>{d.campaign_name || d.campaign_key}</Button>}
          <div className="mt-0.5 text-xs text-muted-foreground tabular-nums">{last ? `${last.bot} bot · ${stamp(last.at)}` : ""}</div>
        </>}
        {why && <p className="m-0 mt-1.5 max-w-[62ch] text-[13.5px] text-foreground/90">{why}</p>}
        {swap && <p className="m-0 mt-2 text-[12.5px] text-[var(--warning)]">{swap}</p>}
      </div>
      {from != null && to != null && d.change !== "pause" && d.change !== "resume"
        ? <BudgetMeter from={from} to={to} />
        : <div className="text-[18px] font-semibold">{VERB[d.change]} the campaign</div>}
      <Actions label={label} compact={compact} busy={busy === `decision:${src.run_id}:${src.index}`}
        approve={() => void approve()} reject={() => void reject()} reasoning={() => openInBots(src.run_id, src.bot_id)} />
    </li>
  );
}

/** What a filed change does, as Decide shows a bot's advice: a budget meter, or the status change in words. */
function FiledChange({ r }: { r: AdChangeRequest }) {
  const live = useLedgerStore((s) => s.ledger?.campaigns.find((c) => c.key === r.target?.campaign_key));
  const t = r.target;
  if (t?.change === "budget" && t.after != null && live?.daily_budget != null) return <BudgetMeter from={live.daily_budget} to={t.after} />;
  if (t?.change === "pause" || t?.change === "resume") return <div className="text-[18px] font-semibold">{t.change === "pause" ? "Pause" : "Restart"} the campaign</div>;
  const launch = r.calls.some((c) => c.tool === "meta_campaigns_create");
  return <div className="text-[13.5px] text-muted-foreground">{launch ? "New campaign" : "Change"} · {r.calls.length} step{r.calls.length === 1 ? "" : "s"} on Meta</div>;
}

/** A change a bot filed for approval (chat, a launch, a chat request): the same row as a bot's advice. */
export function FiledRow({ r, botId, botName, compact = false, inGroup = false, onApproved }: { r: AdChangeRequest; botId: string; botName: string } & RowPlace) {
  const { busy, decide } = useBotProposals();
  const run = async (approve: boolean) => { if (await decide(r, approve) && approve) await onApproved?.(); void useLedgerStore.getState().load(); };
  const reasoning = () => (r.bot_run_id ? openInBots(r.bot_run_id, botId) : openBotChat(botId));
  return (
    <li className={rowGrid(compact)}>
      <div className="min-w-0">
        {inGroup ? <p className="m-0 text-[14px] font-semibold">{botName} bot<span className="font-normal text-muted-foreground tabular-nums"> · {stamp(r.created_at)}</span></p> : <>
          <p className="m-0 text-[14px] font-semibold wrap-anywhere">{r.summary}</p>
          <div className="mt-0.5 text-xs text-muted-foreground tabular-nums">{botName} bot · {stamp(r.created_at)} · until {stamp(r.expires_at)}</div>
        </>}
        {r.reason && <p className="m-0 mt-1.5 max-w-[62ch] text-[13.5px] text-foreground/90 line-clamp-4">{r.reason}</p>}
        {!!r.creatives?.length && <div className="mt-3 flex flex-wrap gap-3">{r.creatives.map((f) => <CreativePreview key={f.key} botId={botId} file={f} />)}</div>}
      </div>
      <FiledChange r={r} />
      <Actions label={r.summary} compact={compact} busy={busy === r.request_id} approve={() => void run(true)} reject={() => void run(false)} reasoning={reasoning} />
    </li>
  );
}

/** A bot's chat, where creatives are uploaded and launches are planned from the SOP (D-267, D-269). */
export function openBotChat(botId: string) {
  const url = new URL(location.href);
  url.searchParams.set("bot", botId);
  url.searchParams.set("settings", "chat");
  url.searchParams.delete("run");
  history.replaceState(history.state, "", url);
  void useBotsStore.getState().select(botId);
  useShellStore.getState().openOps("bots");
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


/* ------------------------------------------------------------------ decide: one campaign, one or more bots' options */

/** D-280: approving one bot's option for a campaign turns the others down for the day, with the same approver. */
async function rejectOthers(g: DecideGroup, kept: DecideOption, approver: string): Promise<void> {
  const filed = useLedgerStore.getState().filed;
  await Promise.all(g.options.filter((o) => o !== kept).map(async (o) => {
    if (o.kind === "filed") return botsApi.decideProposal(o.botId, o.r.request_id, false, approver);
    const pending = matchPending(filed[o.botId] ?? [], o.d.source!.run_id, o.d.source!.proposal);
    if (pending) await botsApi.decideProposal(o.botId, pending.request_id, false, approver);
    return botsApi.rejectDecision(o.d.decision_id, approver);
  }));
}

function OptionRow({ g, o, name, compact = false }: { g: DecideGroup; o: DecideOption; name: (id: string) => string; compact?: boolean }) {
  const inGroup = g.options.length > 1;
  const onApproved = inGroup ? () => rejectOthers(g, o, useApproverStore.getState().approver).catch(() => undefined) : undefined;
  return (
    <BotProposalsProvider botId={o.botId} shared>
      <ul className="m-0 list-none p-0">
        {o.kind === "change" ? <ChangeRow d={o.d} compact={compact} inGroup={inGroup} onApproved={onApproved} />
          : <FiledRow r={o.r} botId={o.botId} botName={name(o.botId)} compact={compact} inGroup={inGroup} onApproved={onApproved} />}
      </ul>
      <ApprovalMessage />
    </BotProposalsProvider>
  );
}

/** A campaign waiting for a decision: its one option, or every bot's option side by side when they disagree. */
export function GroupView({ g, name, compact = false }: { g: DecideGroup; name: (botId: string) => string; compact?: boolean }) {
  if (g.options.length === 1) return <OptionRow g={g} o={g.options[0]} name={name} compact={compact} />;
  return (
    <div aria-label={`${g.name}: bots disagree`}>
      <div className={cn("flex flex-wrap items-center gap-x-3 gap-y-1 px-[22px] pt-5 max-md:px-4", compact && "px-[18px] pt-4")}>
        {!compact && <Button variant="link" className="h-auto p-0 text-left text-[14px] font-semibold whitespace-normal text-foreground wrap-anywhere" onClick={() => openCampaign(g.name)}>{g.name}</Button>}
        <Pill tone="amber">Bots disagree</Pill>
        <span className="text-[12.5px] text-muted-foreground">Approve one; the other{g.options.length === 2 ? " is" : "s are"} rejected for today.</span>
      </div>
      <div className={cn("mx-[22px] mt-3 mb-4 overflow-hidden rounded-lg border bg-muted/20 max-md:mx-4 [&_li]:px-4", compact && "mx-[18px]")}>
        {g.options.map((o) => <div key={o.kind === "change" ? o.d.decision_id : o.r.request_id} className="border-t first:border-t-0"><OptionRow g={g} o={o} name={name} compact={compact} /></div>)}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ did it work: taken → 3 h → 24 h → 72 h */


export function followUps(d: LedgerDecision): { lead: string; rest: string; at: string }[] {
  return d.events.map((e) => ({ ...splitLead(e.text), at: e.at })).filter((e) => e.lead.endsWith("follow-up"));
}

type StepTone = "done" | "good" | "bad" | "flat" | "now" | "todo";
const STEP_DOT: Record<StepTone, string> = {
  done: "border-[var(--success)] bg-[var(--success)]", good: "border-[var(--success)] bg-[var(--success)]",
  bad: "border-[var(--signal)] bg-[var(--signal)]", flat: "border-muted-foreground/50 bg-muted-foreground/50",
  now: "border-[var(--brand)] bg-card shadow-[0_0_0_4px_var(--brand-soft)]", todo: "border-border bg-card",
};
const STEP_TEXT: Record<StepTone, string> = {
  done: "text-foreground", good: "font-medium text-[var(--success)]", bad: "font-medium text-[var(--signal)]",
  flat: "text-foreground", now: "font-medium text-[var(--brand-text)]", todo: "text-muted-foreground",
};
/** D-280: what a reading's verdict says at 24 h, and at 72 h when it settles. */
const AT_24: Record<Verdict, [string, StepTone]> = { working: ["Working", "good"], not_working: ["Not working", "bad"], no_change: ["No clear change", "flat"] };
const AT_72: Record<Verdict, [string, StepTone]> = { working: ["Kept", "good"], not_working: ["Not working", "bad"], no_change: ["No clear change", "flat"] };
/** Changes whose orders can be read against the usual; a pause stops the campaign's own orders and a launch has no usual. */
const JUDGED = new Set(["raise", "cut", "resume"]);

const readingAt = (d: LedgerDecision, h: number) =>
  [...d.events].reverse().find((e) => e.checkpoint === h || (e.checkpoint == null && splitLead(e.text).lead === `${h} h follow-up`));

export function FollowUpRow({ d }: { d: LedgerDecision }) {
  const judged = JUDGED.has(d.change);
  const r24 = readingAt(d, 24), r72 = readingAt(d, 72);
  const settle = (r: typeof r24, words: Record<Verdict, [string, StepTone]>, pending: string): [string, StepTone] =>
    !r ? [pending, "todo"] : r.verdict ? words[r.verdict] : [`${pending} read`, "done"];
  const onMeta = !!d.taken_by?.startsWith("Meta");
  const steps: [string, StepTone][] = [
    [onMeta ? (d.change === "launch" ? "Launched" : "Made on Meta") : "Approved", "done"],
    ["Live on Meta", "done"],
    r24 ? settle(r24, AT_24, "24 h") : ["Measuring", "now"],
    settle(r72, AT_72, judged ? "Kept" : "72 h"),
  ];
  const latest = [...followUps(d)].pop();
  const by = onMeta ? "seen on Meta" : d.taken_by ? `approved by ${d.taken_by}` : "";
  return (
    <li className="grid grid-cols-1 items-center gap-x-8 gap-y-3 border-t px-[22px] py-4 first:border-t-0 md:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)] max-md:px-4">
      <div className="min-w-0">
        <Button variant="link" className="h-auto p-0 text-left text-[14px] font-semibold whitespace-normal text-foreground wrap-anywhere" onClick={() => openCampaign(d.campaign_name)}>{d.campaign_name || d.campaign_key}</Button>
        <div className="mt-0.5 text-[12.5px] text-muted-foreground tabular-nums">{changeTitle(d).replace(`${d.campaign_name} `, "").replace(` ${d.campaign_name}`, "")} · {d.taken_at ? stamp(d.taken_at) : ""}{by ? ` · ${by}` : ""}</div>
      </div>
      <div className="min-w-0">
        <ol className="m-0 grid list-none grid-cols-4 p-0" aria-label="Did it work">
          {steps.map(([label, tone], i) => (
            <li key={i} className={cn("relative flex flex-col items-center gap-1.5 text-center text-xs", STEP_TEXT[tone])}>
              {i > 0 && <span aria-hidden className={cn("absolute top-[7px] right-1/2 h-0.5 w-full", tone === "todo" || tone === "now" ? "bg-border" : "bg-[var(--success)]")} />}
              <span aria-hidden className={cn("relative z-[1] size-4 rounded-full border-2", STEP_DOT[tone])} />
              {label}
            </li>
          ))}
        </ol>
        <p className="m-0 mt-2.5 text-[12.5px] text-muted-foreground">
          {latest ? <><span className="font-medium text-foreground">{latest.lead}:</span> {latest.rest.replaceAll("**", "")}</>
            : "Live. The first reading comes 3 hours after the change, once those hours' orders are in."}
          {!judged && latest && <> No verdict for a {d.change === "launch" ? "launch: it has no usual to compare with" : "pause: its own orders stop"}.</>}
          {d.thread_id && <> <Button variant="link" className="h-auto p-0 text-[12.5px]" onClick={() => openThread(d.thread_id!)}>Follow-up thread</Button></>}
        </p>
      </div>
    </li>
  );
}

/* ------------------------------------------------------------------ bots: what runs them, where they send, today by hour */

const isNum = (v: string) => v !== "" && [...v].every((c) => c >= "0" && c <= "9");

/** A cron in a few words: "Hourly at :15, 10:00–23:00", "Daily at 09:00"; anything else as the settings page says it. */
export function cronShort(cron: string, tz: string): string {
  const [min = "", hour = "", dom = "", mon = "", dow = ""] = cron.trim().split(" ").filter(Boolean);
  if (isNum(min) && dom === "*" && mon === "*" && dow === "*") {
    const mm = min.padStart(2, "0");
    if (hour === "*") return `Hourly at :${mm}`;
    const [a = "", b = ""] = hour.split("-");
    if (isNum(a) && isNum(b)) return `Hourly at :${mm}, ${a.padStart(2, "0")}:${mm}–${b.padStart(2, "0")}:${mm}`;
    if (isNum(hour)) return `Daily at ${hour.padStart(2, "0")}:${mm}`;
  }
  return cronText(cron, tz).replace(` (${tz})`, "");
}

/** What starts a bot, shortest first: its schedules, then alerts, account changes and webhooks. */
export function scheduleLine(bot: Bot): string {
  const on = (bot.triggers ?? []).filter((t) => t.enabled);
  const parts = [
    ...on.filter((t) => t.kind === "cron").map((t) => cronShort(String(t.config.cron), String(t.config.timezone))),
    on.some((t) => t.kind === "signal") && "on alerts",
    on.some((t) => t.kind === "watch") && "on campaign changes",
    on.some((t) => t.kind === "webhook") && "on webhook",
  ].filter((x): x is string => !!x);
  const line = [...new Set(parts)].join(" · ");
  return line ? line[0].toUpperCase() + line.slice(1) : "Only when run by hand";
}

/** Who gets its reports by email: the bot's own list and every schedule's. */
export function recipients(bot: Bot): string[] {
  const own = bot.notify?.email ?? [];
  const scheduled = (bot.triggers ?? []).filter((t) => t.enabled).flatMap((t) => (Array.isArray(t.config.email) ? t.config.email as string[] : []));
  return [...new Set([...own, ...scheduled].map((e) => e.trim().toLowerCase()).filter(Boolean))];
}

/** Starts a run now, outside the schedule (it does not count toward the daily run limit). */
export async function runBotNow(botId: string): Promise<string | null> {
  try { await botsApi.run(botId, "manual"); void useBotsStore.getState().loadInbox(); return null; }
  catch (e) { return e instanceof Error ? e.message : "Could not start a run"; }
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
