/** Number formats and axis steps for the Today tab's live analysis. */

/** An axis on round steps (₹5k, ₹10k, ₹25k, ₹50k…) that covers lo..hi in about four. */
export function niceTicks(from: number, to: number): { lo: number; hi: number; ticks: number[] } {
  const rough = (to - from) / 4 || 1;
  const mag = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((m) => m >= rough)!;
  const lo = Math.floor(from / step) * step, hi = Math.ceil(to / step) * step;
  return { lo, hi, ticks: Array.from({ length: Math.round((hi - lo) / step) + 1 }, (_, i) => lo + i * step) };
}

export const rupees = (v: number) => `₹${Math.round(v).toLocaleString("en-IN")}`;

/** ₹ on an axis: ₹950, ₹5.6k, ₹1.5L. */
export function money(v: number): string {
  const a = Math.abs(v), s = v < 0 ? "−" : v > 0 ? "+" : "";
  const one = (v: number) => v.toFixed(1).replace(/\.0$/, ""); // ₹90k, not ₹90.0k
  if (a >= 100000) return `${s}₹${one(a / 100000)}L`;
  if (a >= 1000) return `${s}₹${one(a / 1000)}k`;
  return `${s}₹${Math.round(a)}`;
}

export const inr = (v: number) => `${v < 0 ? "−" : ""}${rupees(Math.abs(v))}`;
export const signed = (v: number) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${rupees(Math.abs(v))}`;
export const tone = (v: number | null | undefined) => (v == null || Math.round(v) === 0 ? "var(--muted-foreground)" : v > 0 ? "var(--success)" : "var(--signal)");
