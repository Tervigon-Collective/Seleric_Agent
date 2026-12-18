import { Fragment, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { cn } from "cn";
import { BotsOverview } from "../marketing/BotsOverview";
import { BotHealth, card, countKinds, cronShort, HourGrid, KindLegend, kindOf, PageHeader, ranToday, recipients, scheduleLine } from "../marketing/parts";
import { AlertIcon, BotIcon, ChevronLeftIcon, MessageIcon, PlayIcon, PlusIcon, SettingsIcon, XIcon } from "../icons";
import { askSeleric } from "../ops/investigate";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { SafeContent } from "../SafeContent";
import type { AnswerCheck, Bot, BotActivity, BotRun, EdaCheck, Proposal } from "../../api/bots";
import { approvableFromReport, inboxGroups, POLL_MS, stillOpen, useBotsStore } from "../../stores/bots";
import { useConversationStore } from "../../stores/conversation";
import { useShellStore } from "../../stores/shell";
import { ApproverIdentity } from "../ApproverIdentity";
import { BotProposalsProvider, useBotProposals } from "../../hooks/useBotProposals";
import { MeterTable } from "./MeterTable";
import { BotSettingsPage, ChatComposer, humanize, SECTIONS, triggerText, when, type SectionKey } from "./BotSettingsPage";
import { PendingChanges } from "./PendingChanges";

export { cronText, triggerText } from "./BotSettingsPage";
export { inboxGroups } from "../../stores/bots";



const OUTCOME_TONE: Record<string, string> = {
  completed: "bg-[var(--success)]", skipped: "bg-muted-foreground/50", attempted: "bg-[var(--warning)]",
  denied: "bg-destructive", failed: "bg-destructive",
};
const STATUS_LABEL: Record<string, string> = {
  queued: "Queued", running: "Running", completed: "Done", partial: "Partial", failed: "Failed", skipped: "Skipped",
};


/** Activity rows grouped by run, newest run first; rows inside a run oldest first so it reads as a story. */
export function groupByRun(activity: BotActivity[]): { runId: string; rows: BotActivity[] }[] {
  const groups = new Map<string, BotActivity[]>();
  for (const a of activity) groups.set(a.run_id, [...(groups.get(a.run_id) ?? []), a]);
  return [...groups.entries()]
    .map(([runId, rows]) => ({ runId, rows: [...rows].sort((x, y) => x.id - y.id) }))
    .sort((a, b) => b.rows[b.rows.length - 1].id - a.rows[a.rows.length - 1].id);
}


/** Splits the closing "OUTCOME: x — reason" line off the answer so the verdict can lead the card. */
export function splitAnswer(answer: string): { body: string; reason: string } {
  const lines = answer.trimEnd().split("\n");
  const clean = (l: string) => l.replaceAll("*", "").trim();
  // the last OUTCOME line, not the last line: the fact-check note can follow it
  const at = lines.map((l) => clean(l).toUpperCase().startsWith("OUTCOME:")).lastIndexOf(true);
  if (at < 0) return { body: answer, reason: "" };
  const rest = clean(lines[at]).slice("OUTCOME:".length);
  const dash = rest.indexOf("—");
  const reason = dash >= 0 ? rest.slice(dash + 1).trim() : "";
  return { body: [...lines.slice(0, at), ...lines.slice(at + 1)].join("\n").trim(), reason: reason.charAt(0).toUpperCase() + reason.slice(1) };
}

/** The run's verdict in the operator's words (B17 outcomes); tone = band colour. */
const VERDICT: Record<string, { label: string; tone: string; dot: string }> = {
  action_needed: { label: "Needs action", tone: "bg-[var(--signal-soft)] text-[var(--danger)]", dot: "bg-[var(--signal)]" },
  unverified: { label: "Couldn't check", tone: "bg-[var(--warning-soft)] text-[var(--warning)]", dot: "bg-[var(--warning)]" },
  cleared: { label: "Alert cleared", tone: "bg-muted text-muted-foreground", dot: "bg-muted-foreground/60" },
  no_action: { label: "All in order", tone: "bg-[var(--success-soft)] text-[var(--success)]", dot: "bg-[var(--success)]" },
};
const NO_VERDICT = { label: "", tone: "bg-muted text-foreground", dot: "bg-muted-foreground/50" };

export const KIND_LABEL: Record<string, string> = {
  cron: "Schedule", signal: "Monitoring alert", watch: "Campaign edit", webhook: "Webhook", manual: "Run now", chat: "Chat",
};

const live = (r: BotRun) => r.status === "queued" || r.status === "running";

export function verdictOf(r: Pick<BotRun, "outcome" | "status">) {
  const v = VERDICT[r.outcome ?? ""];
  return v ?? { ...NO_VERDICT, label: r.status === "running" || r.status === "queued" ? "Running…" : STATUS_LABEL[r.status] ?? r.status };
}

function RunBody({ r, body }: { r: BotRun; body: string }) {
  if (r.answer) return <div className="text-sm leading-relaxed [&_li]:max-w-[90ch] [&_p]:max-w-[90ch] [&_table]:w-full [&_table]:tabular-nums [&_td]:align-top [&_td]:whitespace-normal [&_td]:[overflow-wrap:normal]"><SafeContent text={body} /></div>;
  if (r.error) return <p className="m-0 text-sm whitespace-pre-wrap text-destructive">{r.error}</p>;
  return live(r) ? <p className="m-0 text-sm text-muted-foreground">The bot is working; its answer appears here.</p> : null;
}

/** What a step adds beyond tool/target/scope: the reason for a denial or failure, a script's purpose and result, the
 * trigger or answer line. A completed read's raw payload says nothing to a reader, so it is left out. */
export function stepText(a: BotActivity): string {
  if (a.kind !== "tool") return a.summary;
  if (a.outcome === "completed" && a.summary.trimStart().startsWith("{")) return "";
  return a.summary.slice(0, 200);
}

const STEP_NAME: Record<string, string> = {
  memory_recall: "Memory", memory_retain: "Saved to memory", notification_center: "Notified", email: "Email",
  bot_eda: "Statistics (EDA)", run_python: "Calculation", meta_campaigns_list: "Live campaign list",
  meta_campaigns_get: "Live campaign details", meta_insights_live: "Live performance",
  bot_settings: "Settings changed", format_document: "Format document",
};


export function stepLabel(a: BotActivity): string {
  if (a.kind === "answer") return `Answer${a.decision ? `: ${(VERDICT[a.decision]?.label ?? a.decision.replace("_", " ")).toLowerCase()}` : ""}`;
  if (a.kind === "trigger") return "Started";
  if (a.kind === "note") return STEP_NAME[a.tool ?? ""] ?? "Note";
  return STEP_NAME[a.tool ?? ""] ?? humanize(a.tool ?? a.kind);
}

export function ActivityTimeline({ activity }: { activity: BotActivity[] }) {
  const groups = useMemo(() => groupByRun(activity), [activity]);
  if (!groups.length) return <p className="m-0 text-sm text-muted-foreground">Nothing yet. Every trigger, tool call and answer shows here.</p>;
  return (
    <ol className="m-0 flex list-none flex-col gap-5 p-0">
      {groups.map((g) => {
        const verdict = VERDICT[g.rows.find((a) => a.kind === "answer")?.decision ?? ""];
        return (
          <li key={g.runId}>
            <p className="m-0 mb-1.5 flex items-center gap-1.5 text-xs font-medium">
              {verdict && <span aria-hidden className={cn("size-2 rounded-full", verdict.dot)} />}
              <span>{verdict?.label ?? "Run"}</span>
              <span className="font-normal text-muted-foreground">· {when(g.rows[0].at)}</span>
            </p>
            <ol className="m-0 flex list-none flex-col gap-1.5 border-l pl-3">
              {g.rows.map((a) => (
                <li key={a.id} className="flex gap-2 text-xs">
                  <span aria-hidden className={cn("mt-1 size-1.5 shrink-0 rounded-full", OUTCOME_TONE[a.outcome])} />
                  <span className="min-w-0 flex-1 break-words">
                    <span className="font-medium" title={[a.target, a.scope && `scope ${a.scope}: ${a.decision}`].filter(Boolean).join("\n") || undefined}>{stepLabel(a)}</span>
                    {a.outcome !== "completed" && <span className="text-muted-foreground"> · {a.outcome}</span>}
                    {a.scope && a.decision && !a.decision.startsWith("allowed") && <span className="block text-destructive">Not allowed: {a.scope} ({a.decision})</span>}
                    {stepText(a) && <span title={stepText(a)} className="line-clamp-2 wrap-anywhere text-muted-foreground">{stepText(a)}</span>}
                  </span>
                </li>
              ))}
            </ol>
          </li>
        );
      })}
    </ol>
  );
}


/* ------------------------------------------------------------------ D-253 inbox: list · decision · campaign today */

const clock = (iso: string) =>
  new Date(iso).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false });
