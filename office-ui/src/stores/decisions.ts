import { useMemo } from "react";
import type { AdChangeRequest, BotRun, Ledger, LedgerDecision } from "../api/bots";
import { matchPending } from "../hooks/useBotProposals";
import type { PlanView } from "../api/monitoring";
import type { Feed, NotificationItem } from "../api/notifications";
import { inboxGroups, useBotsStore } from "./bots";
import { approvable, useLedgerStore } from "./ledger";
import { useMonitoringStore } from "./monitoring";
import { useNotificationsStore } from "./notifications";

/**
 * D-278 Today. Decide holds only changes a named person can run on Meta from here: one per campaign and kind of
 * change, from the newest brief (the decision ledger keeps one open record and replaces it as briefs repeat).
 * Everything else a bot or the plan says is advice, shown under On track; alerts live on their campaigns.
 */

/** What is at stake, for ordering: ₹ a day the change moves. */
const moved = (d: LedgerDecision) =>
  d.before_value != null && d.after_value != null ? Math.abs(d.after_value - d.before_value) : 0;

export function changesToDecide(ledger: Ledger | null): LedgerDecision[] {
  return (ledger?.decisions ?? []).filter(approvable)
    .sort((a, b) => moved(b) - moved(a) || b.updated_at.localeCompare(a.updated_at));
}

/** Changes filed for approval that no ledger row stands for (a launch, a chat request): Decide lists them too. */
export function filedToDecide(ledger: Ledger | null, filed: Record<string, AdChangeRequest[]>): { botId: string; row: AdChangeRequest }[] {
  const changes = changesToDecide(ledger);
  return Object.entries(filed).flatMap(([botId, rows]) => {
    const covered = new Set(changes.filter((d) => d.source!.bot_id === botId)
      .map((d) => matchPending(rows, d.source!.run_id, d.source!.proposal)?.request_id).filter(Boolean));
    return rows.filter((r) => r.status === "previewed" && !covered.has(r.request_id)).map((row) => ({ botId, row }));
  });
}

/** One option for a campaign: a bot's advice in the ledger, or a change a bot filed from chat. */
export type DecideOption =
  | { kind: "change"; botId: string; d: LedgerDecision; at: string }
  | { kind: "filed"; botId: string; r: AdChangeRequest; at: string };
/** D-280: one Decide entry per campaign. Several options mean the bots disagree; approving one rejects the rest today. */
export interface DecideGroup { key: string; name: string; options: DecideOption[] }

export function decideGroups(ledger: Ledger | null, filed: Record<string, AdChangeRequest[]>): DecideGroup[] {
  const names = new Map((ledger?.campaigns ?? []).map((c) => [c.key, c.name]));
  const groups = new Map<string, DecideGroup>();
  const add = (key: string, name: string, o: DecideOption) => {
    if (!groups.has(key)) groups.set(key, { key, name, options: [] });
    groups.get(key)!.options.push(o);
  };
  for (const d of changesToDecide(ledger)) {
    const last = d.recommended_by[d.recommended_by.length - 1];
    add(d.campaign_key, d.campaign_name || names.get(d.campaign_key) || d.campaign_key, { kind: "change", botId: d.source!.bot_id, d, at: last?.at ?? d.updated_at });
  }
  for (const { botId, row } of filedToDecide(ledger, filed)) {
    const key = row.target?.campaign_key ?? `filed:${row.request_id}`;
    add(key, names.get(key) ?? groups.get(key)?.name ?? row.summary, { kind: "filed", botId, r: row, at: row.created_at });
  }
  // Disagreements first (they need the most thought), then the biggest budget moves, then launches and other filings.
  const size = (g: DecideGroup) => Math.max(0, ...g.options.map((o) => (o.kind === "change" ? moved(o.d) : 0)));
  return [...groups.values()].sort((a, b) => Number(b.options.length > 1) - Number(a.options.length > 1) || size(b) - size(a));
}

/** Recommendations the live account overtook, or no brief repeated, in the last day: said once, not decided. */
export function withdrawnToday(ledger: Ledger | null, now = Date.now()): LedgerDecision[] {
  return (ledger?.decisions ?? []).filter((d) => d.state === "dropped" && now - Date.parse(d.updated_at) < 24 * 3600e3);
}

export type Advice =
  | { kind: "brief"; key: string; run: BotRun; at: string }
  | { kind: "plan"; key: "plan:cuts" | "plan:figures"; plan: PlanView; at: string };

/** The newest flagged brief of each bot (its headline is the advice), then the plan's cuts and missing figures. */
export function adviceItems({ inbox, plan }: { inbox: BotRun[]; plan: PlanView | null }): Advice[] {
  const out: Advice[] = [];
  const seen = new Set<string>();
  for (const run of inboxGroups(inbox).decide) { // newest first
    if (seen.has(run.bot_id)) continue;
    seen.add(run.bot_id);
    out.push({ kind: "brief", key: `brief:${run.run_id}`, run, at: run.created_at });
  }
  const body = plan?.plan?.body;
  if (plan && body && body.any.best.changes.length > 0) out.push({ kind: "plan", key: "plan:cuts", plan, at: plan.plan!.created_at });
  if (plan && plan.inputs.some((i) => !i.current)) out.push({ kind: "plan", key: "plan:figures", plan, at: plan.plan?.created_at ?? "" });
  return out;
}

export function openCritical(feed: Feed | null): NotificationItem[] {
  return (feed?.items ?? []).filter((i) => i.state !== "resolved" && i.severity === "critical");
}

/** The campaign an alert belongs to: the first name on its path (account-level alerts have none). */
export function alertCampaign(item: NotificationItem): string | null {
  return item.level === "account" ? null : item.path[0] ?? item.entity_name ?? null;
}

export function useChanges(): LedgerDecision[] {
  const ledger = useLedgerStore((s) => s.ledger);
  return useMemo(() => changesToDecide(ledger), [ledger]);
}

export function useFiled(): { botId: string; row: AdChangeRequest }[] {
  const ledger = useLedgerStore((s) => s.ledger);
  const filed = useLedgerStore((s) => s.filed);
  return useMemo(() => filedToDecide(ledger, filed), [ledger, filed]);
}

export function useDecideGroups(): DecideGroup[] {
  const ledger = useLedgerStore((s) => s.ledger);
  const filed = useLedgerStore((s) => s.filed);
  return useMemo(() => decideGroups(ledger, filed), [ledger, filed]);
}

/** Campaigns waiting for a named approver: the nav badge and Decide's count. */
export function useDecideCount(): number {
  return useDecideGroups().length;
}

export function useAdvice(): Advice[] {
  const inbox = useBotsStore((s) => s.inbox);
  const plan = useMonitoringStore((s) => s.plan);
  return useMemo(() => adviceItems({ inbox, plan }), [inbox, plan]);
}

export function useOpenCritical(): NotificationItem[] {
  const feed = useNotificationsStore((s) => s.feed);
  return useMemo(() => openCritical(feed), [feed]);
}
