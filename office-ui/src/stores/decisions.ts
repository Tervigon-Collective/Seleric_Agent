import { useMemo } from "react";
import type { BotRun } from "../api/bots";
import type { PlanView } from "../api/monitoring";
import type { Feed, NotificationItem } from "../api/notifications";
import { approvableFromReport, inboxGroups, stillOpen, useBotsStore } from "./bots";
import { useMonitoringStore } from "./monitoring";
import { useNotificationsStore } from "./notifications";

/**
 * Monitoring's one queue of things that need a person: bot briefs that ask for a decision, critical ad alerts raised
 * recently, and the plan's campaign changes and missing figures. One list, so the Today tab and the nav badge agree.
 */
export type Decision =
  | { kind: "bot"; key: string; run: BotRun; approvable: number; impact: number | null; at: string }
  | { kind: "alert"; key: string; item: NotificationItem; approvable: number; impact: number | null; at: string }
  | { kind: "plan"; key: "plan:cuts" | "plan:figures"; plan: PlanView; approvable: 0; impact: number | null; at: string };

/** A critical alert older than this is a standing condition: it stays on the Alerts tab, not in the decisions. */
export const RECENT_ALERT_H = 48;

/** ₹ a day the run's budget proposals would move: how much is at stake, for ordering only. */
function budgetMoved(run: BotRun): number | null {
  const moves = (run.report?.proposals ?? []).filter((p) => stillOpen(p) && p.current != null && p.proposed != null).map((p) => Math.abs(p.proposed! - p.current!));
  return moves.length ? moves.reduce((a, b) => a + b, 0) : null;
}

export function decisionQueue({ inbox, feed, plan, now = Date.now() }: {
  inbox: BotRun[]; feed: Feed | null; plan: PlanView | null; now?: number;
}): Decision[] {
  // A brief whose campaign changes Meta has all since done, overtaken or made pointless asks nothing more of anyone.
  const overtaken = (run: BotRun) => {
    const judged = (run.report?.proposals ?? []).filter((p) => p.live);
    return judged.length > 0 && judged.every((p) => !stillOpen(p));
  };
  const out: Decision[] = inboxGroups(inbox).decide.filter((run) => !overtaken(run)).map((run) => ({
    kind: "bot", key: `bot:${run.run_id}`, run, at: run.created_at, impact: budgetMoved(run),
    approvable: (run.report?.proposals ?? []).filter(approvableFromReport).length,
  }));
  for (const item of feed?.items ?? []) {
    if (item.state === "resolved" || item.severity !== "critical") continue;
    if (now - Date.parse(item.opened_at) > RECENT_ALERT_H * 3600e3) continue;
    const oneClick = !!feed?.actions_enabled && item.actions.some((a) => a.risk !== "link");
    out.push({ kind: "alert", key: `alert:${item.finding_id}`, item, at: item.opened_at, impact: item.impact_inr, approvable: oneClick ? 1 : 0 });
  }
  const body = plan?.plan?.body;
  if (plan && body && body.any.best.changes.length > 0) {
    out.push({ kind: "plan", key: "plan:cuts", plan, at: plan.plan!.created_at, impact: body.any.best.profit, approvable: 0 });
  }
  if (plan && plan.inputs.some((i) => !i.current)) {
    out.push({ kind: "plan", key: "plan:figures", plan, at: plan.plan?.created_at ?? "", impact: null, approvable: 0 });
  }
  // What you can approve on Meta first, then the most money at stake, then the newest; entering figures always last.
  const tier = (d: Decision) => (d.approvable > 0 ? 0 : d.key === "plan:figures" ? 2 : 1);
  return out.sort((a, b) => tier(a) - tier(b)
    || (b.impact ?? -Infinity) - (a.impact ?? -Infinity)
    || b.at.localeCompare(a.at));
}

export function useDecisions(): Decision[] {
  const inbox = useBotsStore((s) => s.inbox);
  const feed = useNotificationsStore((s) => s.feed);
  const plan = useMonitoringStore((s) => s.plan);
  return useMemo(() => decisionQueue({ inbox, feed, plan }), [inbox, feed, plan]);
}
