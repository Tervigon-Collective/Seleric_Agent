import { useEffect, useState, type KeyboardEvent } from "react";
import { Bar, CartesianGrid, ComposedChart, Area, Line, XAxis, YAxis } from "recharts";
import { ChartContainer, ChartTooltip, ChartTooltipContent } from "@/components/ui/chart";
import { cn } from "cn";
import { todayApi, type DriverNode, type FunnelId, type TodayStory } from "../../api/causal";
import { card, Pill } from "../marketing/parts";
import { inr, money, niceTicks, signed, tone } from "./profitPlan";

/* Today's live analysis, shown in the Today tab (ops/TodayView): sales on the day forecast's own basis, gross after
 * discounts and before returns, with net = gross less expected returns. */

const REFRESH_MS = 60 * 1000; // the live tables refresh about every 30 s; the server reads them once a minute
const pad = "px-[22px] max-md:px-4";
const n = (v: number | null | undefined) => (v == null ? "—" : Math.round(v).toLocaleString("en-IN"));
const pct = (v: number) => `${(v * 100).toFixed(1)}%`;

export const clock = (h: number, m?: number) => {
  const hh = h % 12 === 0 ? 12 : h % 12, ap = h % 24 < 12 ? "am" : "pm";
  return m === undefined ? `${hh}${ap}` : `${hh}:${String(m).padStart(2, "0")}${ap}`;
};
export const weekday = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString("en-IN", { weekday: "long" });

/** GET /v1/causal/today, again every minute; the last good payload stays up while a retry fails. */
export function useTodayStory(): { data: TodayStory | null; error: string | null } {
  const [data, setData] = useState<TodayStory | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let on = true;
    const load = () => todayApi.get()
      .then((d) => { if (on) { setData(d); setError(null); } })
      .catch((e: unknown) => { if (on) setError(e instanceof Error ? e.message : String(e)); });
    load();
    const timer = setInterval(load, REFRESH_MS);
    return () => { on = false; clearInterval(timer); };
  }, []);
  return { data, error };
}

export type Gap = { steps: Array<{ id: FunnelId; label: string; effect: number }> | null; why: string | null };

/** Today's gap to a usual same weekday by now, split exactly over the funnel by the server (today.py ``drivers``). */
export function gapSplit(d: TodayStory): Gap {
  if (!d.drivers) return { steps: null, why: "Today’s funnel hasn’t arrived yet." };
  if (!d.drivers.steps) return { steps: null, why: d.drivers.note };
  return { steps: d.drivers.steps.map((x) => ({ ...x, label: STEP_LABEL[x.id] })), why: null };
}

/** Where the figures come from. */
export function Basis({ d }: { d: TodayStory }) {
  const wd = weekday(d.day);
  return (
    <p className="m-0" data-slot="today-basis">
      Sales are the forecast’s own basis: gross after discounts (ex-tax), before returns; net is gross less the expected
      {d.profit.return_rate != null ? ` ${pct(d.profit.return_rate)}` : ""} returns. Sales, orders, visits and add-to-carts come from the
      tables the Live data page reads; spend, the forecast and campaign credit from the hot store. Expected by now is today’s
      forecast ({d.forecast?.engine ?? "forecast model"}) times the share of a usual {wd}’s sales that is in by this minute, taken
      from the last {d.expected?.days.length ?? 4} {wd}s: the same share the Campaign Pilot paces by, though its ₹ target is on
      orders placed incl. GST. Profit is modelled the house way: margin × net − ad spend.
    </p>
  );
}

/** Where today stands: gross and net so far, against the forecast's pace and the forecast itself, with the day's figures. */
export function Stand({ d, wd }: { d: TodayStory; wd: string }) {
  const t = d.today, e = d.expected, f = d.forecast;
  const ahead = e ? t.sales - e.sales : null;
  const keep = d.profit.return_rate != null ? 1 - d.profit.return_rate : null;
  const verdict = !f ? "No forecast for today yet."
    : d.day_end === null ? `Too early to project the day: a usual ${wd} has only ${e ? Math.round(e.share_sales * 100) : "—"}% of its sales in by now.`
      : `Heading for about ${inr(d.day_end)}, ${f.high !== null && d.day_end > f.high ? "above" : f.low !== null && d.day_end < f.low ? "below" : "inside"} the forecast’s likely range.`;
  return (
    <div className={cn(card, "overflow-hidden")}>
      <div className={cn(pad, "grid gap-x-12 gap-y-5 pt-6 pb-5 md:grid-cols-[minmax(240px,320px)_minmax(0,1fr)]")}>
        <div>
          <div className="text-[13px] text-muted-foreground">Gross sales by {clock(d.hour, d.minute)}</div>
          <div className="mt-1 text-[34px] leading-none font-semibold tracking-[-0.03em] tabular-nums" data-slot="today-hero">{inr(t.sales)}</div>
          {keep != null && <div className="mt-1.5 text-[13px] text-muted-foreground tabular-nums" data-slot="today-net">Net {inr(t.sales * keep)} after expected returns</div>}
          {e && ahead !== null && (
            <p className="m-0 mt-3 text-[13.5px] tabular-nums" data-slot="today-pace">
              Expected by now {inr(e.sales)} · <b style={{ color: tone(ahead) }}>{signed(ahead)}</b>
            </p>
          )}
          {f && <ForecastStrip d={d} />}
        </div>
        <div className="min-w-0">
          <p className="m-0 text-[15px] leading-relaxed text-pretty" data-slot="today-verdict">{verdict}</p>
          <Running d={d} />
        </div>
      </div>
      <dl className="m-0 grid grid-cols-1 gap-px border-t bg-border sm:grid-cols-2 lg:grid-cols-4" data-slot="today-tiles">
        <Tile label="Orders" value={n(t.orders)} note={e ? `${n(e.orders)} expected by now` : ""} />
        <Tile label="Ad spend" value={inr(t.spend)} note={`Meta ${t.meta_spend == null ? "—" : inr(t.meta_spend)} · Google ${t.google_spend == null ? "—" : inr(t.google_spend)}`} />
        <Tile label="Contribution before ads" value={d.profit.contribution == null ? "—" : inr(d.profit.contribution)}
          note={d.profit.margin == null ? "Margin not known yet" : `${pct(d.profit.margin)} margin on net`} />
        <Tile label="Profit after ads" value={d.profit.profit == null ? "—" : inr(d.profit.profit)} color={tone(d.profit.profit)} note="estimate" />
      </dl>
    </div>
  );
}