const istDay = (iso: string) => new Date(iso).toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
/** "15:06" today, "26 Nov, 15:06" on earlier days (the inbox can cover a week). */
export const stamp = (iso: string) => (istDay(iso) === istDay(new Date().toISOString()) ? clock(iso) : when(iso));
export const inr = (n: number) => `₹${Math.round(n).toLocaleString("en-IN")}`;
const capital = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);

export function fmtValue(v: number, unit: EdaCheck["unit"]): string {
  if (unit === "inr") return inr(v);
  if (unit === "pct") { const p = v * 100; return `${p.toFixed(p < 10 ? 2 : 0)}%`; }
  return Math.round(v).toLocaleString("en-IN");
}

/** One bot's screen: the inbox narrowed to the open bot's runs. */
function useBotRuns(): BotRun[] {
  const inbox = useBotsStore((s) => s.inbox);
  const id = useBotsStore((s) => s.selectedId);
  return useMemo(() => inbox.filter((r) => r.bot_id === id), [inbox, id]);
}

/** One line for a run: the bot's headline, else its outcome reason, else why it ran. */
/** One line for a run: the bot's headline, else its verdict. The trigger's own reason is machine text, so never. */
export const runLine = (r: BotRun) => r.report?.headline || splitAnswer(r.answer ?? "").reason
  || (r.status === "failed" ? "The run failed" : live(r) ? "Running…" : `${KIND_LABEL[r.trigger_kind] ?? r.trigger_kind} run`);

/** High or Low only says the metric left its usual range, not whether that is good (a high CTR is), so no red. */
const READ: Record<string, { word: string; tone: string }> = {
  Normal: { word: "Usual", tone: "bg-muted text-muted-foreground" },
  High: { word: "Above usual", tone: "bg-foreground/10 text-foreground" },
  Low: { word: "Below usual", tone: "bg-foreground/10 text-foreground" },
};
const readOf = (read: string) => READ[read] ?? { word: read, tone: "bg-muted text-muted-foreground" };

function Pill({ tone, children }: { tone: string; children: ReactNode }) {
  return <span className={cn("inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-bold whitespace-nowrap", tone)}>{children}</span>;
}


/** A run in the list: what the bot concluded, then when, why it ran and how many recommendations it made. */



