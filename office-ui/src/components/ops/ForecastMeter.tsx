import { useEffect } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "cn";
import { useLedgerStore, squash } from "../../stores/ledger";
import { useMeterStore } from "../../stores/meter";
import { useShellStore } from "../../stores/shell";
import { inr } from "../bots/BotsWorkspace";
import { SummaryGauge } from "../marketing/meter";

const hh = (h: number) => `${String(h).padStart(2, "0")}:00`;
const pct = (r: number | null | undefined) => (r == null ? "—" : `${(r * 100).toFixed(1)}%`);

/** P10–P90 strip with the P50 tick; the strip ends are the Low/High labels below it. */
function RangeStrip({ p10, p50, p90 }: { p10: number; p50: number; p90: number }) {
  const at = Math.min(100, Math.max(0, ((p50 - p10) / (p90 - p10)) * 100));
  return (
    <div className="mt-3">
      <div className="relative h-2 rounded-full bg-primary/15" role="img" aria-label={`Likely between ${inr(p10)} and ${inr(p90)}, most likely ${inr(p50)}`}>
        <i className="absolute inset-y-0 left-0 rounded-l-full bg-primary/30" style={{ width: `${at}%` }} />
        <i className="absolute -inset-y-1 w-[3px] -translate-x-1/2 rounded-full bg-primary" style={{ left: `${at}%` }} />
      </div>
      <div className="mt-1 flex justify-between text-[11.5px] tabular-nums text-muted-foreground">
        <span>Low {inr(p10)}</span>
        <span>High {inr(p90)}</span>
      </div>
    </div>
  );
}

/** Shared day forecast (forecast_metrics P50) + campaign meter — not tied to a CE brief. */
function Forecast() {
  const f = useMeterStore((s) => s.forecast);
  const loading = useMeterStore((s) => s.forecastLoading);
  const error = useMeterStore((s) => s.forecastError);
  if (loading && !f) return <p className="m-0 text-[13px] text-muted-foreground">Loading today’s forecast…</p>;
  if (error && !f) return <p className="m-0 text-[13px] text-muted-foreground">Forecast not available: {error}</p>;
  if (!f || f.p50 == null) return <p className="m-0 text-[13px] text-muted-foreground">No forecast yet for today.</p>;
  const t = f.today;
  const pace = t?.placement != null && t.pace_target ? t.placement / t.pace_target : null;
  const ageMin = f.age_s != null ? Math.round(f.age_s / 60) : null;
  const returns = f.estimated_returns;
  return (
    <div aria-label="Forecast">
      <div className="flex items-baseline justify-between gap-3">
        <div className="text-[13px] font-medium">Net sales forecast · today</div>
        <div className="text-[12px] text-muted-foreground">Shopify</div>
      </div>
      <div className="mt-1.5 flex items-baseline gap-2">
        <span className="text-[28px] font-semibold leading-none tracking-[-0.02em] tabular-nums">{inr(f.p50)}</span>
        <span className="text-[12px] text-muted-foreground">most likely</span>
      </div>
      {f.p10 != null && f.p90 != null && f.p90 > f.p10 && <RangeStrip p10={f.p10} p50={f.p50} p90={f.p90} />}
      {(returns != null || (t?.reforecast != null && t.cut != null)) && (
        <dl className="m-0 mt-3 grid grid-cols-3 gap-3 border-t pt-2.5 text-[12px] tabular-nums">
          {returns != null && (
            <>
              <div><dt className="text-muted-foreground">Before returns</dt><dd className="m-0 font-semibold">{inr(f.sales_before_returns ?? f.p50 + returns)}</dd></div>
              <div>
                <dt className="text-muted-foreground">Expected returns</dt>
                <dd className="m-0 font-semibold">−{inr(returns)}{f.return_rate != null && <span className="font-normal text-muted-foreground"> · {pct(f.return_rate)}</span>}</dd>
              </div>
            </>
          )}
          {t?.reforecast != null && t.cut != null && (
            <div><dt className="text-muted-foreground">Reforecast at {hh(t.cut)}</dt><dd className="m-0 font-semibold">{inr(t.reforecast)}</dd></div>
          )}
        </dl>
      )}
      {pace != null && t?.cut != null && (
        <div className="mt-2">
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
      <p className="m-0 mt-2 text-[11.5px] text-muted-foreground">
        {f.engine ? `Model ${f.engine}` : "Forecast model"}
        {ageMin != null ? ` · updated ${ageMin === 0 ? "just now" : `${ageMin}m ago`}` : ""}
        {f.fresh === false && <span className="font-medium text-[var(--warning)]"> · out of date</span>}
      </p>
    </div>
  );
}

/** Live Meta campaign bands — gauge + counts only. */
function CampaignMeter() {
  const m = useMeterStore((s) => s.campaign);
  const error = useMeterStore((s) => s.error);
  const ledger = useLedgerStore((s) => s.ledger);
  if (error && !m) return <p className="m-0 text-[13px] text-muted-foreground">Campaign meter not available: {error}</p>;
  if (!m) return <p className="m-0 text-[13px] text-muted-foreground">Loading the campaign meter…</p>;
  if (m.status === "no_plan" || !m.entities) {
    return <p className="m-0 text-[13px] text-muted-foreground">Campaign meter waits for today’s forecast basis.</p>;
  }
  const live = ledger ? new Set(ledger.campaigns.filter((c) => c.status === "ACTIVE").map((c) => squash(c.name))) : null;
  const graded = m.entities.filter((e) => e.band && (!live || live.has(squash(e.name))));
  return (
    <div aria-label="Campaign meter">
      <div className="flex items-baseline justify-between gap-3">
        <div className="text-[13px] text-muted-foreground">Live Meta campaigns · last {m.settings.days} days</div>
        <Button variant="link" className="h-auto p-0 text-[12px]" onClick={() => useShellStore.getState().openOps("campaigns")}>
          View campaigns →
        </Button>
      </div>
      {graded.length === 0 ? (
        <p className="m-0 mt-1 text-[13px] text-muted-foreground">Too few campaigns spent enough to compare.</p>
      ) : (
        <div className="mt-1.5"><SummaryGauge entities={graded} m={m} /></div>
      )}
    </div>
  );
}

export function ForecastMeter() {
  useEffect(() => {
    const load = () => {
      if (document.hidden) return;
      void useMeterStore.getState().loadForecast();
      void useMeterStore.getState().load("campaign");
    };
    load();
    const id = window.setInterval(load, 5 * 60e3);
    return () => window.clearInterval(id);
  }, []);
  return (
    <div className="grid gap-x-10 gap-y-4 border-t px-[22px] py-3.5 md:grid-cols-2 max-md:px-4">
      <Forecast />
      <CampaignMeter />
    </div>
  );
}
