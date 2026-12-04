import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { MeterView } from "../../api/bots";
import { formatValue } from "../ops/format";

const HEAD = "h-auto py-[7px] text-xs font-semibold text-muted-foreground";
const REASON: Record<string, string> = { input_missing: "no data source", too_few_orders: "too few orders", data_stale: "data is late", unsupported_scope: "not available here", no_spend: "no spend", no_data: "no data" };
const bad = (band: string | null) => (band === "Bad" || band === "Critical" ? "font-semibold text-[var(--warning)]" : "");

/** Every Meta metric against the goal and against its own history. */
export function MeterTable({ view }: { view: MeterView }) {
  const show = (v: number | null, unit: string) => formatValue(v, unit, unit === "multiple" ? "multiple" : null);
  return (
    <section aria-label="Meta ads metrics" className="mt-7">
      <h3 className="m-0 mb-1 text-sm font-bold">Meta ads against the goal and its history</h3>
      <Table className="text-[13px] tabular-nums">
        <TableHeader><TableRow className="hover:bg-transparent">
          <TableHead className={`${HEAD} pl-0`}>Metric</TableHead><TableHead className={`${HEAD} text-right`}>Now</TableHead>
          <TableHead className={`${HEAD} text-right @max-xl/detail:hidden`}>Usual</TableHead><TableHead className={HEAD}>Against goal</TableHead><TableHead className={HEAD}>Against usual</TableHead>
        </TableRow></TableHeader>
        <TableBody>
          {view.entities.flatMap((e) => e.meters).map((m) => (
            <TableRow key={m.id}>
              <TableCell className="pl-0 whitespace-normal">{m.label}</TableCell><TableCell className="text-right">{show(m.value, m.unit)}</TableCell>
              <TableCell className="text-right @max-xl/detail:hidden">{show(m.normal, m.unit)}</TableCell>
              <TableCell className={bad(m.vs_goal)}>{m.vs_goal ?? "–"}</TableCell>
              <TableCell className={bad(m.vs_normal)}>{m.vs_normal ?? (m.reason ? REASON[m.reason] ?? m.reason : "–")}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {view.worst_campaigns.length > 0 && (
        <p className="mt-2 mb-0 text-[13px]">Losing most: {view.worst_campaigns.map((c) => `${c.name} (${formatValue(c.profit, "INR")})`).join(", ")}.</p>
      )}
    </section>
  );
}