/** A clean bot: no template presets. Skills, schedules, tools and email are all set later in Settings. */
export function NewBotDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const create = useBotsStore((s) => s.create);
  const busy = useBotsStore((s) => s.busy);
  const [name, setName] = useState("");
  const [role, setRole] = useState("");
  const [goal, setGoal] = useState("");
  useEffect(() => { if (open) { setName(""); setRole(""); setGoal(""); } }, [open]);
  const canCreate = !!name.trim() && !!goal.trim() && !busy;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>New bot</DialogTitle>
          <DialogDescription>Say what this bot is for. It starts with no skills or schedules; add them in Settings.</DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-3">
          <label className="flex flex-col gap-1.5 text-sm font-medium">Goal
            <Textarea value={goal} onChange={(e) => setGoal(e.target.value)} rows={4} className="text-base leading-relaxed font-normal"
              placeholder="Watch our Meta ads and tell me when money is being wasted." />
            <span className="text-xs font-normal text-muted-foreground">One to three plain sentences. Skills handle how.</span>
          </label>
          <div className="grid grid-cols-2 gap-3 max-md:grid-cols-1">
            <label className="flex flex-col gap-1.5 text-sm font-medium">Name
              <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} />
            </label>
            <label className="flex flex-col gap-1.5 text-sm font-medium">Role
              <Input value={role} onChange={(e) => setRole(e.target.value)} maxLength={120} placeholder="Short description" />
            </label>
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button disabled={!canCreate} onClick={async () => {
            if (await create("blank", { name: name.trim(), role: role.trim(), instructions: goal.trim() })) onOpenChange(false);
          }}>Create bot</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** The open bot's controls: on or paused, settings, and a run now (outside the schedule and its daily limit). */
function BotActions({ onSettings }: { onSettings: () => void }) {
  const bot = useBotsStore((s) => s.bot);
  const save = useBotsStore((s) => s.save);
  const runNow = useBotsStore((s) => s.runNow);
  const busy = useBotsStore((s) => s.busy);
  const running = useBotRuns().some(live);
  if (!bot) return null;
  return (
    <>
      <label className="flex items-center gap-1.5 text-sm text-muted-foreground pointer-coarse:min-h-11">
        <Switch checked={bot.enabled} onCheckedChange={(v) => void save({ enabled: v })} aria-label="Bot on" />{bot.enabled ? "On" : "Paused"}
      </label>
      <Button variant="outline" className="pointer-coarse:h-11" aria-label="Bot settings" onClick={onSettings}><SettingsIcon />Settings</Button>
      <Button className="pointer-coarse:h-11" disabled={busy || !bot.enabled || running} onClick={() => void runNow()} aria-busy={running || undefined}>
        <PlayIcon />{running ? "Running…" : "Run now"}
      </Button>
    </>
  );
}

const dayLabel = (iso: string) => {
  const d = istDay(iso);
  if (d === istDay(new Date().toISOString())) return "Today";
  if (d === istDay(new Date(Date.now() - 864e5).toISOString())) return "Yesterday";
  return new Date(iso).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", weekday: "short", day: "numeric", month: "short" });
};

type ThreadItem = { kind: "run" | "chat"; run: BotRun } | { kind: "skips"; runs: BotRun[] };

function BotSays({ name, children, at }: { name: string; children: ReactNode; at: string }) {
  return (
    <div className="flex gap-3">
      <span aria-hidden className="mt-0.5 grid size-7 shrink-0 place-items-center rounded-full bg-[var(--brand-soft)] text-[var(--brand-text)]"><BotIcon className="size-3.5" /></span>
      <div className="min-w-0 flex-1">
        <p className="m-0 mb-0.5 text-[12.5px] text-muted-foreground"><span className="font-medium text-foreground">{name}</span> · <span className="tabular-nums">{clock(at)}</span></p>
        {children}
      </div>
    </div>
  );
}

/** One bot's day as a chat, oldest first: what it reported and what you asked it, in the order they happened.
 *  A chat turn is a run too (trigger_kind "chat"); runs in a row skipped by the daily limit read as one line. */
function BotThread({ name, onOpen }: { name: string; onOpen: (runId: string) => void }) {
  const all = useBotRuns();
  const chat = useBotsStore((s) => s.chat);
  const days = useBotsStore((s) => s.inboxDays);
  const loadInbox = useBotsStore((s) => s.loadInbox);
  const runs = useMemo(() => all.filter((r) => r.trigger_kind !== "chat"), [all]);
  const g = useMemo(() => inboxGroups(runs), [runs]);
  const items = useMemo(() => {
    const out: ThreadItem[] = [];
    const merged = [...runs, ...chat.filter((c) => !runs.some((r) => r.run_id === c.run_id))];
    for (const r of merged.sort((a, b) => a.created_at.localeCompare(b.created_at))) {
      const last = out[out.length - 1];
      if (r.trigger_kind !== "chat" && kindOf(r) === "skip") {
        if (last?.kind === "skips") last.runs.push(r); else out.push({ kind: "skips", runs: [r] });
      } else out.push({ kind: r.trigger_kind === "chat" ? "chat" : "run", run: r });
    }
    return out;
  }, [runs, chat]);
  const at = (i: ThreadItem) => (i.kind === "skips" ? i.runs[0] : i.run).created_at;
  return (
    <section aria-label="Bot runs" className="flex flex-col gap-6">
      {days === 1 && <Button variant="ghost" size="sm" className="self-center text-muted-foreground" onClick={() => void loadInbox(7)}>Load the last 7 days</Button>}
      {items.length === 0 && <p className="m-0 text-center text-[13.5px] text-muted-foreground">Nothing yet today. Ask {name} anything below, or attach a creative.</p>}
      <ol className="m-0 flex list-none flex-col gap-6 p-0">
        {items.map((i, n) => {
          const day = dayLabel(at(i));
          const sep = (n === 0 || dayLabel(at(items[n - 1])) !== day) && <li aria-hidden className="self-center text-xs font-medium text-muted-foreground">{day}</li>;
          if (i.kind === "skips") {
            const first = i.runs[0], last = i.runs[i.runs.length - 1];
            return <Fragment key={first.run_id}>{sep}<li className="self-center text-xs text-muted-foreground tabular-nums">
              {i.runs.length === 1 ? `${clock(first.created_at)} · 1 run skipped` : `${clock(first.created_at)}–${clock(last.created_at)} · ${i.runs.length} runs skipped`}: the daily run limit was reached
            </li></Fragment>;
          }
          const r = i.run;
          if (i.kind === "chat") {
            return <Fragment key={r.run_id}>{sep}<li className="flex flex-col gap-6">
              <div className="max-w-[80%] self-end rounded-3xl bg-muted px-4 py-2.5 text-[15px] leading-relaxed whitespace-pre-wrap">{r.query}</div>
              <BotSays name={name} at={r.finished_at ?? r.created_at}>
                <div className="text-[15px] leading-relaxed">
                  {live(r) ? <span className="text-muted-foreground">Thinking…</span>
                    : r.answer ? <SafeContent text={r.answer} /> : <span className="whitespace-pre-wrap">{r.error || "No answer."}</span>}
                </div>
              </BotSays>
            </li></Fragment>;
          }
          const k = kindOf(r);
          const stale = g.older.includes(r) || !!r.dismissed_at;
          return <Fragment key={r.run_id}>{sep}<li>
            <BotSays name={name} at={r.created_at}>
              <p className={cn("m-0 text-[15px] leading-relaxed", stale && "text-muted-foreground")}>
                {k === "flag" && <span className="mr-2 rounded-md bg-[var(--brand-soft)] px-1.5 py-0.5 align-middle text-[11.5px] font-medium text-[var(--brand-text)]">Needs you</span>}
                {runLine(r)}
              </p>
              <Button variant="link" className="mt-1 h-auto p-0 text-[13px] font-normal text-muted-foreground" onClick={() => onOpen(r.run_id)}
                aria-label={`Open: ${runLine(r)}`}>
                {live(r) ? "Running…" : "Open report"} · {KIND_LABEL[r.trigger_kind] ?? r.trigger_kind}
                {stale && ` · ${g.older.includes(r) ? "replaced by a later brief" : "dismissed"}`}
              </Button>
            </BotSays>
          </li></Fragment>;
        })}
      </ol>
    </section>
  );
}

