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
