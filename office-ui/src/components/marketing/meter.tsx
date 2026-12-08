import { cn } from "cn";
import type { Band, MeterEntity, PeerMeter } from "../../api/bots";
import { meterPosition } from "../../stores/meter";

/** D-281 Bad / Average / Good, from modelled profit per rupee against every Meta campaign (or ad) in the window. */
export const BAND: Record<Band, { label: string; text: string; fill: string; stroke: string }> = {
  bad: { label: "Bad", text: "text-[var(--danger)]", fill: "bg-[var(--signal)]", stroke: "stroke-[var(--signal)]" },
  average: { label: "Average", text: "text-[var(--warning)]", fill: "bg-[var(--warning)]", stroke: "stroke-[var(--warning)]" },
  good: { label: "Good", text: "text-[var(--success)]", fill: "bg-[var(--success)]", stroke: "stroke-[var(--success)]" },
};
const ORDER: Band[] = ["bad", "average", "good"];

export const perRupee = (v: number) => `${v < 0 ? "−" : "+"}₹${Math.abs(v).toFixed(2)} per ₹`;
const rupees = (v: number) => `${v < 0 ? "−" : "+"}₹${Math.abs(v).toFixed(2)}`;

const REASON: Record<NonNullable<MeterEntity["reason"]>, string> = { low_spend: "Too little spend to grade", too_few: "Too few campaigns to compare" };

/** The window and basis in words, so a "Reduce" beside "Average" can be explained (different windows). */
export function meterBasis(m: PeerMeter): string {
  const s = m.settings;
  return `profit per ₹ over the last ${s.days} days: Good makes ${s.good_at > 0 ? `${rupees(s.good_at)} or more` : "money"}, Bad loses more than ₹${Math.abs(s.bad_below).toFixed(2)} per ₹`;
}

function bandOf(v: number, cuts: { low: number; high: number }): Band {
  return v < cuts.low ? "bad" : v >= cuts.high ? "good" : "average";
}

/** Where the needle goes: the value placed among everyone graded (each band a third of the dial, edges = cut points). */
function place(v: number, m: PeerMeter): number {
  const graded = (m.entities ?? []).filter((x) => x.band).map((x) => x.per_rupee);
  return meterPosition(v, m.cuts!, Math.min(v, ...graded), Math.max(v, ...graded));
}

/** All live campaigns as one: total modelled profit over total spend, the account's own reading on the same dial. */
export function pooled(entities: MeterEntity[]): number | null {
  const spend = entities.reduce((a, e) => a + e.spend, 0);
  return spend > 0 ? entities.reduce((a, e) => a + e.profit, 0) / spend : null;
}

const SIZE = {
  lg: { w: 240, r: 92, stroke: 26, ticks: true },
  xs: { w: 60, r: 23, stroke: 7, ticks: false },
  md: { w: 132, r: 50, stroke: 14, ticks: false },
  sm: { w: 88, r: 34, stroke: 10, ticks: false },
} as const;

/**
 * One gauge for every meter: a semicircle in three bands (Bad, Average, Good: each a third), the needle at ``at`` (0–1).
 * ``edges`` labels the two band edges (the cut points) on the large dial.
 */
