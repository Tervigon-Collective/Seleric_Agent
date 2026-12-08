import { Button } from "@/components/ui/button";
import { cn } from "cn";
import { useBotsStore } from "../../stores/bots";
import { runLine, stamp } from "../bots/BotsWorkspace";
import { BotHealth, card, HourGrid, KindLegend, PageHeader, ranToday } from "./parts";

/** D-278 Bots: every bot on one page, each saying whether it is doing its job today and what it last said. */
export function BotsOverview({ onOpen }: { onOpen: (botId: string) => void }) {
  const bots = useBotsStore((s) => s.bots);
  const inbox = useBotsStore((s) => s.inbox);
  const error = useBotsStore((s) => s.error);
  return (
    <div>
      <PageHeader title="Bots" sub="What each bot did today, hour by hour. Open one for its runs and settings." />
      {error && <p role="alert" className="m-0 mb-4 rounded-md bg-[var(--danger-soft)] px-4 py-2 text-sm text-destructive">{error}</p>}
      {bots.length === 0 && <p className="text-sm text-muted-foreground">No bots yet.</p>}
      <div className="grid gap-4 lg:grid-cols-2">
        {bots.map((b) => {
          const runs = ranToday(inbox.filter((r) => r.bot_id === b.bot_id));
          const last = runs.find((r) => r.outcome && r.outcome !== "skipped"); // newest first
          return (
            <article key={b.bot_id} className={cn(card, "flex flex-col p-5")}>
              <header className="mb-4 flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <h2 className="m-0 text-[16px] font-semibold">{b.name}</h2>
                  {b.role && <p className="m-0 mt-0.5 line-clamp-1 text-[13px] text-muted-foreground">{b.role}</p>}
                </div>
                <Button size="sm" variant="outline" onClick={() => onOpen(b.bot_id)} aria-label={`Open ${b.name}`}>Open</Button>
              </header>
              <BotHealth bot={b} runs={runs} className="mb-4" />
              <HourGrid runs={runs} />
              <KindLegend runs={runs} />
              {last && (
                <p className="m-0 mt-4 border-t pt-3 text-[13px]">
                  <span className="text-muted-foreground tabular-nums">Last said {stamp(last.created_at)}: </span>{runLine(last)}
                </p>
              )}
            </article>
          );
        })}
      </div>
    </div>
  );
}