/** Where today sits in its normal range for these hours: band = p10-p90, tick = p50, ring = today so far. */
export function bandScale(c: Pick<EdaCheck, "now" | "p10" | "p50" | "p90">) {
  const lo = Math.min(c.p10, c.now);
  const hi = Math.max(c.p90, c.now);
  const pad = (hi - lo) * 0.15 || Math.abs(hi) * 0.1 || 1;
  const from = lo - pad;
  const at = (v: number) => ((v - from) / (hi + pad - from)) * 100;
  return { band: [at(c.p10), at(c.p90)] as const, tick: c.p50 == null ? null : at(c.p50), marker: at(c.now) };
}

function EdaCheckRow({ c }: { c: EdaCheck }) {
  const s = bandScale(c);
  return (
    <div className="border-b py-2.5 tabular-nums">
      <div className="flex items-baseline justify-between gap-3 text-[13.5px]"><span>{c.label}</span><b className="text-[15px] font-extrabold">{fmtValue(c.now, c.unit)}</b></div>
      <div aria-hidden className="relative mx-2 mt-1.5 mb-1 h-3.5 before:absolute before:inset-x-[-8px] before:top-1.5 before:h-0.5 before:bg-border">
        <span className="absolute top-0.5 h-2.5 rounded-[3px] border border-[var(--success-line)] bg-[var(--success-soft)]" style={{ left: `${s.band[0]}%`, width: `${s.band[1] - s.band[0]}%` }} />
        {s.tick != null && <span className="absolute top-px -ml-px h-3 w-0.5 bg-muted-foreground/60" style={{ left: `${s.tick}%` }} />}
        <span className={cn("absolute top-0 -ml-[7px] size-3.5 rounded-full border-[3.5px] bg-card", c.read === "Normal" ? "border-muted-foreground" : "border-foreground")} style={{ left: `${s.marker}%` }} />
      </div>
      <div className="flex items-center justify-between gap-3">
        <small className="text-xs text-muted-foreground">normal {fmtValue(c.p10, c.unit)}–{fmtValue(c.p90, c.unit)}</small>
        <Pill tone={readOf(c.read).tone}>{readOf(c.read).word}</Pill>
      </div>
    </div>
  );
}

const NO_RANGE = ["", "-", "–", "—"];

function AnswerCheckRow({ c }: { c: AnswerCheck }) {
  const normal = NO_RANGE.includes(c.normal.trim()) ? "" : c.normal;
  return (
    <div className="border-b py-2.5 tabular-nums">
      <div className={cn("flex items-baseline justify-between gap-x-3 text-[13.5px]", c.now.length > 16 && "flex-col")}>
        <span className="min-w-0">{c.label}</span><b className={c.now.length > 16 ? "text-[13.5px] font-semibold" : "text-[15px] font-extrabold"}>{c.now}</b>
      </div>
      <div className="mt-1 flex items-center justify-between gap-3">
        <small className="text-xs text-muted-foreground">{normal ? `normal ${normal}` : "no normal range"}</small>
        {c.read && <Pill tone={readOf(c.read).tone}>{readOf(c.read).word}</Pill>}
      </div>
    </div>
  );
}

/** "₹5,000 → ₹3,000 daily budget", "now ₹7,098", or the field alone: only what the bot actually gave. */
function changeText(p: Proposal): string {
  const value = p.current != null && p.proposed != null ? `${inr(p.current)} → ${inr(p.proposed)}`
    : p.proposed != null ? inr(p.proposed) : p.current != null ? `now ${inr(p.current)}` : "";
  return [value, p.field].filter(Boolean).join(" ");
}

/** A decision's thread opens in the chat; it carries the change and its impact readings. */
function openThread(id: string) {
  useShellStore.getState().setWorkspace("conversation");
  void useConversationStore.getState().selectThread(id);
}

