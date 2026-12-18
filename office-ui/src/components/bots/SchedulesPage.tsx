/** Every bot's schedules on one page (like ChatGPT Tasks): what runs when, for whom, and a switch. Editing stays on the
 * bot's own Schedules settings, which this page links into. */
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty";
import { Switch } from "@/components/ui/switch";
import { botsApi, type Bot, type BotTrigger } from "../../api/bots";
import { ApiError } from "../../api/http";
import { useBotsStore } from "../../stores/bots";
import { useShellStore } from "../../stores/shell";
import { ClockIcon, PencilIcon, PlayIcon } from "../icons";
import { PageHeader } from "../marketing/parts";
import { triggerText, when } from "./BotSettingsPage";

interface Row { bot: Bot; t: BotTrigger }

const live = (r: Row) => r.t.enabled && r.bot.enabled;

/** Cron triggers of every bot, soonest first; paused ones after. */
export function scheduleRows(bots: Bot[]): Row[] {
  const rows = bots.flatMap((bot) => (bot.triggers ?? []).filter((t) => t.kind === "cron").map((t) => ({ bot, t })));
  const at = (r: Row) => (live(r) && r.t.next_run_at ? Date.parse(r.t.next_run_at) : Infinity);
  return rows.sort((a, b) => at(a) - at(b));
}

/** Open the bot's Schedules settings; Back returns here. The URL is written before the page switch: BotsPanel reads it on mount. */
function editOnBot(botId: string) {
  const url = new URL(location.href);
  url.searchParams.set("ops", "bots"); url.searchParams.set("bot", botId); url.searchParams.set("settings", "schedules");
  history.pushState({ bots: "settings" }, "", url);
  void useBotsStore.getState().select(botId);
  useShellStore.getState().openOps("bots");
}

export function SchedulesPage() {
  const bots = useBotsStore((s) => s.bots);
  const loadList = useBotsStore((s) => s.loadList);
  const loadError = useBotsStore((s) => s.error);
  const [loaded, setLoaded] = useState(bots.length > 0);
  const [pending, setPending] = useState<string | null>(null);
  const [actError, setError] = useState<string | null>(null);
  // A failed list load leaves bots empty; say why instead of "No schedules yet".
  const error = actError ?? (bots.length ? null : loadError);
  // pickFirst=false: listing must not select a bot (that writes ?bot= onto this page).
  useEffect(() => { void loadList(false).finally(() => setLoaded(true)); }, [loadList]);

  const act = async (id: string, fn: () => Promise<unknown>) => {
    setPending(id); setError(null);
    try { await fn(); await loadList(false); } catch (e) { setError(e instanceof ApiError || e instanceof Error ? e.message : String(e)); } finally { setPending(null); }
  };

  const rows = scheduleRows(bots);
  const active = rows.filter(live);
  const paused = rows.filter((r) => !live(r));

  const item = ({ bot, t }: Row) => {
    const busy = pending === t.trigger_id;
    const to = (t.config.email ?? []).join(", ") || (bot.notify?.email ?? []).join(", ") || "nobody yet";
    return (
      <li key={t.trigger_id} className="flex items-start gap-3 rounded-xl border bg-card px-4 py-3">
        <Switch checked={t.enabled} disabled={busy} className="mt-1"
          aria-label={`${t.config.title || "Schedule"} on`}
          onCheckedChange={(v) => void act(t.trigger_id, () => botsApi.setTrigger(bot.bot_id, t.trigger_id, v))} />
        <div className="min-w-0 flex-1 text-sm">
          <p className="m-0 font-medium">{t.config.title || (t.config.task ? "Scheduled task" : "Check (does its goal)")}</p>
          <p className="m-0 text-muted-foreground">{triggerText(t)}</p>
          {t.config.task && <p className="m-0 mt-1 line-clamp-2 max-w-[75ch]">{t.config.task}</p>}
          <p className="m-0 mt-1 text-xs text-muted-foreground">
            {bot.name}{!bot.enabled && " (paused)"} · {live({ bot, t }) ? `Next: ${when(t.next_run_at)}` : "Paused"}
            {t.last_fired_at && ` · Last: ${when(t.last_fired_at)}`} · Emails {to}
          </p>
        </div>
        <Button variant="ghost" size="sm" disabled={busy || !bot.enabled} aria-busy={busy || undefined}
          title={bot.enabled ? "Run this schedule once now" : "Turn the bot on to run"}
          onClick={() => void act(t.trigger_id, () => botsApi.runTrigger(bot.bot_id, t.trigger_id))}>
          <PlayIcon />Run now
        </Button>
        <Button variant="ghost" size="sm" onClick={() => editOnBot(bot.bot_id)}><PencilIcon />Edit</Button>
      </li>
    );
  };

  const section = (title: string, list: Row[]) => list.length > 0 && (
    <section className="flex flex-col gap-2" aria-label={title}>
      <h2 className="m-0 text-xs font-medium text-muted-foreground">{title} · {list.length}</h2>
      <ul className="m-0 flex list-none flex-col gap-2 p-0">{list.map(item)}</ul>
    </section>
  );

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Schedules" sub="Every scheduled report and check across your bots" />
      {error && <p role="alert" className="m-0 rounded-md bg-[var(--danger-soft)] px-4 py-2 text-sm text-destructive">{error}</p>}
      {loaded && !rows.length && !error ? (
        <Empty className="border">
          <EmptyHeader>
            <EmptyMedia variant="icon"><ClockIcon /></EmptyMedia>
            <EmptyTitle>No schedules yet</EmptyTitle>
            <EmptyDescription>Open a bot, then Settings → Schedules → Add schedule.</EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : (
        <>{section("Active", active)}{section("Paused", paused)}</>
      )}
    </div>
  );
}
