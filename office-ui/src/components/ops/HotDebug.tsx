import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { botsApi, type HotDebugSnapshot } from "../../api/bots";
import { useShellStore } from "../../stores/shell";

const POLL_MS = 15_000;

const RANGE_OPTS = [
  { id: "5m", label: "Last 5 min" },
  { id: "30m", label: "Last 30 min" },
  { id: "1h", label: "Last 1 hr" },
  { id: "3h", label: "Last 3 hr" },
  { id: "6h", label: "Last 6 hr" },
  { id: "12h", label: "Last 12 hr" },
  { id: "today", label: "Today" },
  { id: "custom", label: "Custom" },
] as const;

type RangeId = (typeof RANGE_OPTS)[number]["id"];

/** datetime-local value in local wall time. */
function toLocalInput(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function localInputToIso(v: string): string | undefined {
  if (!v) return undefined;
  const t = Date.parse(v);
  return Number.isFinite(t) ? new Date(t).toISOString() : undefined;
}

const inr = (n: number | null | undefined) =>
  n == null || Number.isNaN(n)
    ? "—"
    : new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(n);

const num = (n: number | null | undefined) =>
  n == null || Number.isNaN(n)
    ? "—"
    : new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 }).format(n);

const pct = (n: number | null | undefined) =>
  n == null || Number.isNaN(n) ? "—" : `${(n * 100).toFixed(1)}%`;

function ageLabel(iso?: string | null): string {
  if (!iso) return "—";
  const normalized =
    /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}/.test(iso) && !/[zZ]|[+-]\d{2}:?\d{2}$/.test(iso)
      ? iso.replace(" ", "T") + "Z"
      : iso;
  const t = Date.parse(normalized);
  if (!Number.isFinite(t)) return iso;
  const s = Math.max(0, Math.round((Date.now() - t) / 1000));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  return `${Math.round(s / 3600)}h ago`;
}

function StreamCard({ title, ok, children }: { title: string; ok: boolean; children: ReactNode }) {
  return (
    <section className="rounded-xl border bg-card p-4">
      <div className="mb-2 flex items-center justify-between gap-2">
        <h2 className="m-0 text-[15px] font-semibold tracking-tight">{title}</h2>
        <span className={`inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide ${ok ? "text-[var(--signal)]" : "text-[var(--warning)]"}`}>
          <span className={`size-1.5 rounded-full ${ok ? "bg-[var(--signal)] animate-pulse" : "bg-[var(--warning)]"}`} aria-hidden />
          {ok ? "live" : "gap"}
        </span>
      </div>
      <div className="space-y-1 text-[13px] text-muted-foreground">{children}</div>
    </section>
  );
}

function FullSection({
  title,
  count,
  children,
  hint,
}: {
  title: string;
  count?: number;
  children: ReactNode;
  hint?: string;
}) {
  return (
    <section className="mb-4 rounded-xl border bg-card">
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
        <h2 className="m-0 text-[13px] font-semibold">
          {title}{count != null ? ` · ${count}` : ""}
        </h2>
        {hint ? <span className="text-[11px] text-muted-foreground">{hint}</span> : null}
      </div>
      <div className="overflow-x-auto border-t">{children}</div>
    </section>
  );
}

function FunnelStage({ label, value, rate }: { label: string; value: number | null | undefined; rate?: number | null }) {
  return (
    <div className="min-w-0">
      <div className="text-[11px] uppercase tracking-wide text-muted-foreground">{label}</div>
      <div className="mt-0.5 text-[20px] font-semibold tabular-nums text-foreground">{num(value)}</div>
      {rate != null && <div className="text-[11px] text-muted-foreground">{pct(rate)} of sessions</div>}
    </div>
  );
}