function Tile({ label, value, note, color }: { label: string; value: string; note: string; color?: string }) {
  return (
    <div className={cn(pad, "bg-card py-4")} data-slot="today-tile">
      <dt className="text-[13px] text-muted-foreground">{label}</dt>
      <dd className="m-0 mt-1 text-[22px] font-semibold tracking-[-0.02em] tabular-nums" style={{ color }}>{value}</dd>
      <dd className="m-0 text-[12.5px] text-muted-foreground">{note}</dd>
    </div>
  );
}

/** Today's forecast as the model gives it (gross, returns, net), and its likely range with today so far and the day's end. */
function ForecastStrip({ d }: { d: TodayStory }) {
  const f = d.forecast!;
  const ranged = f.low != null && f.high != null && f.high > f.low;
  const top = Math.max(f.high ?? f.gross, d.today.sales, d.day_end ?? 0);
  const at = (v: number) => `${Math.min(100, Math.max(0, (v / top) * 100))}%`;
  return (
    <div className="mt-4" data-slot="today-forecast">
      <dl className="m-0 grid grid-cols-3 gap-2 text-[12px] tabular-nums" data-slot="today-forecast-figures">
        <div><dt className="text-muted-foreground">Forecast gross</dt><dd className="m-0 text-[14px] font-semibold">{inr(f.gross)}</dd></div>
        <div><dt className="text-muted-foreground">Returns{f.return_rate != null ? ` · ${pct(f.return_rate)}` : ""}</dt>
          <dd className="m-0 text-[14px] font-semibold">{f.net != null ? `−${inr(f.gross - f.net)}` : "—"}</dd></div>
        <div><dt className="text-muted-foreground">Forecast net</dt><dd className="m-0 text-[14px] font-semibold">{f.net != null ? inr(f.net) : "—"}</dd></div>
      </dl>
      {ranged && (
        <>
          <div className="relative mt-3 h-2 rounded-full bg-muted" role="img"
            aria-label={`Forecast gross ${inr(f.gross)}, likely ${inr(f.low!)} to ${inr(f.high!)}; ${inr(d.today.sales)} so far${d.day_end ? `; at this pace ${inr(d.day_end)}` : ""}`}>
            <i className="absolute inset-y-0 rounded-full bg-primary/20" style={{ left: at(f.low!), width: `calc(${at(f.high!)} - ${at(f.low!)})` }} />
            <i className="absolute inset-y-0 left-0 rounded-full bg-[var(--chart-1)]" style={{ width: at(d.today.sales) }} />
            <i className="absolute -inset-y-1 w-[3px] -translate-x-1/2 rounded-full bg-foreground" style={{ left: at(f.gross) }} />
            {d.day_end !== null && <i className="absolute -inset-y-1 w-[3px] -translate-x-1/2 rounded-full border border-foreground bg-card" style={{ left: at(d.day_end) }} />}
          </div>
          <ul className="m-0 mt-1.5 flex list-none flex-wrap gap-x-3 gap-y-0.5 p-0 text-[11.5px] tabular-nums text-muted-foreground">
            <li className="flex items-center gap-1"><span aria-hidden className="h-1.5 w-3 rounded-full bg-[var(--chart-1)]" />so far</li>
            <li className="flex items-center gap-1"><span aria-hidden className="h-2.5 w-[3px] rounded-full bg-foreground" />forecast</li>
            <li className="flex items-center gap-1"><span aria-hidden className="h-1.5 w-3 rounded-full bg-primary/20" />likely {inr(f.low!)}–{inr(f.high!)}</li>
            {d.day_end !== null && <li className="flex items-center gap-1"><span aria-hidden className="h-2.5 w-[3px] rounded-full border border-foreground" />at this pace</li>}
          </ul>
        </>
      )}
    </div>
  );
}

