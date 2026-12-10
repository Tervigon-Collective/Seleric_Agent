import { create } from "zustand";
import { botsApi, type AdChangeRequest, type Ledger, type LedgerDecision, type LiveCampaign } from "../api/bots";
import { useBotsStore } from "./bots";

/** D-278: the decision ledger behind Decide, Did it work and every campaign's history. Polled with Monitoring. */
interface LedgerStore {
  ledger: Ledger | null;
  /** Changes filed for approval per bot (chat, uploads, the launch form): they wait on Decide beside the ledger's. */
  filed: Record<string, AdChangeRequest[]>;
  /** Who may approve each bot's changes, and whether ad actions are on (same reply as filed). */
  access: Record<string, { approvers: string[]; enabled: boolean }>;
  error: string | null;
  load: () => Promise<void>;
}

export const LEDGER_DAYS = 7;

export const useLedgerStore = create<LedgerStore>((set) => ({
  ledger: null,
  filed: {},
  access: {},
  error: null,
  load: async () => {
    try {
      const known = useBotsStore.getState().bots;
      const [ledger, ids] = await Promise.all([botsApi.decisions(LEDGER_DAYS),
        known.length ? known.map((b) => b.bot_id) : botsApi.list().then((r) => r.bots.map((b) => b.bot_id))]);
      const replies = await Promise.all(ids.map(async (id) => [id, await botsApi.proposals(id).catch(() => null)] as const));
      const filed = Object.fromEntries(replies.map(([id, r]) => [id, r?.proposals ?? ([] as AdChangeRequest[])]));
      const access = Object.fromEntries(replies.filter(([, r]) => r).map(([id, r]) => [id, { approvers: r!.approvers, enabled: r!.enabled }]));
      set({ ledger, filed, access, error: null });
    } catch (e) { set({ error: e instanceof Error ? e.message : String(e) }); }
  },
}));

/** Letters and digits only: how campaign names from alerts, briefs and Meta are matched. */
export const squash = (s: string) => [...s.toLowerCase()].filter((c) => (c >= "a" && c <= "z") || (c >= "0" && c <= "9")).join("");

/** True when the campaign can spend: prefer D-274 ``delivering``; fall back to ACTIVE only when delivering is unknown. */
export function isDelivering(c: Pick<LiveCampaign, "status" | "delivering"> | null | undefined): boolean {
  if (!c) return false;
  if (c.delivering === false) return false;
  if (c.delivering === true) return true;
  return c.status === "ACTIVE";
}

/** A change the named approver can run on Meta from here: open, from a run Seleric can still approve, a budget or status. */
export function approvable(d: LedgerDecision): boolean {
  if (d.state !== "recommended" || !d.source) return false;
  if (d.live && d.live.state !== "open") return false;
  const field = (d.source.proposal.field || "").trim().toLowerCase();
  return (field.includes("budget") && d.source.proposal.proposed != null) || field === "status";
}

/** D-280 Did it work: real changes made in the last 4 days (budget moves, launches, campaign pauses), the newest per
 * campaign, newest first. Ads switching off/on stay on the campaign's timeline only; older changes too. */
export function takenChanges(l: Ledger | null, now = Date.now()): LedgerDecision[] {
  const newest = new Map<string, LedgerDecision>();
  for (const d of l?.decisions ?? []) {
    if (d.state !== "taken" || !d.taken_at || now - Date.parse(d.taken_at) >= 96 * 3600e3 || d.events.some((e) => e.delivery)) continue;
    const had = newest.get(d.campaign_key);
    if (!had || had.taken_at! < d.taken_at) newest.set(d.campaign_key, d);
  }
  return [...newest.values()].sort((a, b) => b.taken_at!.localeCompare(a.taken_at!));
}

export function campaignByName(l: Ledger | null): Map<string, LiveCampaign> {
  return new Map((l?.campaigns ?? []).map((c) => [squash(c.name), c]));
}

/** The ledger writes **bold** lead words; the pages show the text plain with the lead split off. */
export function splitLead(text: string): { lead: string; rest: string } {
  const end = text.startsWith("**") ? text.indexOf("**", 2) : -1;
  if (end < 0) return { lead: "", rest: text };
  let rest = text.slice(end + 2);
  if (rest.startsWith(":")) rest = rest.slice(1);
  return { lead: text.slice(2, end), rest: rest.trim() };
}