export function HotDebug() {
  const openOps = useShellStore((s) => s.openOps);
  const [data, setData] = useState<HotDebugSnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  const [range, setRange] = useState<RangeId>("today");
  const [customFrom, setCustomFrom] = useState(() => toLocalInput(new Date(Date.now() - 3_600_000)));
  const [customTo, setCustomTo] = useState(() => toLocalInput(new Date()));

  const queryOpts = useMemo(() => {
    if (range === "today") return undefined;
    if (range === "custom") {
      const since = localInputToIso(customFrom);
      const until = localInputToIso(customTo);
      return since ? { since, until } : undefined;
    }
    return { window: range };
  }, [range, customFrom, customTo]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setData(await botsApi.hotDebug("20", queryOpts));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
      setTick((n) => n + 1);
    }
  }, [queryOpts]);

  useEffect(() => {
    void load();
    const id = window.setInterval(() => { if (!document.hidden) void load(); }, POLL_MS);
    return () => window.clearInterval(id);
  }, [load]);

  const t = data?.totals;
  const streams = data?.streams;
  const funnel = data?.funnel ?? streams?.live_funnel;
  const rangeLabel = RANGE_OPTS.find((o) => o.id === range)?.label ?? "Today";

  return (
    <div className="mx-auto min-h-full max-w-[1100px] px-6 pt-8 pb-16 md:px-10">
      <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="m-0 text-[12px] text-muted-foreground">
            <button type="button" className="underline-offset-2 hover:underline" onClick={() => openOps("dashboard")}>Today</button>
            {" · "}Live data
          </p>
          <h1 className="m-0 mt-1 text-[22px] font-semibold tracking-[-0.02em]">Live data</h1>
          <p className="m-0 mt-1 max-w-xl text-[13px] text-muted-foreground">
            Realtime funnel, spend, and orders for Tilting Heads — bots read the same streams.
          </p>
        </div>
        <div className="flex flex-wrap items-center justify-end gap-2">
          <NativeSelect
            size="sm"
            aria-label="Time range"
            value={range}
            onChange={(e) => setRange(e.target.value as RangeId)}
          >
            {RANGE_OPTS.map((o) => (
              <NativeSelectOption key={o.id} value={o.id}>{o.label}</NativeSelectOption>
            ))}
          </NativeSelect>
          {range === "custom" && (
            <>
              <input
                type="datetime-local"
                aria-label="From"
                className="h-7 rounded-[min(var(--radius-md),10px)] border border-input bg-transparent px-2 text-[12px] dark:bg-input/30"
                value={customFrom}
                onChange={(e) => setCustomFrom(e.target.value)}
              />
              <span className="text-[11px] text-muted-foreground">→</span>
              <input
                type="datetime-local"
                aria-label="To"
                className="h-7 rounded-[min(var(--radius-md),10px)] border border-input bg-transparent px-2 text-[12px] dark:bg-input/30"
                value={customTo}
                onChange={(e) => setCustomTo(e.target.value)}
              />
            </>
          )}
          <span className="text-[12px] text-muted-foreground" aria-live="polite">
            {loading ? "Updating…" : `Updated ${ageLabel(data?.generated_at)}`}
          </span>
          <Button variant="outline" size="sm" onClick={() => void load()} disabled={loading}>Refresh</Button>
          <Button variant="outline" size="sm" onClick={() => openOps("dashboard")}>Back</Button>
        </div>
      </header>

      {error && (
        <p role="alert" className="mb-4 rounded-lg border border-[var(--warning)]/40 bg-[var(--warning-soft)] px-3 py-2 text-[13px] text-[var(--warning)]">
          {error}
        </p>
      )}

      {data && (
        <>
          <p className="m-0 mb-4 text-[12px] text-muted-foreground" key={tick}>
            {range === "today" ? `Day ${data.day}` : rangeLabel}
            {data.refreshed_at ? ` · store ${ageLabel(data.refreshed_at)}` : ""}
            {data.stale ? " · stale" : ""}
            {` · Ads ${inr(t?.ad_spend_total ?? ((t?.meta_spend || 0) + (t?.google_spend || 0)))} (Meta ${inr(t?.meta_spend)} · Google ${inr(t?.google_spend)}) · sales ${inr(t?.sales_day)} · ${data.orders?.length ?? 0} orders`}
          </p>

          {/* Live web funnel — primary surface */}
          <section className="mb-5 rounded-xl border bg-card p-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h2 className="m-0 text-[15px] font-semibold tracking-tight">Website funnel</h2>
              <span className="text-[11px] text-muted-foreground">
                {funnel && "as_of" in funnel ? ageLabel(funnel.as_of) : "—"}
                {" · "}
                {(funnel && "source" in funnel && funnel.source) || "serve.live_funnel_hourly"}
              </span>
            </div>
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5">
              <FunnelStage label="Sessions" value={funnel?.sessions} />
              <FunnelStage label="Add to cart" value={funnel?.atc_sessions} rate={"atc_rate" in (funnel || {}) ? funnel?.atc_rate : undefined} />
              <FunnelStage label="Checkout" value={funnel?.checkout_sessions} rate={"checkout_rate" in (funnel || {}) ? funnel?.checkout_rate : undefined} />
              <FunnelStage label="Purchases" value={funnel?.purchases} />
              <div className="min-w-0">
                <div className="text-[11px] uppercase tracking-wide text-muted-foreground">Gross</div>
                <div className="mt-0.5 text-[20px] font-semibold tabular-nums text-foreground">
                  {inr(funnel && "revenue" in funnel ? funnel.revenue : undefined)}
                </div>
              </div>
            </div>
          </section>

          <div className="mb-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <StreamCard title="Meta spend" ok={!!streams?.meta_live?.ok}>
              <p className="m-0 text-[20px] font-semibold tabular-nums text-foreground">{inr(streams?.meta_live?.account_spend)}</p>
              <p className="m-0">{streams?.meta_live?.campaigns ?? 0} campaigns · {ageLabel(streams?.meta_live?.as_of)}</p>
            </StreamCard>
            <StreamCard title="Google spend" ok={!!streams?.google_live?.ok}>
              <p className="m-0 text-[20px] font-semibold tabular-nums text-foreground">{inr(streams?.google_live?.account_spend)}</p>
              <p className="m-0">{streams?.google_live?.campaigns ?? 0} campaigns · {ageLabel(streams?.google_live?.as_of)}</p>
            </StreamCard>
            <StreamCard title="Shopify orders" ok={!!streams?.shopify_orders?.ok}>
              <p className="m-0 text-[20px] font-semibold tabular-nums text-foreground">{inr(streams?.shopify_orders?.total_sales)}</p>
              <p className="m-0">{streams?.shopify_orders?.orders ?? 0} orders · {streams?.shopify_orders?.source}</p>
            </StreamCard>
            <StreamCard title="Attribution" ok={!!streams?.attribution?.ok}>
              <p className="m-0 text-[20px] font-semibold tabular-nums text-foreground">{inr(streams?.attribution?.net_sales)}</p>
              <p className="m-0">
                Named {streams?.attribution?.campaigns ?? 0}
                {" · no id "}
                {inr(streams?.attribution?.no_campaign_sales)}
              </p>
            </StreamCard>
          </div>
          <p className="m-0 mb-5 -mt-2 text-[12px] text-muted-foreground">
            Total ad spend {inr(t?.ad_spend_total ?? ((Number(t?.meta_spend) || 0) + (Number(t?.google_spend) || 0)))}
            {" · Meta + Google"}
          </p>

          {(data.channels?.length ?? 0) > 0 && (
            <FullSection title="Live channels" count={data.channels!.length} hint="Gross from Shopify webhooks">
              <table className="w-full min-w-[360px] border-collapse text-left text-[12.5px]">
                <thead className="bg-muted/40 text-muted-foreground">
                  <tr>
                    <th className="px-3 py-1.5 font-medium">Channel</th>
                    <th className="px-3 py-1.5 font-medium tabular-nums">Gross</th>
                    <th className="px-3 py-1.5 font-medium tabular-nums">Orders</th>
                  </tr>
                </thead>
                <tbody>
                  {data.channels!.map((c) => (
                    <tr key={String(c.lt_channel)} className="border-t">
                      <td className="px-3 py-1.5 font-medium">{c.lt_channel || "—"}</td>
                      <td className="px-3 py-1.5 tabular-nums">{inr(c.gross_sales ?? c.net_sales)}</td>
                      <td className="px-3 py-1.5 tabular-nums">{c.orders}</td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr className="border-t bg-muted/30 font-semibold">
                    <td className="px-3 py-2">Total</td>
                    <td className="px-3 py-2 tabular-nums">
                      {inr(data.channels!.reduce((s, c) => s + (Number(c.gross_sales ?? c.net_sales) || 0), 0))}
                    </td>
                    <td className="px-3 py-2 tabular-nums">
                      {data.channels!.reduce((s, c) => s + (Number(c.orders) || 0), 0)}
                    </td>
                  </tr>
                </tfoot>
              </table>
            </FullSection>
          )}

          {Object.keys(data.errors ?? {}).length > 0 && (
            <section className="mb-4 rounded-xl border px-4 py-2.5 text-[13px]">
              <h2 className="m-0 mb-2 text-[13px] font-semibold">Stream errors ({Object.keys(data.errors ?? {}).length})</h2>
              <ul className="m-0 space-y-1 text-muted-foreground">
                {Object.entries(data.errors ?? {}).map(([k, v]) => (
                  <li key={k}><span className="font-medium text-foreground">{k}</span>: {v}</li>
                ))}
              </ul>
            </section>
          )}

          <FullSection title="Campaign reconcile" count={data.campaigns?.length}>
            <table className="w-full min-w-[720px] border-collapse text-left text-[12px]">
              <thead className="bg-muted/40 text-muted-foreground">
                <tr>
                  <th className="px-3 py-1.5 font-medium">Campaign</th>
                  <th className="px-3 py-1.5 font-medium tabular-nums">Meta</th>
                  <th className="px-3 py-1.5 font-medium tabular-nums">Attr</th>
                  <th className="px-3 py-1.5 font-medium tabular-nums">Orders</th>
                  <th className="px-3 py-1.5 font-medium tabular-nums">ROAS</th>
                  <th className="px-3 py-1.5 font-medium">Flags</th>
                </tr>
              </thead>
              <tbody>
                {(data.campaigns || []).map((c) => (
                  <tr key={c.key} className="border-t">
                    <td className="max-w-[280px] px-3 py-1.5 font-medium" title={c.name}>{c.name}</td>
                    <td className="px-3 py-1.5 tabular-nums">{inr(c.meta_spend)}</td>
                    <td className="px-3 py-1.5 tabular-nums">{inr(c.attr_sales || c.cube_sales)}</td>
                    <td className="px-3 py-1.5 tabular-nums">{c.orders}</td>
                    <td className="px-3 py-1.5 tabular-nums">{c.roas_meta != null ? c.roas_meta.toFixed(2) : "—"}</td>
                    <td className="px-3 py-1.5 text-muted-foreground">{(c.flags || []).join(", ") || "—"}</td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr className="border-t bg-muted/30 font-semibold">
                  <td className="px-3 py-2">Total</td>
                  <td className="px-3 py-2 tabular-nums">
                    {inr((data.campaigns || []).reduce((s, c) => s + (Number(c.meta_spend) || 0), 0))}
                  </td>
                  <td className="px-3 py-2 tabular-nums">
                    {inr((data.campaigns || []).reduce((s, c) => s + (Number(c.attr_sales || c.cube_sales) || 0), 0))}
                  </td>
                  <td className="px-3 py-2 tabular-nums">
                    {(data.campaigns || []).reduce((s, c) => s + (Number(c.orders) || 0), 0)}
                  </td>
                  <td className="px-3 py-2" colSpan={2} />
                </tr>
              </tfoot>
            </table>
          </FullSection>

          <FullSection title={range === "today" ? "Orders today" : `Orders · ${rangeLabel}`} count={data.orders?.length}>
            <table className="w-full min-w-[640px] border-collapse text-left text-[12px]">
              <thead className="bg-muted/40 text-muted-foreground">
                <tr>
                  <th className="px-3 py-1.5 font-medium">Order</th>
                  <th className="px-3 py-1.5 font-medium tabular-nums">Sales</th>
                  <th className="px-3 py-1.5 font-medium">Channel</th>
                  <th className="px-3 py-1.5 font-medium">Campaign</th>
                  <th className="px-3 py-1.5 font-medium">Bucket</th>
                </tr>
              </thead>
              <tbody>
                {(data.orders || []).map((o) => (
                  <tr key={o.order_name} className="border-t">
                    <td className="px-3 py-1.5 font-medium">{o.order_name}</td>
                    <td className="px-3 py-1.5 tabular-nums">{inr(o.total_sales)}</td>
                    <td className="px-3 py-1.5">{o.channel || o.platform || "—"}</td>
                    <td className="max-w-[220px] px-3 py-1.5" title={o.campaign_name || undefined}>{o.campaign_name || "—"}</td>
                    <td className="px-3 py-1.5 text-muted-foreground">{o.bucket || "—"}</td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr className="border-t bg-muted/30 font-semibold">
                  <td className="px-3 py-2">Total</td>
                  <td className="px-3 py-2 tabular-nums">
                    {inr((data.orders || []).reduce((s, o) => s + (Number(o.total_sales) || 0), 0))}
                  </td>
                  <td className="px-3 py-2 tabular-nums" colSpan={3}>
                    {(data.orders || []).length} orders
                  </td>
                </tr>
              </tfoot>
            </table>
          </FullSection>
        </>
      )}
    </div>
  );
}
