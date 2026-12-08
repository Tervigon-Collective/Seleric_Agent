import { useMemo } from "react";
import type { BotRun, Ledger, LedgerDecision } from "../api/bots";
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

export function useAdvice(): Advice[] {
  const inbox = useBotsStore((s) => s.inbox);
  const plan = useMonitoringStore((s) => s.plan);
  return useMemo(() => adviceItems({ inbox, plan }), [inbox, plan]);
}

export function useOpenCritical(): NotificationItem[] {
  const feed = useNotificationsStore((s) => s.feed);
  return useMemo(() => openCritical(feed), [feed]);
}
