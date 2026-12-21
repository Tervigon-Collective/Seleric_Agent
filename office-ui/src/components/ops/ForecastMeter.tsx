import { useEffect } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "cn";
import { useLedgerStore, squash, isDelivering } from "../../stores/ledger";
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

/** Shared day forecast: gross + returns for marketing; net = gross − returns for Campaign Execution. */
function Forecast() {
  const f = useMeterStore((s) => s.forecast);
  const loading = useMeterStore((s) => s.forecastLoading);
  if (loading && !f) return <p className="m-0 text-[13px] text-muted-foreground">Loading today’s forecast…</p>;
  if (!f || f.p50 == null) return <p className="m-0 text-[13px] text-muted-foreground">No forecast yet for today.</p>;
  const t = f.today;
  const pace = t?.placement != null && t.pace_target ? t.placement / t.pace_target : null;
  const ageMin = f.age_s != null ? Math.round(f.age_s / 60) : null;
  const net = f.p50;
  // Performance marketing paces on gross; Chronos band is net — scale Low/High with the same keep rate.
  const keep = f.return_rate != null && f.return_rate < 1 ? 1 - f.return_rate : null;
  const gross = f.sales_before_returns ?? (f.estimated_returns != null ? net + f.estimated_returns : keep ? net / keep : net);
  const returns = f.estimated_returns ?? gross - net;
  const g10 = f.p10 != null && keep ? f.p10 / keep : f.p10;
  const g90 = f.p90 != null && keep ? f.p90 / keep : f.p90;
  return (
    <div aria-label="Forecast">
      <div className="flex items-baseline justify-between gap-3">
        <div className="text-[13px] font-medium">Forecasted gross sales and returns</div>
        <div className="text-[12px] text-muted-foreground">Shopify</div>
      </div>
      {/* Three figures in order: gross (main) → returns → net */}
      <dl className="m-0 mt-1.5 grid grid-cols-3 gap-3 tabular-nums">
        <div>
          <dt className="text-[12px] text-muted-foreground">Gross sales</dt>
          <dd className="m-0 mt-0.5 text-[28px] font-semibold leading-none tracking-[-0.02em]">{inr(gross)}</dd>
        </div>
        <div>
          <dt className="text-[12px] text-muted-foreground">Returns{f.return_rate != null && <span> · {pct(f.return_rate)}</span>}</dt>
          <dd className="m-0 mt-0.5 text-[18px] font-semibold leading-none">−{inr(returns)}</dd>
        </div>
        <div>
          <dt className="text-[12px] text-muted-foreground">Net sales</dt>
          <dd className="m-0 mt-0.5 text-[18px] font-semibold leading-none">{inr(net)}</dd>
        </div>
      </dl>
      {g10 != null && g90 != null && g90 > g10 && <RangeStrip p10={g10} p50={gross} p90={g90} />}
      {t?.reforecast != null && t.cut != null && (
        <dl className="m-0 mt-3 border-t pt-2.5 text-[12px] tabular-nums">
          <div><dt className="text-muted-foreground">Reforecast at {hh(t.cut)}</dt><dd className="m-0 font-semibold">{inr(t.reforecast)}</dd></div>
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
  const live = ledger ? new Set(ledger.campaigns.filter((c) => isDelivering(c)).map((c) => squash(c.name))) : null;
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

/** ``forecast={false}`` when the page shows today's forecast and figures itself (the Today tab with live causal numbers). */
export function ForecastMeter({ forecast = true }: { forecast?: boolean }) {
  const hot = useMeterStore((s) => s.hot);
  useEffect(() => {
    const load = () => {
      if (document.hidden) return;
      void useMeterStore.getState().loadHot();
      // Fallback when SQLite hot store is not ready yet
      void useMeterStore.getState().loadForecast();
      void useMeterStore.getState().load("campaign");
    };
    load();
    const id = window.setInterval(load, 60e3);
    return () => window.clearInterval(id);
  }, []);
  return (
    <div className={cn("grid gap-x-10 gap-y-4 border-t px-[22px] py-3.5 max-md:px-4", forecast && "md:grid-cols-2")}>
      {forecast && <Forecast />}
      <CampaignMeter />
      {forecast && hot && (
        <p className="m-0 text-[11.5px] text-muted-foreground md:col-span-2">
          Hot path{hot.provisional ? " · provisional" : ""}
          {hot.attribution_engine ? ` · ${hot.attribution_engine}` : ""}
          {hot.refreshed_at ? ` · as of ${hot.refreshed_at}` : ""}
          {hot.stale ? " · stale" : ""}
          {hot.sales?.net_sales != null ? ` · sales so far ${inr(hot.sales.net_sales)}` : ""}
          {hot.ad_spend?.spend != null ? ` · ad spend ${inr(hot.ad_spend.spend)}` : ""}
          {hot.contribution_before_ads != null ? ` · contrib before ads ${inr(hot.contribution_before_ads)}` : ""}
        </p>
      )}
    </div>
  );
}
