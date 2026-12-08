import { create } from "zustand";
import { ApiError } from "../api/http";
import { botsApi, type Bot, type BotActivity, type BotChanges, type BotRun, type BotSkill, type BotTemplate, type Proposal, type TriggerKind, type BotTrigger } from "../api/bots";

/** Bot runs take tens of seconds; polling every 10 s while a bot is open shows a run finishing promptly. */
export const POLL_MS = 10_000;

interface BotsStore {
  bots: Bot[];
  templates: BotTemplate[];
  readTools: string[];
  selectedId: string | null;
  bot: Bot | null;
  runs: BotRun[];
  chat: BotRun[];
  activity: BotActivity[];
  /** D-253: every bot's runs today, newest first (the inbox and the Bots nav badge). */
  inbox: BotRun[];
  /** How many local days the inbox covers: 1 = today, the page can widen it. */
  inboxDays: number;
  error: string | null;
  busy: boolean;
  /** A webhook's secret from the reply that created it; shown once, cleared when another bot opens. */
  newSecret: { triggerId: string; secret: string } | null;
  /** pickFirst=false (the Bots overview) opens a bot only when the URL names one. */
  loadList: (pickFirst?: boolean) => Promise<void>;
  loadInbox: (days?: number) => Promise<void>;
  dismiss: (runId: string, undo?: boolean) => Promise<void>;
  select: (id: string | null) => Promise<void>;
  refresh: () => Promise<void>;
  create: (template: string, opts?: { name?: string; role?: string; instructions?: string }) => Promise<boolean>;
  remove: (id: string) => Promise<void>;
  save: (changes: BotChanges) => Promise<boolean>;
  addTrigger: (kind: TriggerKind, config: BotTrigger["config"]) => Promise<boolean>;
  setTrigger: (triggerId: string, enabled: boolean) => Promise<void>;
  editTrigger: (triggerId: string, config: BotTrigger["config"]) => Promise<boolean>;
  deleteTrigger: (triggerId: string) => Promise<void>;
  runNow: (message?: string) => Promise<void>;
  runTrigger: (triggerId: string) => Promise<void>;
  ask: (message: string) => Promise<void>;
  saveSkill: (skill: Pick<BotSkill, "name" | "body" | "enabled"> & { skill_id?: string }) => Promise<boolean>;
  deleteSkill: (skillId: string) => Promise<void>;
  addLibrarySkill: (key: string) => Promise<void>;
  resetSkill: (skillId: string) => Promise<void>;
}

/** The open bot lives in ?bot= so a reload or a shared link opens the same one. */
const urlBot = () => new URL(location.href).searchParams.get("bot");
function writeUrlBot(id: string | null) {
  const url = new URL(location.href);
  if (id) url.searchParams.set("bot", id); else url.searchParams.delete("bot");
  if (url.href !== location.href) history.replaceState(history.state, "", url);
}

const message = (e: unknown) => (e instanceof ApiError || e instanceof Error ? e.message : String(e));

