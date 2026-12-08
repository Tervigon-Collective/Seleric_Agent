import { useEffect } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "cn";
import { useBotsStore } from "../../stores/bots";
import { squash, useLedgerStore } from "../../stores/ledger";
import { latestPlan, useMeterStore } from "../../stores/meter";
import { useShellStore } from "../../stores/shell";
import { inr, stamp } from "../bots/BotsWorkspace";
import { BAND, meterBasis } from "../marketing/meter";
import { openCampaign } from "../marketing/parts";

const hh = (h: number) => `${String(h).padStart(2, "0")}:00`;

/** D-281: Campaign Execution's net-sales forecast for today, its range, the latest hourly reforecast and the pace. */
function Forecast() {
  const inbox = useBotsStore((s) => s.inbox);
  const got = latestPlan(inbox);
  if (!got || got.plan.forecast == null) {
    return <p className="m-0 text-[13px] text-muted-foreground">No forecast yet today: it comes with Campaign Execution's first brief.</p>;
  }
  const { plan, run } = got;
  const t = plan.today;
  const pace = t?.placement != null && t.pace_target ? t.placement / t.pace_target : null;
  return (
    <div aria-label="Forecast">
      <div className="text-[13px] text-muted-foreground">Forecast net sales today · Shopify</div>
      <div className="mt-1 flex flex-wrap items-baseline gap-x-3">
        <span className="text-[24px] font-semibold tracking-[-0.02em] tabular-nums">{inr(plan.forecast!)}</span>
        {plan.downside != null && plan.strong != null && <span className="text-[13px] text-muted-foreground tabular-nums">range {inr(plan.downside)}–{inr(plan.strong)}</span>}
      </div>
      {t?.reforecast != null && t.cut != null && (
        <div className="mt-1 text-[13px] tabular-nums">Reforecast at {hh(t.cut)}: <b className="font-semibold">{inr(t.reforecast)}</b></div>
      )}
      {pace != null && t?.cut != null && (
        <div className="mt-3">
          <div className="flex justify-between gap-3 text-[12.5px] tabular-nums">
            <span>Orders placed by {hh(t.cut)}: <b className="font-semibold">{inr(t.placement!)}</b></span>
            <span className="text-muted-foreground">expected {inr(t.pace_target!)}</span>
          </div>
          <div className="relative mt-1.5 h-1.5 rounded-full bg-muted" aria-label={`${Math.round(pace * 100)}% of the expected pace`}>
            <i className={cn("absolute inset-y-0 left-0 rounded-full", pace >= 1 ? "bg-[var(--success)]" : "bg-[var(--warning)]")} style={{ width: `${Math.min(100, pace * 100)}%` }} />
          </div>
          <div className={cn("mt-1 text-[12px] font-medium", pace >= 1 ? "text-[var(--success)]" : "text-[var(--warning)]")}>{Math.round(pace * 100)}% of the expected pace</div>
        </div>
      )}
      <p className="m-0 mt-2 text-[12px] text-muted-foreground">From the {stamp(run.created_at)} Campaign Execution brief. Orders placed are before returns, so they run higher than net sales.</p>
    </div>
  );
}

/** D-281: how the live Meta campaigns stand against each other, with the worst named. */
function CampaignMeter() {
  const m = useMeterStore((s) => s.campaign);
  const error = useMeterStore((s) => s.error);
  const ledger = useLedgerStore((s) => s.ledger);
  if (error && !m) return <p className="m-0 text-[13px] text-muted-foreground">Campaign meter not available: {error}</p>;
  if (!m) return <p className="m-0 text-[13px] text-muted-foreground">Loading the campaign meter…</p>;
  if (m.status === "no_plan" || !m.entities) return <p className="m-0 text-[13px] text-muted-foreground">The campaign meter starts with Campaign Execution's next brief.</p>;
  // The cut points come from every campaign that spent in the window; the count and the names are the live ones only.
  const live = ledger ? new Set(ledger.campaigns.filter((c) => c.status === "ACTIVE").map((c) => squash(c.name))) : null;
  const graded = m.entities.filter((e) => e.band && (!live || live.has(squash(e.name))));
  const n = { good: 0, average: 0, bad: 0 };
  for (const e of graded) n[e.band!] += 1;
  const worst = [...graded].sort((a, b) => a.per_rupee - b.per_rupee).filter((e) => e.band === "bad").slice(0, 3);
  return (
    <div aria-label="Campaign meter">
      <div className="text-[13px] text-muted-foreground">Live Meta campaigns · last {m.settings.days} days</div>
      {graded.length === 0 ? <p className="m-0 mt-1 text-[13px] text-muted-foreground">Too few campaigns spent enough to compare.</p> : <>
        <div className="mt-2 flex h-2.5 overflow-hidden rounded-full" aria-hidden>
          {(["good", "average", "bad"] as const).map((b) => n[b] > 0 && <i key={b} className={cn("block h-full", BAND[b].fill)} style={{ width: `${(n[b] / graded.length) * 100}%` }} />)}
        </div>
        <div className="mt-2 flex flex-wrap gap-x-4 text-[13px] tabular-nums">
          {(["good", "average", "bad"] as const).map((b) => <span key={b}><b className={cn("font-semibold", BAND[b].text)}>{n[b]}</b> {BAND[b].label.toLowerCase()}</span>)}
        </div>
        {worst.length > 0 && (
          <p className="m-0 mt-2 text-[12.5px]">Worst: {worst.map((e, i) => <span key={e.id}>{i > 0 && ", "}<Button variant="link" className="h-auto p-0 text-[12.5px] text-foreground underline" onClick={() => openCampaign(e.name)}>{e.name}</Button></span>)}</p>
        )}
      </>}
      <p className="m-0 mt-2 flex flex-wrap gap-x-2 text-[12px] text-muted-foreground">
        <span>Bad, average and good = {meterBasis(m)}.</span>
        <Button variant="link" className="h-auto p-0 text-[12px]" onClick={() => useShellStore.getState().openOps("campaigns")}>View campaigns →</Button>
      </p>
    </div>
  );
}

export function ForecastMeter() {
  useEffect(() => {
    const load = () => { if (!document.hidden) void useMeterStore.getState().load("campaign"); };
    load();
    const id = window.setInterval(load, 5 * 60e3);
    return () => window.clearInterval(id);
  }, []);
  return (
    <div className="grid gap-x-10 gap-y-6 border-t px-[22px] py-5 md:grid-cols-2 max-md:px-4">
      <Forecast />
      <CampaignMeter />
    </div>
  );
}