/** The bot's recommendations, one row each. Approve runs the change on Meta; the MCP re-checks guardrails first. */
function Recommendations({ run }: { run: BotRun }) {
  const { enabled, approver, busy, message, approveDecision, rejectDecision, matchFor } = useBotProposals();
  const needsAction = run.outcome === "action_needed" && !run.dismissed_at;
  const rows = (run.report?.proposals ?? []).map((p, index) => {
    const pending = needsAction ? matchFor(run.run_id, p) : null;
    const can = needsAction && ((!!pending && stillOpen(p)) || approvableFromReport(p));
    const label = [p.entity, p.field, p.current != null && p.proposed != null ? `${inr(p.current)} → ${inr(p.proposed)}` : p.proposed != null ? String(p.proposed) : null, pending?.change].filter(Boolean).join(" · ");
    return { p, index, pending, can, label };
  });
  if (!rows.length) return null;
  const approvable = rows.some((r) => r.can);
  return (
    <section aria-label="Recommendations" className="mt-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="m-0 text-sm font-bold">Recommendations <span className="font-normal text-muted-foreground tabular-nums">{rows.length}</span></h3>
        {approvable && (
          <div className="flex flex-wrap items-center gap-2">
            {!enabled && <span className="text-xs text-[var(--warning)]">Ad actions off (ADS_ACTIONS_ENABLED)</span>}
            <ApproverIdentity />
          </div>
        )}
      </div>
      <ol className="m-0 mt-2 list-none divide-y rounded-lg border p-0">
        {rows.map(({ p, index, pending, can, label }) => {
          const why = [p.condition && `${capital(p.condition.replace(/\.$/, ""))}.`, p.reason].filter(Boolean).join(" ");
          const change = changeText(p);
          return (
            <li key={index} className="flex flex-wrap items-start gap-x-4 gap-y-2 px-4 py-3">
              <div className="min-w-0 flex-1">
                <p className="m-0 flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
                  <b className="text-[14px] font-semibold wrap-anywhere">{p.entity}</b>
                  {change && <span className="text-[13.5px] font-semibold tabular-nums">{change}</span>}
                </p>
                {why && <p className="m-0 mt-0.5 max-w-[90ch] text-[13px] text-muted-foreground">{why}</p>}
                {p.live && p.live.state !== "open" && p.live.note && (
                  <p className={cn("m-0 mt-1 text-[13px] font-medium", p.live.state === "done" ? "text-[var(--success)]" : "text-[var(--warning)]")}>
                    {p.live.note}{p.live.checked_at ? ` (checked ${stamp(p.live.checked_at)})` : ""}
                  </p>
                )}
                {p.thread_id && (
                  <button type="button" className="mt-1 cursor-pointer border-0 bg-transparent p-0 text-[12.5px] font-medium text-[var(--brand)] underline-offset-2 hover:underline"
                    onClick={() => openThread(p.thread_id!)}>Follow-up thread</button>
                )}
              </div>
              {can && (
                <div className="flex gap-2">
                  <Button size="sm" className="pointer-coarse:h-11" aria-label={`Approve: ${p.entity}`} disabled={!approver || !enabled || busy !== null}
                    onClick={() => void approveDecision(run.run_id, index, p, label)}>Approve</Button>
                  {pending && <Button size="sm" variant="outline" className="pointer-coarse:h-11" aria-label={`Reject: ${p.entity}`} disabled={!approver || busy !== null}
                    onClick={() => void rejectDecision(run.run_id, p)}>Reject</Button>}
                </div>
              )}
            </li>
          );
        })}
      </ol>
      {message && approvable && <p role="status" className="m-0 mt-2 text-[12.5px] text-muted-foreground">{message}</p>}
      <p className="m-0 mt-2 text-xs text-muted-foreground">
        {rows.every((r) => !stillOpen(r.p)) ? "Meta already shows these, or they no longer apply; nothing to approve."
          : !approvable ? "The bot only advises; a person makes these changes in Ads Manager."
          : `Approve runs the change on Meta now, after its guardrails are re-checked.${rows.every((r) => r.can) ? "" : " The others are advice: make them in Ads Manager."}`}
      </p>
    </section>
  );
}