/** Today's running gross through the day against the forecast spread over a usual day, inside the forecast's range. */
function Running({ d }: { d: TodayStory }) {
  const e = d.expected, f = d.forecast;
  const nowX = d.hour + d.minute / 60;
  let cum = 0, exp = 0;
  const rows = [{ x: 0, today: 0 as number | null, expected: e ? 0 : null, band: [0, 0] as [number, number] | null }];
  for (let x = 0; x < 24; x++) {
    cum += d.hours[x]?.[0] ?? 0;
    exp += e?.hours[x] ?? 0;
    const share = f && e ? exp / f.gross : 0;
    rows.push({ x: x + 1, today: x + 1 <= Math.ceil(nowX) ? cum : null, expected: e ? exp : null, band: f?.low != null && f.high != null && e ? [f.low * share, f.high * share] : null });
  }
  const axis = niceTicks(0, Math.max(1, ...rows.flatMap((r) => [r.today ?? 0, r.expected ?? 0, r.band?.[1] ?? 0])));
  const config = { today: { label: "Today", color: "var(--chart-1)" }, expected: { label: "Expected", color: "var(--muted-foreground)" }, band: { label: "Forecast range", color: "var(--muted-foreground)" } };
  return (
    <div className="mt-3 min-w-0" data-slot="today-running">
      <ChartContainer config={config} className="aspect-auto h-[190px] w-full">
        <ComposedChart data={rows} margin={{ left: 0, right: 8, top: 6 }}>
          <CartesianGrid vertical={false} />
          <XAxis dataKey="x" type="number" domain={[0, 24]} ticks={[0, 6, 12, 18, 24]} tickFormatter={(x: number) => clock(x % 24)} tickLine={false} axisLine={false} />
          <YAxis tickLine={false} axisLine={false} width={52} domain={[axis.lo, axis.hi]} ticks={axis.ticks} tickFormatter={(v: number) => money(v).replace("+", "")} />
          <ChartTooltip content={<ChartTooltipContent labelFormatter={(_, p) => `By ${clock(Number(p?.[0]?.payload?.x ?? 0) % 24)}`}
            formatter={(v, name) => (
              <span className="flex w-full justify-between gap-4"><span className="text-muted-foreground">{config[name as keyof typeof config]?.label}</span>
                <span className="font-medium tabular-nums">{Array.isArray(v) ? `${inr(Number(v[0]))}–${inr(Number(v[1]))}` : inr(Number(v))}</span></span>
            )} />} />
          <Area dataKey="band" stroke="none" fill="var(--color-band)" fillOpacity={0.14} isAnimationActive={false} />
          <Line dataKey="expected" stroke="var(--color-expected)" strokeWidth={1.5} strokeDasharray="4 3" dot={false} isAnimationActive={false} />
          <Line dataKey="today" stroke="var(--color-today)" strokeWidth={2.25} dot={false} isAnimationActive={false} connectNulls={false} />
        </ComposedChart>
      </ChartContainer>
      <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-muted-foreground">
        <span className="flex items-center gap-1.5"><span aria-hidden className="h-0.5 w-4 rounded bg-[var(--chart-1)]" />Today, running total</span>
        <span className="flex items-center gap-1.5"><svg width="16" height="6" aria-hidden="true"><line x1="0" y1="3" x2="16" y2="3" style={{ stroke: "var(--muted-foreground)", strokeWidth: 1.5, strokeDasharray: "4 3" }} /></svg>Expected (forecast over a usual day)</span>
        <span className="flex items-center gap-1.5"><span aria-hidden className="h-2.5 w-4 rounded-[3px] bg-muted-foreground/15" />Forecast’s likely range</span>
      </div>
    </div>
  );
}

const GROUPS = [["meta", "Meta ads"], ["google", "Google ads"], ["unpaid", "Unpaid: organic, search, direct"]] as const;
const th = "py-1.5 pl-3 text-right font-normal whitespace-nowrap";
const td = "py-2 pl-3 text-right whitespace-nowrap";