export const useBotsStore = create<BotsStore>((set, get) => {
  /** Run an action; on failure keep the message for the page and report false. */
  async function attempt(fn: () => Promise<unknown>): Promise<boolean> {
    set({ busy: true, error: null });
    try {
      await fn();
      return true;
    } catch (e) {
      set({ error: message(e) });
      return false;
    } finally {
      set({ busy: false });
    }
  }

  return {
    bots: [], templates: [], readTools: [], selectedId: null, bot: null, runs: [], chat: [], activity: [], inbox: [], inboxDays: 1,
    error: null, busy: false, newSecret: null,

    loadList: async (pickFirst = true) => {
      try {
        const [{ bots: listed }, t] = await Promise.all([botsApi.list(), get().templates.length ? null : botsApi.templates()]);
        // The list leaves out triggers, skills and run tools; the Bots and Launch pages read them, so merge each bot's own.
        // shortcut: one request per bot on every poll; fine for a handful of bots, add them to the list endpoint past that.
        const bots = await Promise.all(listed.map(async (b) => ({ ...b, ...(await botsApi.get(b.bot_id).catch(() => ({}))) })));
        set({ bots, ...(t ? { templates: t.templates, readTools: t.read_tools } : {}) });
        const current = get().selectedId;
        // First open, or the open bot was deleted (here or elsewhere): open the one in the URL, else the first.
        const want = urlBot();
        if (current ? !bots.some((b) => b.bot_id === current) : bots.length && (pickFirst || want)) {
          await get().select((bots.find((b) => b.bot_id === (current ?? want)) ?? bots[0])?.bot_id ?? null);
        }
      } catch (e) { set({ error: message(e) }); }
    },

    loadInbox: async (days = get().inboxDays) => {
      try { set({ inbox: (await botsApi.inbox(days)).runs, inboxDays: days }); } catch (e) { set({ error: message(e) }); }
    },

    dismiss: async (runId, undo = false) => {
      if (await attempt(() => botsApi.dismiss(runId, undo))) await get().loadInbox();
    },

    select: async (id) => {
      set({ selectedId: id, bot: null, runs: [], chat: [], activity: [], error: null, newSecret: null });
      writeUrlBot(id);
      if (id) await get().refresh();
    },

    refresh: async () => {
      const id = get().selectedId;
      if (!id) return;
      try {
        const [bot, { runs }, { runs: chat }, { activity }] = await Promise.all([
          botsApi.get(id), botsApi.runs(id), botsApi.runs(id, "chat"), botsApi.activity(id)]);
        if (get().selectedId !== id) return; // the user moved to another bot while this loaded
        set({ bot, runs, chat: [...chat].reverse(), activity });
      } catch (e) { set({ error: message(e) }); }
    },

    create: async (template, opts) => {
      let created: Bot | null = null;
      const ok = await attempt(async () => { created = await botsApi.create(template, opts); });
      if (ok) {
        await get().loadList();
        await get().select((created as Bot | null)?.bot_id ?? null);
      }
      return ok;
    },

    remove: async (id) => {
      const { bots, selectedId } = get();
      if (!(await attempt(() => botsApi.remove(id)))) return;
      const rest = bots.filter((b) => b.bot_id !== id);
      set({ bots: rest });
      if (selectedId === id) {
        const at = bots.findIndex((b) => b.bot_id === id);
        await get().select(rest[Math.min(at, rest.length - 1)]?.bot_id ?? null); // the neighbour below, else above
      }
    },

    save: async (changes) => {
      const bot = get().bot;
      if (!bot) return false;
      const ok = await attempt(async () => { set({ bot: await botsApi.update(bot.bot_id, bot.version, changes) }); });
      if (ok) void get().loadList();
      else if (get().error?.includes("changed since")) void get().refresh(); // 409: reload so the next save carries the new version
      return ok;
    },

    addTrigger: async (kind, config) => {
      const id = get().selectedId;
      const ok = !!id && await attempt(async () => {
        const t = await botsApi.addTrigger(id, kind, config);
        if (t.secret) set({ newSecret: { triggerId: t.trigger_id, secret: t.secret } });
      });
      if (ok) await get().refresh();
      return ok;
    },

    setTrigger: async (triggerId, enabled) => {
      const id = get().selectedId;
      if (id && await attempt(() => botsApi.setTrigger(id, triggerId, enabled))) await get().refresh();
    },

    editTrigger: async (triggerId, config) => {
      const id = get().selectedId;
      const ok = !!id && await attempt(() => botsApi.editTrigger(id, triggerId, config));
      if (ok) await get().refresh();
      return ok;
    },

    deleteTrigger: async (triggerId) => {
      const id = get().selectedId;
      if (id && await attempt(() => botsApi.deleteTrigger(id, triggerId))) await get().refresh();
    },

    runNow: async (text = "") => {
      const id = get().selectedId;
      if (id && await attempt(() => botsApi.run(id, "manual", text))) await Promise.all([get().refresh(), get().loadInbox()]);
    },

    runTrigger: async (triggerId) => {
      const id = get().selectedId;
      if (id && await attempt(() => botsApi.runTrigger(id, triggerId))) await Promise.all([get().refresh(), get().loadInbox()]);
    },

    ask: async (text) => {
      const id = get().selectedId;
      if (id && text.trim() && await attempt(() => botsApi.run(id, "chat", text.trim()))) await get().refresh();
    },

    saveSkill: async (skill) => {
      const id = get().selectedId;
      const ok = !!id && await attempt(() => botsApi.saveSkill(id, skill));
      if (ok) await get().refresh();
      return ok;
    },

    deleteSkill: async (skillId) => {
      const id = get().selectedId;
      if (id && await attempt(() => botsApi.deleteSkill(id, skillId))) await get().refresh();
    },

    addLibrarySkill: async (key) => {
      const id = get().selectedId;
      if (id && await attempt(() => botsApi.addLibrarySkill(id, key))) await get().refresh();
    },

    resetSkill: async (skillId) => {
      const id = get().selectedId;
      if (id && await attempt(() => botsApi.resetSkill(id, skillId))) await get().refresh();
    },
  };
});

/** The bot's inbox for one screen. Skipped runs (nothing to say) are counted, not listed.
 * A scheduled brief replaces the ones before it from the same schedule, so only the newest can still ask for a decision;
 * older undismissed ones are kept apart. Alert, campaign-edit and manual runs each stand on their own. */
export function inboxGroups(runs: BotRun[]) {
  const shown = runs.filter((r) => r.outcome !== "skipped");
  const decide: BotRun[] = [];
  const older: BotRun[] = [];
  const briefed = new Set<string>();
  for (const r of shown) { // runs arrive newest first
    const open = r.outcome === "action_needed" && !r.dismissed_at;
    if (r.trigger_kind !== "cron") { if (open) decide.push(r); continue; }
    if (!r.outcome) continue; // still running: the last finished brief stands until this one lands
    // The newest finished brief of a schedule replaces the older ones, whatever it concluded.
    const key = `${r.bot_id} ${r.trigger_id ?? ""}`;
    const newest = !briefed.has(key);
    briefed.add(key);
    if (open) (newest ? decide : older).push(r);
  }
  return {
    decide, older,
    dismissed: shown.filter((r) => r.outcome === "action_needed" && r.dismissed_at),
    calm: shown.filter((r) => r.outcome !== "action_needed"),
    shown, skipped: runs.length - shown.length,
  };
}

/** Proposals the approval flow can run on Meta from the report alone: a budget with a new value, or a status flip.
 * A filed request matching the run (useBotProposals.matchFor) makes any proposal approvable on top of these. */
/** Still applies on Meta: not yet done, not overtaken by a later change, and the campaign still delivers. */
export const stillOpen = (p: Proposal) => !p.live || p.live.state === "open";

export function approvableFromReport(p: Proposal): boolean {
  const field = (p.field || "").trim().toLowerCase();
  return stillOpen(p) && ((["daily budget", "lifetime budget"].includes(field) && p.proposed != null) || field === "status");
}
