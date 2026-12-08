import { cn } from "cn";
import type { Band, MeterEntity, PeerMeter } from "../../api/bots";
import { meterPosition } from "../../stores/meter";

/** D-281 Bad / Average / Good, from modelled profit per rupee against every Meta campaign (or ad) in the window. */
export const BAND: Record<Band, { label: string; text: string; fill: string }> = {
  bad: { label: "Bad", text: "text-[var(--danger)]", fill: "bg-[var(--signal)]" },
  average: { label: "Average", text: "text-muted-foreground", fill: "bg-muted-foreground/45" },
  good: { label: "Good", text: "text-[var(--success)]", fill: "bg-[var(--success)]" },
};

export const perRupee = (v: number) => `${v < 0 ? "−" : "+"}₹${Math.abs(v).toFixed(2)} per ₹`;

/** How the mix reads on a −100 to 100 dial: good pulls right, bad pulls left, average stays put. */
export function campaignScore(good: number, average: number, bad: number): number {
  const n = good + average + bad;
  return n ? ((good - bad) / n) * 100 : 0;
}

const ARC = { bad: "#fa3b2f", average: "#fce605", good: "#07920a" } as const;
const GAUGE = { cx: 160, cy: 152, r: 112, stroke: 34 };

function gaugePoint(value: number, radius: number): [number, number] {
  const angle = Math.PI * (1 - (value + 100) / 200);
  return [GAUGE.cx + radius * Math.cos(angle), GAUGE.cy - radius * Math.sin(angle)];
}