export function Gauge({ at, band, size = "md", edges, label }: {
  at: number; band: Band; size?: keyof typeof SIZE; edges?: [string, string]; label: string;
}) {
  const s = SIZE[size];
  const cx = s.w / 2, cy = s.r + s.stroke / 2 + 2, h = cy + (size === "lg" ? 22 : 8);
  const point = (p: number, r: number) => [cx + r * Math.cos(Math.PI * (1 - p)), cy - r * Math.sin(Math.PI * (1 - p))] as const;
  const arc = (a: number, b: number) => {
    const [x0, y0] = point(a, s.r), [x1, y1] = point(b, s.r);
    return `M ${x0.toFixed(2)} ${y0.toFixed(2)} A ${s.r} ${s.r} 0 0 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
  };
  const gap = 0.006;
  const p = Math.min(1, Math.max(0, at));
  const [tx, ty] = point(p, s.r - s.stroke / 2 - (size === "sm" || size === "xs" ? 2 : 4));
  const ang = Math.PI * (1 - p), nx = -Math.sin(ang), ny = -Math.cos(ang), base = { lg: 6, md: 3.6, sm: 2.6, xs: 2 }[size];
  const needle = `${tx.toFixed(2)},${ty.toFixed(2)} ${(cx + nx * base).toFixed(2)},${(cy + ny * base).toFixed(2)} ${(cx - nx * base).toFixed(2)},${(cy - ny * base).toFixed(2)}`;
  return (
    <svg viewBox={`0 0 ${s.w} ${h}`} width={s.w} height={h} role="img" aria-label={label} className="size-auto shrink-0 overflow-visible">
      {ORDER.map((b, i) => (
        <path key={b} d={arc(i / 3 + (i ? gap : 0), (i + 1) / 3 - (i < 2 ? gap : 0))} fill="none" strokeWidth={s.stroke}
          className={cn(BAND[b].stroke, b !== band && "opacity-35")} />
      ))}
      {s.ticks && edges && [1 / 3, 2 / 3].map((e, i) => {
        const [x, y] = point(e, s.r + s.stroke / 2 + 10);
        return <text key={e} x={x} y={y} textAnchor={i ? "start" : "end"} dominantBaseline="central" fontSize="10" className="fill-muted-foreground">{edges[i]}</text>;
      })}
      <polygon points={needle} className="fill-foreground" />
      <circle cx={cx} cy={cy} r={base + (size === "lg" ? 3 : 1.5)} className="fill-foreground" />
    </svg>
  );
}

/** One campaign's or ad's gauge with its band and profit per rupee; ungraded ones say why. */
export function EntityGauge({ e, m, size = "sm", className }: { e: MeterEntity; m: PeerMeter; size?: "xs" | "sm" | "md"; className?: string }) {
  if (!e.band || !m.cuts) {
    return <span className={cn("text-[12px] text-muted-foreground", className)} title={meterBasis(m)}>{e.reason ? REASON[e.reason] : "—"}</span>;
  }
  return (
    <span className={cn("flex items-end", size === "xs" ? "gap-1.5" : "gap-2", className)} title={`${perRupee(e.per_rupee)} · ${meterBasis(m)}`}>
      <Gauge at={place(e.per_rupee, m)} band={e.band} size={size} label={`${BAND[e.band].label}: ${perRupee(e.per_rupee)}`} />
      <span className={cn("leading-tight tabular-nums", size === "xs" ? "text-[11.5px]" : "pb-0.5 text-[12px]")}>
        <b className={cn("block font-semibold", BAND[e.band].text)}>{BAND[e.band].label}</b>
        <span className="text-muted-foreground">{rupees(e.per_rupee)}/₹</span>
      </span>
    </span>
  );
}

function Face({ tone }: { tone: Band }) {
  const mouth = tone === "good" ? "M9.2 16.2c1.6 2.2 8 2.2 9.6 0" : tone === "bad" ? "M9.2 18.2c1.6-2.2 8-2.2 9.6 0" : "M9.5 16.6h9";
  return (
    <svg width="26" height="26" viewBox="0 0 28 28" aria-hidden="true" className={BAND[tone].text}>
      <circle cx="14" cy="14" r="11.5" fill="none" stroke="currentColor" strokeWidth="1.7" />
      <circle cx="10.2" cy="12" r="1.15" fill="currentColor" /><circle cx="17.8" cy="12" r="1.15" fill="currentColor" />
      <path d={mouth} fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
    </svg>
  );
}

/** The On track dial: the live campaigns pooled (total profit ÷ total spend) on the same dial as each campaign, with the
 * counts in each band beside it. */
export function SummaryGauge({ entities, m }: { entities: MeterEntity[]; m: PeerMeter }) {
  const v = pooled(entities);
  const n = { good: 0, average: 0, bad: 0 };
  for (const e of entities) if (e.band) n[e.band] += 1;
  if (v == null || !m.cuts) return null;
  const band = bandOf(v, m.cuts);
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
      <div className="flex flex-col items-center">
        <Gauge at={place(v, m)} band={band} size="lg" edges={[rupees(m.cuts.low), rupees(m.cuts.high)]}
          label={`All live campaigns: ${BAND[band].label}, ${perRupee(v)}`} />
        <div className="-mt-1 text-center text-[13px] tabular-nums">
          <b className={cn("font-semibold", BAND[band].text)}>{BAND[band].label}</b> <span className="text-muted-foreground">all live · {perRupee(v)}</span>
        </div>
      </div>
      <ul className="m-0 flex min-w-[140px] flex-1 list-none flex-col gap-3 p-0" aria-label="Campaigns by band">
        {(["good", "average", "bad"] as const).map((b) => (
          <li key={b} className="flex items-center justify-between gap-4">
            <span><span className="block text-[12.5px] leading-4 text-muted-foreground">{BAND[b].label}</span>
              <span className="block text-[18px] leading-6 font-medium tabular-nums text-foreground">{n[b]}</span></span>
            <Face tone={b} />
          </li>
        ))}
      </ul>
    </div>
  );
}