/** One run, read top to bottom: the verdict, what to do, the bot's own brief, then the numbers behind it. */
export function RunDetail({ run, onAsk, onBack, backLabel = "All runs" }: {
  run: BotRun; onAsk: () => void; onBack?: () => void; backLabel?: string;
}) {
  const dismiss = useBotsStore((s) => s.dismiss);
  const busy = useBotsStore((s) => s.busy);
  const r = run.report && !run.report.extract_failed ? run.report : null;
  const v = verdictOf(run);
  const { body, reason } = splitAnswer(run.answer ?? "");
  const title = r?.headline || reason || KIND_LABEL[run.trigger_kind] || v.label;
  // The brief usually opens with the headline in bold; it is already the title.
  const lead = `**${title}**`;
  const brief = body.startsWith(lead) ? body.slice(lead.length).trim() : body;
  const checks = r?.eda_checks ?? [];
  const answerChecks = r?.checks ?? [];
  const unverified = r?.unverified ?? [];
  const numbers = checks.length + answerChecks.length + (r?.a06 ? 1 : 0) + (r?.movers?.length ?? 0);
  return (
    <article className="flex w-full min-w-0 flex-col px-5 pt-4 pb-6 max-md:px-4 @3xl/detail:px-7">
      {onBack && <Button variant="ghost" className="-ml-2 mb-2 self-start pointer-coarse:h-11" onClick={onBack}><ChevronLeftIcon />{backLabel}</Button>}
      <p className="m-0 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[13px] text-muted-foreground tabular-nums">
        <Pill tone={v.tone}>{run.outcome === "action_needed" && <AlertIcon className="size-3.5" />}{v.label}</Pill>
        <span>{[KIND_LABEL[run.trigger_kind] ?? run.trigger_kind, stamp(run.created_at)].join(" · ")}</span>
      </p>
      <h2 className="m-0 mt-2 text-2xl leading-tight font-bold tracking-tight wrap-anywhere">{title}</h2>
      {reason && reason !== title && (
        <p className="m-0 mt-3 rounded-lg border border-[var(--brand-soft-line)] bg-[var(--brand-soft)] px-4 py-2.5 text-[15px]">
          <span className="font-semibold">{run.outcome === "action_needed" ? "Next step: " : "Verdict: "}</span>{reason}
        </p>
      )}
      <div className="mt-4 flex flex-wrap gap-2">
        <Button variant="outline" className="pointer-coarse:h-11" onClick={onAsk}><MessageIcon />Ask Seleric</Button>
        {run.outcome === "action_needed" && (run.dismissed_at
          ? <Button variant="ghost" className="pointer-coarse:h-11" disabled={busy} onClick={() => void dismiss(run.run_id, true)}>Bring back</Button>
          : <Button variant="ghost" className="pointer-coarse:h-11" disabled={busy} onClick={() => void dismiss(run.run_id)}><XIcon />Dismiss</Button>)}
      </div>
      <Recommendations run={run} />
      {(brief || !run.answer) && (
        <section aria-label="The bot's brief" className="mt-7">
          {run.answer && <h3 className="m-0 mb-2 text-sm font-bold">The bot's brief</h3>}
          <RunBody r={run} body={brief} />
        </section>
      )}
      {unverified.length > 0 && (
        <p className="m-0 mt-5 flex gap-2 rounded-md bg-[var(--warning-soft)] px-3 py-2 text-[12.5px] text-[var(--warning)]">
          <AlertIcon className="mt-0.5 size-4 shrink-0" />
          <span>Not checked against live data: {unverified.join("; ")}.</span>
        </p>
      )}
      {r && numbers > 0 && (
        <details className="group mt-7 border-t pt-4">
          <summary className="cursor-pointer text-sm font-bold">Numbers behind this <span className="font-normal text-muted-foreground">· checked at {stamp(run.finished_at ?? run.created_at)}</span></summary>
          {(checks.length > 0 || answerChecks.length > 0) && (
            <section aria-label="Checks" className="mt-3">
              <p className="m-0 mb-1 text-xs text-muted-foreground">Each figure against its usual range for these hours. Above or below usual is not good or bad by itself.</p>
              <div className="grid grid-cols-1 gap-x-6 @xl/detail:grid-cols-2 @4xl/detail:grid-cols-3 @4xl/detail:gap-x-8">
                {checks.map((c) => <EdaCheckRow key={c.metric} c={c} />)}
                {answerChecks.map((c) => <AnswerCheckRow key={c.label} c={c} />)}
              </div>
            </section>
          )}
          {r.a06 && <MeterTable view={r.a06} />}
          {(r.movers?.length ?? 0) > 0 && (
            <section aria-label="What moved" className="mt-7">
              <h3 className="m-0 mb-1 text-sm font-bold">What moved today</h3>
              <Table className="text-[13px] tabular-nums">
                <TableHeader><TableRow className="hover:bg-transparent">
                  <TableHead className="h-auto py-[7px] pl-0 text-xs font-semibold text-muted-foreground">Campaign</TableHead>
                  <TableHead className="h-auto py-[7px] text-right text-xs font-semibold text-muted-foreground">Today</TableHead>
                  <TableHead className="h-auto py-[7px] text-xs font-semibold text-muted-foreground @max-xl/detail:hidden">Note</TableHead>
                </TableRow></TableHeader>
                <TableBody>{r.movers!.map((m) => (
                  <TableRow key={m.entity} className="border-b hover:bg-transparent">
                    <TableCell className="py-[7px] pl-0 whitespace-normal break-words">{m.entity}</TableCell>
                    <TableCell className="py-[7px] text-right whitespace-normal">{m.figure}</TableCell>
                    <TableCell className="py-[7px] whitespace-normal text-muted-foreground @max-xl/detail:hidden">{m.note}</TableCell>
                  </TableRow>
                ))}</TableBody>
              </Table>
            </section>
          )}
        </details>
      )}
    </article>
  );
}

/** What "Ask Seleric" sends: the run and its recommendations in words, so the new chat starts with them. */
export function askPrompt(run: BotRun): string {
  const recs = (run.report?.proposals ?? []).map((p) => [p.entity, changeText(p), p.reason].filter(Boolean).join(", "));
  return `The ${run.bot_name ?? "bot"} bot reported this at ${stamp(run.created_at)}: ${runLine(run)}${recs.length ? ` Its recommendations: ${recs.join("; ")}.` : ""} Check it against live data and tell me what to do.`;
}

const urlRun = () => new URL(location.href).searchParams.get("run");
/** ?settings=<section> opens the settings page; an unknown section opens Goal. */
const urlSettings = (): SectionKey | null => {
  const v = new URL(location.href).searchParams.get("settings");
  return v === null ? null : SECTIONS.find((s) => s.key === v)?.key ?? "goal";
};
/** history.state.bots names the param a push opened, so Back can pop it instead of stacking a new entry. */
function writeUrl(name: "run" | "settings", value: string | null, push: boolean) {
  const url = new URL(location.href);
  if (value) url.searchParams.set(name, value); else url.searchParams.delete(name);
  if (url.href === location.href) return;
  if (push) history.pushState({ bots: name }, "", url); else history.replaceState(history.state, "", url);
}
const writeUrlRun = (key: string | null, push: boolean) => writeUrl("run", key, push);

/** The left rail: every bot as a conversation, its newest line under its name, a dot when today flagged something. */
function BotList({ onOpen, onNew }: { onOpen: (id: string) => void; onNew?: () => void }) {
  const bots = useBotsStore((s) => s.bots);
  const inbox = useBotsStore((s) => s.inbox);
  const selectedId = useBotsStore((s) => s.selectedId);
  return (
    <nav aria-label="Bot list" className="hidden w-[280px] shrink-0 flex-col border-r bg-muted/30 lg:flex">
      <div className="flex h-14 shrink-0 items-center justify-between px-4">
        <h2 className="m-0 text-[15px] font-semibold">Bots</h2>
        {onNew && <Button variant="ghost" size="icon" aria-label="New bot" onClick={onNew}><PlusIcon /></Button>}
      </div>
      <ul className="m-0 flex min-h-0 flex-1 list-none flex-col gap-0.5 overflow-y-auto px-2 pb-3">
        {bots.map((b) => {
          const runs = inbox.filter((r) => r.bot_id === b.bot_id); // newest first
          const flagged = countKinds(ranToday(runs)).flag > 0;
          return (
            <li key={b.bot_id}>
              <Button variant="ghost" aria-label={`Open ${b.name}`} aria-current={b.bot_id === selectedId || undefined} onClick={() => onOpen(b.bot_id)}
                className={cn("h-auto w-full justify-start gap-3 rounded-lg px-2 py-2.5 text-left font-normal whitespace-normal", b.bot_id === selectedId && "bg-accent")}>
                <span aria-hidden className={cn("grid size-9 shrink-0 place-items-center rounded-full bg-[var(--brand-soft)] text-[var(--brand-text)]", !b.enabled && "opacity-50")}><BotIcon className="size-4" /></span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[14px] font-medium">{b.name}</span>
                  <span className="block truncate text-[12.5px] text-muted-foreground">{runs[0] ? runLine(runs[0]) : b.enabled ? scheduleLine(b) : "Paused"}</span>
                </span>
                {flagged && <span role="img" aria-label="Flagged today" className="size-2 shrink-0 rounded-full bg-[var(--brand)]" />}
              </Button>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

/** The right panel: who the bot is, how today is going, and its routines with an on/off each. */
function BotProfile({ bot, runs, onSettings }: { bot: Bot; runs: BotRun[]; onSettings: () => void }) {
  const setTrigger = useBotsStore((s) => s.setTrigger);
  const to = recipients(bot);
  const label = "m-0 mb-2 text-[12.5px] font-medium text-muted-foreground";
  return (
    <aside aria-label="About this bot" className="hidden w-[320px] shrink-0 flex-col gap-6 overflow-y-auto border-l px-5 py-6 xl:flex">
      <div className="flex flex-col items-center gap-1.5 text-center">
        <span aria-hidden className="grid size-16 place-items-center rounded-full bg-[var(--brand-soft)] text-[var(--brand-text)]"><BotIcon className="size-7" /></span>
        <h2 className="m-0 mt-1 text-lg font-semibold">{bot.name}</h2>
        {bot.role && <p className="m-0 text-[13px] text-muted-foreground">{bot.role}</p>}
        <div className="mt-2 flex flex-wrap items-center justify-center gap-2"><BotActions onSettings={onSettings} /></div>
      </div>
      <section aria-label="Today">
        <h3 className={label}>Today</h3>
        <BotHealth bot={bot} runs={runs} />
        <div className={cn(card, "mt-2 px-3 pt-3 pb-3")}>
          <div className="mb-2 flex justify-between text-[12.5px] text-muted-foreground"><span>By hour</span><span className="tabular-nums">{runs.length} runs</span></div>
          <HourGrid runs={runs} />
          <KindLegend runs={runs} />
        </div>
      </section>
      <section aria-label="Routines">
        <h3 className={label}>Routines</h3>
        <ul className="m-0 flex list-none flex-col gap-2 p-0">
          {(bot.triggers ?? []).map((t) => {
            const sched = t.kind === "cron" ? cronShort(String(t.config.cron), String(t.config.timezone)) : triggerText(t);
            const name = t.config.title || sched;
            return (
              <li key={t.trigger_id} className={cn(card, "flex items-center gap-3 px-3 py-2.5")}>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[13.5px]">{name}</span>
                  {t.config.title && <span className="block truncate text-xs text-muted-foreground">{sched}</span>}
                </span>
                <Switch checked={t.enabled} onCheckedChange={(v) => void setTrigger(t.trigger_id, v)} aria-label={`${name}: on`} />
              </li>
            );
          })}
          {!bot.triggers?.length && <li className="text-[13px] text-muted-foreground">No routines. It runs on Run now and chat.</li>}
        </ul>
      </section>
      <section aria-label="Sends to">
        <h3 className={label}>Sends to</h3>
        <p className="m-0 text-[13px]" title={to.join(", ")}>{to.length ? `Email to ${to.length} ${to.length === 1 ? "person" : "people"}` : "In the app"}</p>
      </section>
    </aside>
  );
}

/** Monitoring's Bots tab: pick a bot, read its runs, change its settings. Decisions themselves wait on Today. */
export function BotsPanel() {
  const loadList = useBotsStore((s) => s.loadList);
  const loadInbox = useBotsStore((s) => s.loadInbox);
  const refresh = useBotsStore((s) => s.refresh);
  const bot = useBotsStore((s) => s.bot);
  const inbox = useBotsStore((s) => s.inbox);
  const error = useBotsStore((s) => s.error);
  const selectedId = useBotsStore((s) => s.selectedId);
  const select = useBotsStore((s) => s.select);
  const [sel, setSel] = useState<string | null>(urlRun);
  const [settings, setSettings] = useState<SectionKey | null>(urlSettings);
  const bots = useBotsStore((s) => s.bots);
  const chat = useBotsStore((s) => s.chat);
  const [creating, setCreating] = useState(false);
  const feed = useRef<HTMLDivElement>(null);

  useEffect(() => {
    void loadList(false);
    void loadInbox();
    const id = window.setInterval(() => { if (!document.hidden) { void refresh(); void loadList(false); void loadInbox(); } }, POLL_MS);
    const pop = () => {
      setSel(urlRun()); setSettings(urlSettings());
      // Back / Forward between the cards and a bot: the open bot follows ?bot= (a ?run= link picks its own bot below).
      const bot = new URL(location.href).searchParams.get("bot");
      if (!urlRun() && bot !== useBotsStore.getState().selectedId) void useBotsStore.getState().select(bot);
    };
    window.addEventListener("popstate", pop);
    return () => { window.clearInterval(id); window.removeEventListener("popstate", pop); };
  }, [loadList, loadInbox, refresh]);

  const mine = useBotRuns();
  // Older links name a proposal as run_id:n; the run is what opens.
  const selRun = sel?.split(":")[0];
  const item = mine.find((r) => r.run_id === selRun);

  // A link to another bot's run (?run=) opens that bot.
  const linked = selRun ? inbox.find((r) => r.run_id === selRun)?.bot_id : undefined;
  useEffect(() => { if (linked && linked !== useBotsStore.getState().selectedId) void select(linked); }, [linked, select]);
  const openBot = (id: string) => {
    setSel(null);
    const url = new URL(location.href);
    url.searchParams.set("bot", id); url.searchParams.delete("run");
    history.pushState({ bots: "bot" }, "", url); // a new entry, so Back returns to the cards
    void select(id);
  };

  const open = (runId: string) => { setSel(runId); writeUrlRun(runId, true); };
  const back = () => { if (history.state?.bots === "run") history.back(); else { setSel(null); writeUrlRun(null, false); } };
  const openSettings = (s: SectionKey) => { writeUrl("settings", s, settings === null); setSettings(s); };
  const closeSettings = () => { if (history.state?.bots === "settings") history.back(); else { writeUrl("settings", null, false); setSettings(null); } };
  const toOverview = () => { setSel(null); writeUrlRun(null, false); void select(null); };

  const listed = bots.find((b) => b.bot_id === selectedId);
  const full = bot && { ...bot, next_run_at: bot.next_run_at ?? listed?.next_run_at ?? null };
  const today = ranToday(mine);
  const name = bot?.name ?? listed?.name ?? "Bot";
  const thread = !!selectedId && !item;
  // A new run or chat turn lands at the bottom, like a message.
  useEffect(() => { if (thread && feed.current) feed.current.scrollTop = feed.current.scrollHeight; }, [thread, selectedId, mine.length, chat.length]);

  const scroll = (body: ReactNode) => <div className="min-h-0 flex-1 overflow-y-auto px-5 py-6 md:px-8"><div className="mx-auto w-full max-w-[1100px]">{body}</div></div>;
  let center: ReactNode;
  if (!selectedId && !selRun) {
    center = scroll(<BotsOverview onOpen={openBot} onSettings={(id) => { void select(id); openSettings("goal"); }} />);
  } else if (item) {
    center = scroll(<>
      <PageHeader title={runLine(item)} crumb={{ label: name, onClick: back }}
        sub={`${stamp(item.created_at)} · ${KIND_LABEL[item.trigger_kind] ?? item.trigger_kind}`} />
      <section aria-label="Run" className={cn(card, "@container/detail min-w-0 overflow-hidden")}>
        {selectedId && <PendingChanges botId={selectedId} />}
        <RunDetail key={item.run_id} run={item} onAsk={() => void askSeleric(`${item.bot_name ?? "Bot"} · ${runLine(item)}`, askPrompt(item))} />
      </section>
    </>);
  } else {
    center = <>
      <header className="flex h-14 shrink-0 items-center gap-2 border-b px-4">
        <Button variant="ghost" size="sm" className="text-muted-foreground" onClick={toOverview}><ChevronLeftIcon />Bots</Button>
        <h1 className="m-0 min-w-0 truncate text-[15px] font-semibold">{name}</h1>
        {full && <span className="min-w-0 truncate text-[12.5px] text-muted-foreground max-md:hidden">{scheduleLine(full)}</span>}
        <div className="ml-auto flex shrink-0 items-center gap-2 xl:hidden"><BotActions onSettings={() => openSettings("goal")} /></div>
      </header>
      <div ref={feed} className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex w-full max-w-[720px] flex-col gap-6 px-5 py-8">
          {selectedId && <div className={cn(card, "overflow-hidden empty:hidden")}><PendingChanges botId={selectedId} /></div>}
          <BotThread name={name} onOpen={open} />
        </div>
      </div>
      {selectedId && <div className="shrink-0"><div className="mx-auto w-full max-w-[720px] px-5 pt-1 pb-4"><ChatComposer botId={selectedId} name={name} /></div></div>}
    </>;
  }
  return (
    <div className="flex h-full min-h-0 bg-background text-foreground tabular-nums">
      <BotList onOpen={openBot} onNew={() => setCreating(true)} />
      <div className="flex min-w-0 flex-1 flex-col">
        {error && selectedId && <p role="alert" className="m-0 shrink-0 bg-[var(--danger-soft)] px-4 py-2 text-sm text-destructive">{error}</p>}
        <BotProposalsProvider botId={selectedId}>{center}</BotProposalsProvider>
      </div>
      {thread && full && <BotProfile bot={full} runs={today} onSettings={() => openSettings("goal")} />}
      {bot && settings && (
        <Dialog open onOpenChange={(next) => { if (!next) closeSettings(); }}>
          <DialogContent className="flex max-h-[min(88vh,920px)] flex-col gap-4 overflow-hidden sm:max-w-6xl">
            <DialogHeader className="shrink-0 pr-8">
              <DialogTitle className="font-serif text-2xl leading-tight font-normal tracking-tight">Settings</DialogTitle>
              <DialogDescription>{bot.name} · changes apply from its next run</DialogDescription>
            </DialogHeader>
            <div className="min-h-0 flex-1 overflow-y-auto">
              <BotSettingsPage bot={bot} section={settings} onSection={openSettings}
                onDeleted={() => { writeUrl("settings", null, false); setSettings(null); }} />
            </div>
          </DialogContent>
        </Dialog>
      )}
      <NewBotDialog open={creating} onOpenChange={setCreating} />
    </div>
  );
}
