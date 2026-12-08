import { create } from "zustand";
import { botsApi, type Ledger, type LedgerDecision, type LiveCampaign } from "../api/bots";

/** D-278: the decision ledger behind Decide, Did it work and every campaign's history. Polled with Monitoring. */
interface LedgerStore {
  ledger: Ledger | null;
  error: string | null;
  load: () => Promise<void>;
}

export const LEDGER_DAYS = 7;

export const useLedgerStore = create<LedgerStore>((set) => ({
  ledger: null,
  error: null,
  load: async () => {
    try { set({ ledger: await botsApi.decisions(LEDGER_DAYS), error: null }); }
    catch (e) { set({ error: e instanceof Error ? e.message : String(e) }); }
  },
}));

/** Letters and digits only: how campaign names from alerts, briefs and Meta are matched. */
export const squash = (s: string) => [...s.toLowerCase()].filter((c) => (c >= "a" && c <= "z") || (c >= "0" && c <= "9")).join("");

/** A change the named approver can run on Meta from here: open, from a run Seleric can still approve, a budget or status. */
export function approvable(d: LedgerDecision): boolean {
  if (d.state !== "recommended" || !d.source) return false;
  if (d.live && d.live.state !== "open") return false;
  const field = (d.source.proposal.field || "").trim().toLowerCase();
  return (field.includes("budget") && d.source.proposal.proposed != null) || field === "status";
}

/** Taken changes still being read (no 72 h reading yet, made in the last 4 days), newest first: what Did it work follows.
 * Finished ones stay on their campaign's page. */
export const takenChanges = (l: Ledger | null, now = Date.now()) =>
  (l?.decisions ?? []).filter((d) => d.state === "taken" && d.taken_at && !d.checkpoints.includes(72) && now - Date.parse(d.taken_at) < 96 * 3600e3)
    .sort((a, b) => b.taken_at!.localeCompare(a.taken_at!));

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
