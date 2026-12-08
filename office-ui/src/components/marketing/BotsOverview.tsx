import { useState } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "cn";
import { useBotsStore } from "../../stores/bots";
import { KIND_LABEL, NewBotDialog, runLine, stamp } from "../bots/BotsWorkspace";
import { BotIcon, InfoIcon, PlusIcon } from "../icons";
import { BotHealth, card, countKinds, HourGrid, KindLegend, PageHeader, ranToday, recipients, runBotNow, scheduleLine } from "./parts";

/** D-278 Bots: every bot on one page, each saying what starts it, whether it is doing its job today and what it found. */
export function BotsOverview({ onOpen, onSettings }: { onOpen: (botId: string) => void; onSettings: (botId: string) => void }) {
  const bots = useBotsStore((s) => s.bots);
  const inbox = useBotsStore((s) => s.inbox);
  const error = useBotsStore((s) => s.error);
  const templates = useBotsStore((s) => s.templates);
  const busy = useBotsStore((s) => s.busy);
  const [creating, setCreating] = useState(false);
  const [notice, setNotice] = useState<Record<string, string>>({});
  const runNow = async (id: string) => {
    setNotice((n) => ({ ...n, [id]: "Starting…" }));
    const err = await runBotNow(id);
    setNotice((n) => ({ ...n, [id]: err ?? "Run started. It appears under Open runs." }));
  };
  return (
    <div>
      <PageHeader title="Bots" sub="What each bot watches, when it runs, and what it found today"
        actions={templates.length > 0 && <Button variant="outline" disabled={busy} onClick={() => setCreating(true)}><PlusIcon />New bot</Button>} />
      {error && <p role="alert" className="m-0 mb-4 rounded-md bg-[var(--danger-soft)] px-4 py-2 text-sm text-destructive">{error}</p>}
      {bots.length === 0 && <p className="text-sm text-muted-foreground">No bots yet. Create one with New bot.</p>}
      <div className="grid items-start gap-5 lg:grid-cols-2">
        {bots.map((b) => {
          const runs = ranToday(inbox.filter((r) => r.bot_id === b.bot_id));
          const last = runs.find((r) => r.outcome && r.outcome !== "skipped"); // newest first
          const flagged = countKinds(runs).flag;
          const to = recipients(b);
          return (
            <article key={b.bot_id} aria-label={b.name} className={cn(card, "flex flex-col")}>
              <div className="flex flex-col gap-4 p-[22px] max-md:p-4">
                <header className="flex items-start gap-3">
                  <span aria-hidden className="grid size-9 shrink-0 place-items-center rounded-lg bg-[var(--brand-soft)] text-[var(--brand-text)]"><BotIcon className="size-4" /></span>
                  <div className="min-w-0 flex-1">
                    <h2 className="m-0 text-[16px] font-semibold">{b.name}</h2>
                    <p className="m-0 mt-0.5 text-[12.5px] text-muted-foreground">{scheduleLine(b)}</p>
                  </div>
                  <span className={cn("inline-flex items-center gap-1.5 text-[12.5px] font-medium", b.enabled ? "text-[var(--success)]" : "text-muted-foreground")}>
                    <span aria-hidden className={cn("size-1.5 rounded-full", b.enabled ? "bg-[var(--success)]" : "bg-muted-foreground/50")} />{b.enabled ? "On" : "Paused"}
                  </span>
                </header>
                <BotHealth bot={b} runs={runs} />
                <div className="rounded-lg border bg-muted/20 px-4 pt-3 pb-3.5">
                  <div className="mb-2 flex justify-between text-[12.5px] text-muted-foreground"><span>Today by hour</span><span className="tabular-nums">{runs.length} runs</span></div>
                  <HourGrid runs={runs} />
                  <KindLegend runs={runs} />
                </div>
                {last && (
                  <div className="border-l-2 pl-3.5">
                    <p className="m-0 text-xs text-muted-foreground tabular-nums">Latest finding · {stamp(last.created_at)} · {KIND_LABEL[last.trigger_kind] ?? last.trigger_kind}</p>
                    <p className="m-0 mt-0.5 text-[14px]">{runLine(last)}</p>
                  </div>
                )}
                <dl className="m-0 grid grid-cols-[88px_minmax(0,1fr)] gap-x-3 gap-y-1.5 text-[13px]">
                  {b.role && <><dt className="text-muted-foreground">Watches</dt><dd className="m-0">{b.role}</dd></>}
                  <dt className="text-muted-foreground">Sends to</dt>
                  <dd className="m-0" title={to.join(", ")}>{to.length ? `Email to ${to.length} ${to.length === 1 ? "person" : "people"}` : "In the app"}</dd>
                </dl>
                {notice[b.bot_id] && <p role="status" className="m-0 text-[12.5px] text-muted-foreground">{notice[b.bot_id]}</p>}
              </div>
              <footer className="mt-auto flex items-center gap-2 border-t px-[22px] py-3 max-md:px-4">
                <Button variant="outline" size="sm" onClick={() => onOpen(b.bot_id)} aria-label={`Open ${b.name}`}>
                  Open runs{flagged > 0 && <span className="rounded bg-[var(--brand-soft)] px-1.5 text-[11.5px] text-[var(--brand-text)] tabular-nums">{flagged} flagged</span>}
                </Button>
                <Button variant="ghost" size="sm" className="text-muted-foreground" onClick={() => onSettings(b.bot_id)}>Settings</Button>
                <Button variant="ghost" size="sm" className="ml-auto" disabled={!b.enabled} onClick={() => void runNow(b.bot_id)}>Run now</Button>
              </footer>
            </article>
          );
        })}
      </div>
      <p className="m-0 mt-4 flex max-w-[80ch] gap-2 text-[12.5px] text-muted-foreground">
        <InfoIcon className="mt-0.5 size-4 shrink-0" />
        <span>Flagged runs that propose a change go to Today › Decide; they are not listed twice. Skipped runs did not happen because the bot hit its daily limit.</span>
      </p>
      {templates.length > 0 && <NewBotDialog open={creating} onOpenChange={setCreating} templates={templates} />}
    </div>
  );
}