export function Where({ d }: { d: TodayStory }) {
  return (
    <div className={cn(card, "overflow-hidden")}>
      <div className={cn(pad, "py-5")}><ByHour d={d} /></div>
      <div className={cn(pad, "border-t py-5")} data-slot="today-sources">
        <h3 className="m-0 text-[14px] font-semibold">Who paid for today’s visits and orders</h3>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full min-w-[620px] border-collapse text-[13.5px] tabular-nums">
            <thead><tr className="text-[12.5px] text-muted-foreground">
              <th scope="col" className="py-1.5 text-left font-normal">Source</th><th scope="col" className={th}>Ad spend</th><th scope="col" className={th}>Visits</th>
              <th scope="col" className={th}>Cost per visit</th><th scope="col" className={th}>Orders</th><th scope="col" className={th}>Sales credited</th><th scope="col" className={th}>Sales per ₹1</th>
            </tr></thead>
            <tbody>
              {GROUPS.map(([k, label]) => {
                const s = d.sources[k];
                return (
                  <tr key={k} className="border-t" data-slot="today-source-row">
                    <th scope="row" className="py-2 pr-2 text-left font-normal whitespace-nowrap">{label}</th>
                    <td className={td}>{s.spend == null ? "—" : inr(s.spend)}</td>
                    <td className={cn(td, "font-medium")}>{n(s.visits)}</td>
                    <td className={td}>{s.spend == null || !s.visits ? "—" : inr(s.spend / s.visits)}</td>
                    <td className={td}>{n(s.orders)}</td>
                    <td className={td}>{inr(s.sales)}</td>
                    <td className={td}>{s.spend ? `₹${(s.sales / s.spend).toFixed(2)}` : "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="m-0 mt-2 max-w-[80ch] text-[12px] text-muted-foreground">Orders and sales go to the last click, not to what each source caused. Unpaid visits are people who came without clicking an ad; ads also bring some of them back. Exchanges are left out.</p>
      </div>
      <div className={cn(pad, "border-t py-5")} data-slot="today-campaigns"><Campaigns d={d} /></div>
    </div>
  );
}

/** Today's sales hour by hour, with the forecast's expected sales for each hour. */
function ByHour({ d }: { d: TodayStory }) {
  const rows = Array.from({ length: 24 }, (_, x) => ({ x: clock(x), sales: x <= d.hour ? d.hours[x]?.[0] ?? 0 : null, expected: d.expected?.hours[x] ?? null }));
  const config = { sales: { label: "Today", color: "var(--chart-1)" }, expected: { label: "Expected", color: "var(--muted-foreground)" } };
  return (
    <div data-slot="today-hours">
      <h3 className="m-0 text-[14px] font-semibold">Gross sales each hour</h3>
      <p className="m-0 mt-0.5 mb-2 text-[12.5px] text-muted-foreground">Bars are today; the dashed line is what the forecast expects in each hour. The hour under way is still filling.</p>
      <ChartContainer config={config} className="aspect-auto h-[180px] w-full">
        <ComposedChart data={rows} margin={{ left: 0, right: 8, top: 6 }}>
          <CartesianGrid vertical={false} />
          <XAxis dataKey="x" tickLine={false} axisLine={false} interval={2} />
          <YAxis tickLine={false} axisLine={false} width={52} tickFormatter={(v: number) => money(v).replace("+", "")} />
          <ChartTooltip content={<ChartTooltipContent formatter={(v, name) => (
            <span className="flex w-full justify-between gap-4"><span className="text-muted-foreground">{config[name as keyof typeof config]?.label}</span><span className="font-medium tabular-nums">{inr(Number(v))}</span></span>
          )} />} />
          <Bar dataKey="sales" fill="var(--color-sales)" radius={[3, 3, 0, 0]} isAnimationActive={false} />
          <Line dataKey="expected" type="step" stroke="var(--color-expected)" strokeWidth={1.5} strokeDasharray="4 3" dot={false} isAnimationActive={false} />
        </ComposedChart>
      </ChartContainer>
    </div>
  );
}

function Campaigns({ d }: { d: TodayStory }) {
  const rows = d.campaigns;
  if (!rows.length) return <p className="m-0 text-[13.5px] text-muted-foreground">No campaign has spent or been credited an order yet today.</p>;
  return (
    <>
      <h3 className="m-0 text-[14px] font-semibold">Campaigns today</h3>
      <div className="mt-2 overflow-x-auto">
        <table className="w-full min-w-[560px] border-collapse text-[13.5px] tabular-nums">
          <thead><tr className="text-[12.5px] text-muted-foreground">
            <th scope="col" className="py-1.5 text-left font-normal">Campaign</th><th scope="col" className={th}>Spend</th><th scope="col" className={th}>Orders</th>
            <th scope="col" className={th}>Sales credited</th><th scope="col" className={th}>Sales per ₹1</th>
          </tr></thead>
          <tbody>
            {rows.map((c) => (
              <tr key={c.name} className="border-t" data-slot="today-campaign">
                <th scope="row" className="max-w-[320px] truncate py-2 pr-2 text-left font-normal" title={c.name}>{c.name}</th>
                <td className={td}>{c.spend == null ? "—" : inr(c.spend)}</td>
                <td className={td}>{c.orders}</td>
                <td className={td}>{inr(c.sales)}</td>
                <td className={td}>{c.spend ? `₹${(c.sales / c.spend).toFixed(2)}` : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="m-0 mt-2 text-[12px] text-muted-foreground">Meta campaigns by today’s spend, then orders credited to Google campaigns or to no campaign. Last-click credit: a campaign with no orders yet may still have helped. Sales credited count paid orders; cash-on-delivery orders show as ₹0 until paid.</p>
    </>
  );
}

/** Today's causal graph: how the money became visits, how visits became gross sales (an identity, so each funnel step's
 * ₹ share of the gap is exact and the visits share splits exactly by source), the order mix beside it, and the modelled
 * profit after ads. Each box is today against a usual same weekday by now, with the range of earlier days. */
type Fmt = "inr" | "pct" | "n";
type Spec = { id: string; row: number; col: number; label: string; fmt: Fmt; extra?: (x: DriverNode, d: TodayStory) => string | null; dashed?: boolean };
const SPECS: Spec[] = [
  { id: "meta_spend", row: 0, col: 0, label: "Meta ad spend", fmt: "inr" },
  { id: "google_spend", row: 0, col: 1, label: "Google ad spend", fmt: "inr", extra: (x) => (x.through != null ? `to ${clock(x.through)}: its latest hour is still arriving` : null) },
  { id: "demand", row: 0, col: 2, label: "Demand", fmt: "n", dashed: true },
  { id: "meta_cpm", row: 1, col: 0, label: "Meta: cost per 1,000 impressions", fmt: "inr", extra: (x) => (x.imps != null ? `${n(x.imps)} impressions${to(x)}` : null) },
  { id: "google_cpm", row: 1, col: 1, label: "Google: cost per 1,000 impressions", fmt: "inr", extra: (x) => (x.imps != null ? `${n(x.imps)} impressions${to(x)}` : null) },
  { id: "meta_ctr", row: 2, col: 0, label: "Meta: link-click rate", fmt: "pct", extra: (x, d) => perClick(x, d.drivers!.nodes.meta_cpm) },
  { id: "google_ctr", row: 2, col: 1, label: "Google: click rate", fmt: "pct", extra: (x, d) => perClick(x, d.drivers!.nodes.google_cpm) },
  { id: "meta_visits", row: 3, col: 0, label: "Visits from Meta ads", fmt: "n", extra: (_, d) => `${n(d.sources.meta.orders)} ${d.sources.meta.orders === 1 ? "order" : "orders"}, last click` },
  { id: "google_visits", row: 3, col: 1, label: "Visits from Google ads", fmt: "n", extra: (_, d) => `${n(d.sources.google.orders)} ${d.sources.google.orders === 1 ? "order" : "orders"}, last click` },
  { id: "unpaid_visits", row: 3, col: 2, label: "Unpaid visits", fmt: "n", extra: (_, d) => `${n(d.sources.unpaid.orders)} ${d.sources.unpaid.orders === 1 ? "order" : "orders"}, last click` },
  { id: "visits", row: 4, col: 1, label: "Site visits", fmt: "n" },
  { id: "view_rate", row: 5, col: 0, label: "Product-view rate (of visits)", fmt: "pct" },
  { id: "cart_rate", row: 5, col: 1, label: "Add-to-cart rate (of viewers)", fmt: "pct" },
  { id: "order_rate", row: 5, col: 2, label: "Cart-to-order rate", fmt: "pct" },
  { id: "new_share", row: 6, col: 0, label: "New customers (of orders)", fmt: "pct", extra: (x, d) => share(x, d) },
  { id: "order_value", row: 6, col: 1, label: "Order value", fmt: "inr", extra: (_, d) => `${n(d.today.orders)} orders` },
  { id: "cod_share", row: 7, col: 2, label: "Cash on delivery (of orders)", fmt: "pct", extra: (x, d) => share(x, d) },
  { id: "discount_rate", row: 7, col: 0, label: "Discounts (of sales)", fmt: "pct", extra: (x, d) => (x.today != null ? `${inr(x.today * d.today.sales)} off` : null) },
  { id: "sales", row: 7, col: 1, label: "Gross sales", fmt: "inr", extra: (_, d) => (d.expected ? `forecast pace ${inr(d.expected.sales)}` : null) },
  { id: "contribution", row: 8, col: 1, label: "Contribution before ads", fmt: "inr", extra: (_, d) => (d.profit.margin != null ? `${pct(d.profit.margin)} margin, ${pct(d.profit.return_rate ?? 0)} returns, est.` : null) },
  { id: "spend", row: 8, col: 2, label: "Ad spend", fmt: "inr", extra: () => "Meta + Google" },
  { id: "profit", row: 9, col: 1, label: "Profit after ads", fmt: "inr", extra: () => "estimate" },
];
// [from, to, dashed]: solid = adds up or multiplies out exactly; dashed = causes, size not measured
const EDGES: Array<[string, string, boolean?]> = [
  ["meta_spend", "meta_cpm"], ["meta_cpm", "meta_ctr"], ["meta_ctr", "meta_visits", true],
  ["google_spend", "google_cpm"], ["google_cpm", "google_ctr"], ["google_ctr", "google_visits", true],
  ["demand", "unpaid_visits", true],
  ["meta_visits", "visits"], ["google_visits", "visits"], ["unpaid_visits", "visits"],
  ["visits", "view_rate"], ["view_rate", "cart_rate"], ["cart_rate", "order_rate"], ["order_rate", "order_value"],
  ["new_share", "order_value", true], ["order_value", "sales"],
  ["discount_rate", "sales", true], ["cod_share", "contribution", true],
  ["sales", "contribution"], ["contribution", "profit"], ["spend", "profit"],
];
export const STEP_LABEL: Record<FunnelId, string> = { visits: "Site visits", view_rate: "Product-view rate", cart_rate: "Add-to-cart rate", order_rate: "Cart-to-order rate", order_value: "Order value" };
function perClick(ctr: DriverNode, cpm: DriverNode | undefined): string | null {
  const cpc = (c: number | null | undefined, r: number | null | undefined) => (c != null && r ? c / 1000 / r : null);
  const t = cpc(cpm?.today, ctr.today), u = cpc(cpm?.usual, ctr.usual);
  return t == null ? null : `${n(ctr.clicks)} clicks · ₹${t.toFixed(1)} a click${u != null ? `, usual ₹${u.toFixed(1)}` : ""}`;
}
const share = (x: DriverNode, d: TodayStory) => (x.today != null ? `${n(x.today * d.today.orders)} of ${n(d.today.orders)} orders` : null);
const to = (x: DriverNode) => (x.through != null ? ` · to ${clock(x.through)}` : "");
const fmt = (v: number | null | undefined, f: Fmt) => (v == null ? "—" : f === "inr" ? inr(v) : f === "pct" ? pct(v) : n(v));
const outside = (x: DriverNode | null | undefined) => (x?.today == null || x.lo == null || x.hi == null ? 0 : x.today > x.hi ? 1 : x.today < x.lo ? -1 : 0);

function compare(s: Spec, x: DriverNode): string {
  if (x.usual == null) return "";
  return `usual ${fmt(x.usual, s.fmt)}${x.lo != null && x.hi != null ? ` (${fmt(x.lo, s.fmt)}–${fmt(x.hi, s.fmt)})` : ""}`;
}

/** What a box's range covers: the last same weekdays for volumes and spend, the middle 90% of earlier days for rates. */
function scope(x: DriverNode, d: TodayStory, wd: string): string {
  return x.scope === "weekday" ? `every one of the last ${d.drivers?.weekdays ?? 8} ${wd}s` : `the middle 90% of the last ${d.drivers?.days ?? 56} days`;
}
// clearly outside: past the range's edge by a tenth or more, so a box barely over its edge isn't an action
const clear = (x: DriverNode | undefined) => {
  const o = outside(x);
  return o !== 0 && Math.abs(x!.today! / (o > 0 ? x!.hi! : x!.lo! || 1) - 1) >= 0.1 ? o : 0;
};

/** The gap to a usual weekday in one line, and the graph (layered lists on a phone). */
export function Why({ d, g, wd }: { d: TodayStory; g: Gap; wd: string }) {
  const usualSales = d.drivers?.nodes.sales?.usual ?? null;
  const top = g.steps?.slice().sort((a, b) => Math.abs(b.effect) - Math.abs(a.effect))[0];
  const gap = usualSales === null ? null : d.today.sales - usualSales;
  return (
    <div className={card}>
      <div className={cn(pad, "pt-5 pb-3")}>
        <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1" data-slot="today-why-brief">
          <span className="text-[15px] font-medium">Against a usual {wd} by now:{" "}
            <span className="tabular-nums" style={{ color: tone(gap) }}>{gap === null ? "—" : signed(gap)}</span></span>
          {top ? <span className="text-[13px] text-muted-foreground">Biggest: {top.label.toLowerCase()} <span className="tabular-nums" style={{ color: tone(top.effect) }}>{signed(top.effect)}</span></span>
            : g.why && <span className="text-[13px] text-muted-foreground">{g.why}</span>}
        </div>
        <Legend />
      </div>
      {d.drivers ? (
        <>
          <div className="px-2 pb-3 max-md:hidden" data-slot="today-graph"><TodayGraph d={d} /></div>
          <div className="md:hidden" data-slot="today-graph-list"><GraphList d={d} /></div>
        </>
      ) : <p className={cn(pad, "m-0 pb-5 text-[13.5px] text-muted-foreground")}>The graph’s numbers aren’t in yet.</p>}
    </div>
  );
}

/** How the graph's boxes are read. */
export function GraphNotes({ d, wd }: { d: TodayStory; wd: string }) {
  return (
    <>
        Usual = the last {d.expected?.days.length ?? 4} {wd}s by this minute. Ranges in brackets: volumes and spend over the last{" "}
        {d.drivers?.weekdays ?? 8} {wd}s, rates over the middle 90% of the last {d.drivers?.days ?? 56} days. Gross sales = visits ×
        product-view rate × add-to-cart rate × cart-to-order rate × order value, so those ₹ shares add up to the gap to a usual {wd},
        and the visits share splits by source. Ad delivery comes from the hourly ad tables, over their complete hours; spend, delivery
        and the order mix get no ₹ share, because how much they move sales isn’t measured. The bottom three are ₹ of profit:
        margin × net − ad spend, net being gross less expected returns.
    </>
  );
}

function Legend() {
  const line = (dash?: string) => <svg width="20" height="8" aria-hidden="true" className="shrink-0"><line x1="0" y1="4" x2="20" y2="4" style={{ stroke: "var(--muted-foreground)", strokeWidth: 1.5, strokeDasharray: dash }} /></svg>;
  return (
    <ul className="m-0 mt-3 flex list-none flex-wrap items-center gap-x-4 gap-y-1 p-0 text-[12px] text-muted-foreground">
      <li className="flex items-center gap-1.5">{line()}adds up or multiplies out exactly</li>
      <li className="flex items-center gap-1.5">{line("4 3")}causes, size not measured</li>
      <li className="flex items-center gap-1.5"><span aria-hidden className="size-2.5 rounded-sm border-2 border-[var(--success)]" />added to today</li>
      <li className="flex items-center gap-1.5"><span aria-hidden className="size-2.5 rounded-sm border-2 border-[var(--signal)]" />took from today</li>
      <li className="flex items-center gap-1.5"><span aria-hidden className="rounded bg-[var(--warning-soft,#fdf0d5)] px-1 text-[10.5px] font-semibold text-[var(--warning,#a15c00)]">!</span>outside the usual range</li>
    </ul>
  );
}

const W = 236, COLS = [12, 277, 542];
const H = 60, ROW = 86; // two lines a box; the third (impressions, clicks, orders) shows on hover and tap
type Placed = Spec & { x: number; y: number; node: DriverNode | null };

function placed(d: TodayStory): Placed[] {
  const nodes = d.drivers?.nodes ?? {};
  return SPECS.map((s) => ({ ...s, x: COLS[s.col], y: 8 + s.row * ROW, node: s.id === "demand" ? null : nodes[s.id] ?? null }));
}

function lines(p: Placed, d: TodayStory): { value: string; cmp: string; extra: string | null } {
  if (p.id === "demand") return { value: "not measured", cmp: "festivals, payday, interest", extra: "moves every source, ads included" };
  const x = p.node;
  if (!x) return { value: "—", cmp: "", extra: null };
  return { value: fmt(x.today, p.fmt), cmp: compare(p, x), extra: p.extra?.(x, d) ?? null };
}

function TodayGraph({ d }: { d: TodayStory }) {
  const [picked, setPicked] = useState<string | null>(null);
  const ps = placed(d), at = new Map(ps.map((p) => [p.id, p]));
  const steps = d.drivers?.steps ?? [];
  const top = Math.max(0, ...steps.map((s) => Math.abs(s.effect)));
  const main = steps.find((s) => top > 0 && Math.abs(s.effect) === top)?.id;
  const sel = picked ? at.get(picked) : null;
  const height = 8 + 10 * ROW - (ROW - H) + 8;
  return (
    <div>
      <svg viewBox={`0 0 790 ${height}`} role="group" aria-label="Today's causal graph" style={{ display: "block", width: "100%", maxWidth: 860, height: "auto", margin: "0 auto" }}>
        <defs><marker id="today-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="var(--muted-foreground)" /></marker></defs>
        {EDGES.map(([a, b, dashed], i) => {
          const p = at.get(a)!, q = at.get(b)!;
          const same = p.y === q.y;
          // arrows that meet at a box come in side by side, so each stays readable
          const lean = Math.sign(p.x - q.x) * W / 4;
          const x1 = same ? (p.x < q.x ? p.x + W : p.x) : p.x + W / 2 - lean, y1 = same ? p.y + H / 2 : p.y + H;
          const x2 = same ? (p.x < q.x ? q.x : q.x + W) : q.x + W / 2 + lean, y2 = same ? q.y + H / 2 : q.y;
          const my = (y1 + y2) / 2;
          return <path key={i} d={same ? `M${x1},${y1} L${x2},${y2}` : `M${x1},${y1} C${x1},${my} ${x2},${my} ${x2},${y2}`} fill="none" markerEnd="url(#today-arrow)"
            style={{ stroke: "var(--muted-foreground)", strokeWidth: 1.3, strokeDasharray: dashed ? "4 3" : undefined, opacity: dashed ? 0.55 : 0.75 }} />;
        })}
        {ps.map((p) => {
          const x = p.node, eff = x?.effect ?? null, out = outside(x) !== 0;
          const l = lines(p, d), hot = p.id === main;
          const key = (ev: KeyboardEvent) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); setPicked(p.id); } };
          return (
            <g key={p.id} data-slot="today-node" data-id={p.id} data-main={hot || undefined} data-outside={out || undefined} role="button" tabIndex={0} aria-pressed={picked === p.id}
              aria-label={`${p.label}: ${l.value}${l.cmp ? `, ${l.cmp}` : ""}${l.extra ? `, ${l.extra}` : ""}${eff != null ? `, ${signed(eff)} of the gap` : ""}${out ? ", outside the usual range" : ""}`}
              className="cursor-pointer outline-none focus-visible:[&>rect]:stroke-[var(--ring)]" onClick={() => setPicked(p.id)} onKeyDown={key}>
              <title>{`${p.label}: ${l.value}${l.cmp ? ` · ${l.cmp}` : ""}${l.extra ? ` · ${l.extra}` : ""}`}</title>
              <rect x={p.x} y={p.y} width={W} height={H} rx={8}
                style={{ fill: p.dashed ? "transparent" : "var(--card)", stroke: picked === p.id ? "var(--ring)" : eff != null && Math.round(eff) !== 0 ? tone(eff) : "var(--border)",
                  strokeWidth: picked === p.id || hot ? 2.5 : 1.3, strokeDasharray: p.dashed ? "4 3" : undefined }} />
              <text x={p.x + 10} y={p.y + 17} style={{ fill: "var(--muted-foreground)", fontSize: 11.5 }}>{p.label}</text>
              <text x={p.x + 10} y={p.y + 36} style={{ fill: "var(--foreground)", fontSize: 15, fontWeight: 600 }}>{l.value}
                {eff != null && <tspan dx="8" style={{ fill: tone(eff), fontSize: 12.5, fontWeight: 600 }}>{signed(eff)}</tspan>}
              </text>
              {out && <g aria-hidden><rect x={p.x + W - 22} y={p.y + 7} width={14} height={14} rx={3} style={{ fill: "var(--warning-soft, #fdf0d5)" }} />
                <text x={p.x + W - 15} y={p.y + 18} textAnchor="middle" style={{ fill: "var(--warning, #a15c00)", fontSize: 11, fontWeight: 700 }}>!</text></g>}
              {l.cmp && <text x={p.x + 10} y={p.y + 53} style={{ fill: out ? "var(--warning, #a15c00)" : "var(--muted-foreground)", fontSize: 11, fontWeight: out ? 600 : 400 }}>{l.cmp}</text>}
                          </g>
          );
        })}
      </svg>
      {sel && (() => { const l = lines(sel, d); return (
        <p className={cn(pad, "m-0 mt-1 text-[13px]")} data-slot="today-node-detail" aria-live="polite">
          <b>{sel.label}</b>: {l.value}{l.cmp ? ` · ${l.cmp}` : ""}{l.extra ? ` · ${l.extra}` : ""}{sel.node?.effect != null ? ` · ${signed(sel.node.effect)} of today’s gap to a usual day` : ""}
        </p>); })()}
    </div>
  );
}

const LAYERS: Array<[string, number[]]> = [["Ad delivery", [0, 1, 2]], ["Visits", [3, 4]], ["Funnel", [5, 6]], ["Order mix and sales", [7]], ["Profit", [8, 9]]];

/** The same graph as layered lists, for screens too narrow for the drawing. */
function GraphList({ d }: { d: TodayStory }) {
  const ps = placed(d);
  return (
    <div className="space-y-4 px-4 pb-5">
      {LAYERS.map(([title, rows]) => (
        <section key={title} aria-label={title}>
          <h3 className="m-0 text-[12.5px] font-semibold text-muted-foreground">{title}</h3>
          <ul className="m-0 mt-1 list-none divide-y p-0">
            {ps.filter((p) => rows.includes(p.row)).sort((a, b) => a.row - b.row || a.col - b.col).map((p) => {
              const l = lines(p, d), eff = p.node?.effect ?? null, out = outside(p.node) !== 0;
              return (
                <li key={p.id} className="py-2 text-[13px]" data-slot="today-list-node">
                  <div className="flex items-baseline justify-between gap-3"><span className="text-muted-foreground">{p.label}</span>
                    <span className="font-semibold tabular-nums">{l.value}{eff != null && <span className="ml-2 text-[12px]" style={{ color: tone(eff) }}>{signed(eff)}</span>}</span></div>
                  {l.cmp && <div className={cn("text-[12px]", out ? "font-medium text-[var(--warning,#a15c00)]" : "text-muted-foreground")}>{l.cmp}{out ? " · outside the usual range" : ""}</div>}
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </div>
  );
}

/** How much the rest of the day needs, and the exact what-ifs the split gives; spend and discounts stay unknown. */
export function Rest({ d, g }: { d: TodayStory; g: Gap }) {
  const f = d.forecast, e = d.expected, t = d.today;
  const usualRest = f && e ? f.gross * (1 - e.share_sales) : null;
  const need = (target: number | null) => (target == null ? null : Math.max(0, target - t.sales));
  const unknown = [
    ["If we spent more or less on ads?", "Today’s data can’t say: budgets follow demand, so spend and sales move together whatever spend does. At about 50 orders a day no single campaign change can be proven either.", "switch all paid ads off in states holding about a fifth of orders for at least 4 weeks, and compare their orders with the rest."],
    ["If we gave smaller or bigger discounts?", "Today’s data can’t say: offers run when demand is expected to move anyway.", "show a 10-point offer to a random half of visitors for 4 weeks (a 5-point offer is too small to see at this volume)."],
  ];
  return (
    <div className={cn(card, "grid grid-cols-1 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]")}>
      <div className={cn(pad, "min-w-0 py-5")} data-slot="today-rest">
        <h3 className="m-0 text-[14px] font-semibold">The rest of today</h3>
        {f ? (
          <ul className="m-0 mt-2 list-none space-y-1.5 p-0 text-[13.5px] tabular-nums">
            {t.sales >= f.gross
              ? <li>Today has already passed the forecast ({inr(f.gross)}).</li>
              : <li>To reach the forecast ({inr(f.gross)}) the rest of today needs <b>{inr(need(f.gross) ?? 0)}</b> more.</li>}
            {f.low != null && (t.sales >= f.low
              ? <li>Today has already passed the forecast’s low ({inr(f.low)}).</li>
              : <li>To reach the forecast’s low ({inr(f.low)}) it needs <b>{inr(need(f.low) ?? 0)}</b> more.</li>)}
            {usualRest != null && <li className="text-muted-foreground">The forecast expects {inr(usualRest)} after this time ({Math.round((1 - e!.share_sales) * 100)}% of the day still to come).</li>}
          </ul>
        ) : <p className="m-0 mt-1 text-[13.5px] text-muted-foreground">No forecast for today yet.</p>}
        {g.steps && (
          <>
            <h3 className="m-0 mt-5 text-[14px] font-semibold">Sales by now if one step had been as on a usual {weekday(d.day)}</h3>
            <ul className="m-0 mt-2 list-none space-y-1 p-0 text-[13.5px] tabular-nums" data-slot="today-whatif">
              {g.steps.map((s) => (
                <li key={s.id} className="flex justify-between gap-4"><span>{s.label} as usual</span><span>{inr(t.sales - s.effect)} <span style={{ color: tone(-s.effect) }}>({signed(-s.effect)})</span></span></li>
              ))}
            </ul>
            <p className="m-0 mt-1.5 text-[12px] text-muted-foreground">Exact: each line changes one step of today’s funnel and keeps the rest as it is.</p>
          </>
        )}
      </div>
      <div className={cn(pad, "border-t py-5 lg:border-t-0 lg:border-l")} data-slot="today-unknown">
        <h3 className="m-0 text-[14px] font-semibold">Not answerable from today’s data</h3>
        <ul className="m-0 list-none divide-y p-0">
          {unknown.map(([q, why, how]) => (
            <li key={q} className="py-3 text-[13.5px] last:pb-0">
              <div className="flex items-start justify-between gap-3"><span className="font-medium">{q}</span><Pill tone="muted">Unknown</Pill></div>
              <p className="m-0 mt-1 text-muted-foreground">{why}</p>
              <p className="m-0 mt-1 text-muted-foreground">How to find out: {how}</p>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

const LOOK: Record<FunnelId, string> = {
  visits: "Check ad delivery first: campaigns paused, budgets spent out, or a source sending fewer visits than usual.",
  view_rate: "Check where the ads and the home page land people: fewer visitors are opening a product.",
  cart_rate: "Check product pages, prices and stock on today’s best sellers.",
  order_rate: "Check checkout and payments: a failing step shows here first.",
  order_value: "Check discounts and the product mix in today’s orders.",
};

/** Boxes of today's graph clearly outside their usual range, worth a look: a platform bringing fewer visits (with its
 * impression cost when that is up too), impressions costing more, more cash-on-delivery orders. Shared with the Today tab. */
export function flags(d: TodayStory): Array<{ key: string; title: string; text: string; act: string }> {
  const nodes = d.drivers?.nodes ?? {}, wd = weekday(d.day), out: Array<{ key: string; title: string; text: string; act: string }> = [];
  for (const [g, who] of [["google", "Google"], ["meta", "Meta"]] as const) {
    const v = nodes[`${g}_visits`], cpm = nodes[`${g}_cpm`];
    const dearer = cpm?.today != null && cpm.usual ? cpm.today / cpm.usual - 1 : 0;
    if (v && clear(v) < 0) {
      out.push({ key: `${g}_visits`, title: `${who} is bringing fewer visits`, act: `Check ${who} budgets, bids and delivery before reading today’s sales as demand.`,
        text: `${who} brought ${n(v.today)} visits by now, below ${scope(v, d, wd)} (${n(v.lo)}–${n(v.hi)})${dearer >= 0.2 ? `, while paying ${inr(cpm!.today!)} per 1,000 impressions against a usual ${inr(cpm!.usual!)}` : ""}.` });
    } else if (cpm && clear(cpm) > 0) {
      out.push({ key: `${g}_cpm`, title: `${who} impressions cost more`, act: "Check bids, budgets and auction competition before adding spend there.",
        text: `${who} is paying ${inr(cpm.today!)} per 1,000 impressions, above ${scope(cpm, d, wd)} (${inr(cpm.lo!)}–${inr(cpm.hi!)}).` });
    }
  }
  const cod = nodes.cod_share;
  if (cod && clear(cod) > 0) out.push({ key: "cod_share", title: "More cash-on-delivery orders", act: "They return more often than prepaid ones, and the profit estimate assumes the usual return rate.",
    text: `Cash-on-delivery orders are ${pct(cod.today!)} of today’s orders, above ${scope(cod, d, wd)} (${pct(cod.lo!)}–${pct(cod.hi!)}).` });
  return out;
}

export type NowItem = { key: string; title: string; text: string; tag: string; tone: "green" | "amber" | "muted" };

/** What to look at now: the step that took most from today, boxes clearly outside their range, and campaigns that spent
 * with nothing credited yet. Display only; shared with the Today tab. */
export function nowItems(d: TodayStory, g: Gap): NowItem[] {
  // a step is worth acting on only when it took a tenth or more of what was expected by now
  const usualSales = d.drivers?.nodes.sales?.usual;
  const worst = g.steps?.filter((s) => usualSales && s.effect <= -0.1 * usualSales).sort((a, b) => a.effect - b.effect)[0];
  const idle = d.campaigns.filter((c) => (c.spend ?? 0) >= 1000 && c.orders === 0);
  const items: NowItem[] = [];
  if (worst) items.push({ key: `step_${worst.id}`, title: `${worst.label} took ${signed(worst.effect).replace("−", "")} from today against a usual ${weekday(d.day)}`, text: LOOK[worst.id], tag: "Exact arithmetic", tone: "green" });
  for (const f of flags(d)) items.push({ key: f.key, title: f.title, text: `${f.text} ${f.act}`, tag: "Outside the usual range", tone: "amber" });
  if (idle.length) items.push({ key: "idle", title: `${idle.length === 1 ? idle[0].name : `${idle.length} Meta campaigns`} spent ${inr(idle.reduce((a, c) => a + (c.spend ?? 0), 0))} with no order yet`, text: `${idle.length > 1 ? `${idle.slice(0, 3).map((c) => c.name).join(", ")}${idle.length > 3 ? "…" : ""}. ` : ""}Watch ${idle.length === 1 ? "it" : "them"} through the afternoon before acting: one day is too little to judge a campaign.`, tag: "Last click", tone: "amber" });
  return items;
}