function arc(from: number, to: number): string {
  const [x0, y0] = gaugePoint(from, GAUGE.r);
  const [x1, y1] = gaugePoint(to, GAUGE.r);
  return `M ${x0.toFixed(2)} ${y0.toFixed(2)} A ${GAUGE.r} ${GAUGE.r} 0 0 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
}

function Face({ tone }: { tone: "good" | "average" | "bad" }) {
  const color = tone === "average" ? "#e0b000" : ARC[tone];
  const mouth = tone === "good" ? "M9.2 16.2c1.6 2.2 8 2.2 9.6 0" : tone === "bad" ? "M9.2 18.2c1.6-2.2 8-2.2 9.6 0" : "M9.5 16.6h9";
  return (
    <svg width="28" height="28" viewBox="0 0 28 28" aria-hidden="true">
      <circle cx="14" cy="14" r="11.5" fill="none" stroke={color} strokeWidth="1.7" />
      <circle cx="10.2" cy="12" r="1.15" fill={color} /><circle cx="17.8" cy="12" r="1.15" fill={color} />
      <path d={mouth} fill="none" stroke={color} strokeWidth="1.7" strokeLinecap="round" />
    </svg>
  );
}

/** Semicircle dial for the live mix: red to 0, yellow to 40, green to 100, needle on the score. */
export function DistributionGauge({ good, average, bad }: { good: number; average: number; bad: number }) {
  const score = Math.max(-100, Math.min(100, campaignScore(good, average, bad)));
  const angle = Math.PI * (1 - (score + 100) / 200);
  const ux = Math.cos(angle), uy = -Math.sin(angle), px = -uy, py = ux;
  const at = (along: number, side: number) => `${(GAUGE.cx + ux * along + px * side).toFixed(2)},${(GAUGE.cy + uy * along + py * side).toFixed(2)}`;
  const tip = GAUGE.r - GAUGE.stroke / 2 - 6;
  const needle = [at(tip, 0), at(tip * 0.7, 3.4), at(16, 8), at(16, -8), at(tip * 0.7, -3.4)].join(" ");
  const rows = [
    ["good", "Good", good],
    ["average", "Average", average],
    ["bad", "Bad", bad],
  ] as const;
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
      <svg viewBox="0 0 320 192" className="h-auto w-full max-w-[300px] shrink-0" role="img"
        aria-label={`Campaign score ${score.toFixed(2)} percent`}>
        <path d={`${arc(-100, -50)} ${arc(-50, 0)}`} stroke={ARC.bad} strokeWidth={GAUGE.stroke} fill="none" />
        <path d={arc(0, 40)} stroke={ARC.average} strokeWidth={GAUGE.stroke} fill="none" />
        <path d={arc(40, 100)} stroke={ARC.good} strokeWidth={GAUGE.stroke} fill="none" />
        {[-100, -80, -60, -40, -20, 0, 20, 40, 60, 80, 100].map((mark) => {
          const [x, y] = gaugePoint(mark, GAUGE.r - GAUGE.stroke / 2 - 20);
          return <text key={mark} x={x} y={y} textAnchor="middle" dominantBaseline="central" className="fill-muted-foreground" fontSize="7.5">{mark}</text>;
        })}
        <polygon points={needle} className="fill-foreground/75" />
        <circle cx={GAUGE.cx} cy={GAUGE.cy} r="10" className="fill-foreground/85" />
        <text x={GAUGE.cx} y={GAUGE.cy + 28} textAnchor="middle" className="fill-muted-foreground" fontSize="12">{score.toFixed(2)} %</text>
      </svg>
      <ul className="m-0 flex min-w-[148px] flex-1 list-none flex-col justify-center gap-4 p-0">
        {rows.map(([tone, label, count]) => (
          <li key={tone} className="flex items-center justify-between gap-4">
            <span>
              <span className="block text-[12.5px] leading-4 text-muted-foreground">{label}</span>
              <span className="block text-[18px] leading-6 font-medium tabular-nums text-foreground">{count}</span>
            </span>
            <Face tone={tone} />
          </li>
        ))}
      </ul>
    </div>
  );
}

const REASON: Record<NonNullable<MeterEntity["reason"]>, string> = { low_spend: "Too little spend to grade", too_few: "Too few campaigns to compare" };

/** The window and basis in words, so a "Reduce" beside "Average" can be explained (different windows). */
export function meterBasis(m: PeerMeter): string {
  const days = m.settings.days;
  return `profit per ₹ over the last ${days} days, against all live Meta ${m.level === "ad" ? "ads" : "campaigns"}`;
}

/** One campaign's or ad's place: a three-part bar with its marker, its band and its profit per rupee. */
export function BandMeter({ e, m, className }: { e: MeterEntity; m: PeerMeter; className?: string }) {
  const graded = (m.entities ?? []).filter((x) => x.band);
  const lo = Math.min(...graded.map((x) => x.per_rupee)), hi = Math.max(...graded.map((x) => x.per_rupee));
  if (!e.band || !m.cuts) {
    return <span className={cn("text-[12px] text-muted-foreground", className)} title={meterBasis(m)}>{e.reason ? REASON[e.reason] : "—"}</span>;
  }
  const at = meterPosition(e.per_rupee, m.cuts, lo, hi);
  return (
    <span className={cn("flex min-w-0 flex-col gap-1", className)} title={`${perRupee(e.per_rupee)} · ${meterBasis(m)}`}
      aria-label={`${BAND[e.band].label}: ${perRupee(e.per_rupee)}`}>
      <span className="relative flex h-1.5 w-full max-w-[140px] gap-px overflow-visible">
        {(["bad", "average", "good"] as Band[]).map((b) => <i key={b} className={cn("block h-full flex-1 first:rounded-l-full last:rounded-r-full", BAND[b].fill, b !== e.band && "opacity-25")} />)}
        <u aria-hidden className="absolute -top-[3px] h-3 w-0.5 rounded bg-foreground" style={{ left: `calc(${at * 100}% - 1px)` }} />
      </span>
      <span className="text-[12px] tabular-nums"><b className={cn("font-semibold", BAND[e.band].text)}>{BAND[e.band].label}</b> <span className="text-muted-foreground">{perRupee(e.per_rupee)}</span></span>
    </span>
  );
}
