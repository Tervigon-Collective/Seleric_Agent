import { createContext, createElement, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { create } from "zustand";
import { botsApi, type AdChangeRequest, type Proposal } from "../api/bots";
import { POLL_MS } from "../stores/bots";
import { useLedgerStore } from "../stores/ledger";

const NONE: AdChangeRequest[] = [];
const NONE_S: string[] = [];

/** Same normalisation Decision history uses for campaign names. */
const squash = (s: string) => s.trim().toLowerCase().replace(/[^a-z0-9]/g, "");

/** Pending Meta request for this run/decision: entity in summary/change, or the only pending for the run. */
export function matchPending(rows: AdChangeRequest[], runId: string, proposal?: Proposal): AdChangeRequest | null {
  const pending = rows.filter((r) => r.status === "previewed" && r.bot_run_id === runId);
  if (pending.length === 0) return null;
  if (pending.length === 1) return pending[0];
  const entity = squash(proposal?.entity ?? "");
  if (entity.length < 4) return null;
  const hits = pending.filter((r) => squash(`${r.summary} ${r.change ?? ""} ${r.reason}`).includes(entity));
  return hits.length === 1 ? hits[0] : null;
}

export type BotProposalsApi = {
  rows: AdChangeRequest[];
  approvers: string[];
  enabled: boolean;
  approver: string;
  setApprover: (v: string) => void;
  busy: string | null;
  message: string | null;
  setMessage: (v: string | null) => void;
  load: () => Promise<void>;
  /** True when Meta took the change (or it was rejected); false when cancelled or it failed. */
  decide: (r: AdChangeRequest, approve: boolean) => Promise<boolean>;
  approveDecision: (runId: string, index: number, proposal: Proposal | undefined, label: string) => Promise<boolean>;
  rejectDecision: (runId: string, proposal: Proposal | undefined) => Promise<void>;
  matchFor: (runId: string, proposal?: Proposal) => AdChangeRequest | null;
};

const ProposalsCtx = createContext<BotProposalsApi | null>(null);

const APPROVER_KEY = "seleric.approver";
/** D-278: the approver is picked once per browser session and shared by every bot's changes on the page. */
export const useApproverStore = create<{ approver: string; setApprover: (v: string) => void }>((set) => ({
  approver: (() => { try { return sessionStorage.getItem(APPROVER_KEY) ?? ""; } catch { return ""; } })(),
  setApprover: (approver) => {
    set({ approver });
    try { sessionStorage.setItem(APPROVER_KEY, approver); } catch { /* best effort */ }
  },
}));

function useBotProposalsState(botId: string | null | undefined, shared: boolean): BotProposalsApi {
  const [own, setRows] = useState<AdChangeRequest[]>([]);
  const [ownApprovers, setApprovers] = useState<string[]>([]);
  const [ownEnabled, setEnabled] = useState(false);
  // D-280: Decide and the campaign page show many bots' rows at once; they read the ledger store's poll, not one each.
  const sharedRows = useLedgerStore((s) => (botId ? s.filed[botId] : undefined));
  const access = useLedgerStore((s) => (botId ? s.access[botId] : undefined));
  const rows = shared ? sharedRows ?? NONE : own;
  const approvers = shared ? access?.approvers ?? NONE_S : ownApprovers;
  const enabled = shared ? access?.enabled ?? false : ownEnabled;
  const approver = useApproverStore((s) => s.approver);
  const setApprover = useApproverStore((s) => s.setApprover);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (shared) return useLedgerStore.getState().load();
    if (!botId) { setRows([]); return; }
    try {
      const r = await botsApi.proposals(botId);
      setRows(r.proposals);
      setApprovers(r.approvers);
      setEnabled(r.enabled);
    } catch { /* the panel stays as it was; the page shows API errors elsewhere */ }
  }, [botId, shared]);

  useEffect(() => {
    if (shared) return;
    void load();
    if (!botId) return;
    const id = window.setInterval(() => { if (!document.hidden) void load(); }, POLL_MS);
    return () => window.clearInterval(id);
  }, [load, botId, shared]);

  const decide = useCallback(async (r: AdChangeRequest, approve: boolean) => {
    if (!botId) return false;
    if (approve && !window.confirm(`Run this change on Meta now?\n\n${r.summary}${r.change ? `\n${r.change}` : ""}`)) return false;
    setBusy(r.request_id);
    setMessage(null);
    try {
      const out = await botsApi.decideProposal(botId, r.request_id, approve, approver);
      setMessage(out.status === "failed" ? `Failed: ${out.error ?? "the MCP refused it"}`
        : out.status === "unconfirmed" ? `Sent to Meta but not confirmed: ${out.error ?? "check Ads Manager"}`
        : approve ? (out.already ? "Already on Meta." : "Done on Meta.") : "Rejected.");
      return out.status !== "failed" && out.status !== "unconfirmed";
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Could not reach Seleric");
      return false;
    } finally {
      setBusy(null);
      void load();
    }
  }, [botId, approver, load]);

  const approveDecision = useCallback(async (runId: string, index: number, proposal: Proposal | undefined, label: string) => {
    if (!botId) return false;
    if (!window.confirm(`Run this change on Meta now?\n\n${label}`)) return false;
    setBusy(`decision:${runId}:${index}`);
    setMessage(null);
    try {
      const pending = matchPending(rows, runId, proposal);
      const out = pending
        ? await botsApi.decideProposal(botId, pending.request_id, true, approver)
        : await botsApi.approveReportProposal(botId, runId, index, approver);
      setMessage(out.status === "failed" ? `Failed: ${out.error ?? "the MCP refused it"}`
        : out.status === "unconfirmed" ? `Sent to Meta but not confirmed: ${out.error ?? "check Ads Manager"}`
        : out.already ? (out.message || "Already on Meta.") : "Done on Meta.");
      return out.status !== "failed" && out.status !== "unconfirmed";
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Could not reach Seleric");
      return false;
    } finally {
      setBusy(null);
      void load();
    }
  }, [botId, approver, rows, load]);

  const rejectDecision = useCallback(async (runId: string, proposal: Proposal | undefined) => {
    if (!botId) return;
    const pending = matchPending(rows, runId, proposal);
    if (!pending) {
      setMessage("Nothing filed for this change yet — Dismiss if you do not want to act on it.");
      return;
    }
    await decide(pending, false);
  }, [botId, rows, decide]);

  return useMemo(() => ({
    rows, approvers, enabled, approver, setApprover, busy, message, setMessage, load, decide,
    approveDecision, rejectDecision, matchFor: (runId, proposal) => matchPending(rows, runId, proposal),
  }), [rows, approvers, enabled, approver, busy, message, load, decide, approveDecision, rejectDecision]);
}

/** One proposals session per open bot so Waiting for approval and the decision card share state. */
export function BotProposalsProvider({ botId, shared = false, children }: { botId: string | null | undefined; shared?: boolean; children: ReactNode }) {
  const api = useBotProposalsState(botId, shared);
  return createElement(ProposalsCtx.Provider, { value: api }, children);
}

export function useBotProposals(): BotProposalsApi {
  const ctx = useContext(ProposalsCtx);
  if (!ctx) throw new Error("useBotProposals needs BotProposalsProvider");
  return ctx;
}
