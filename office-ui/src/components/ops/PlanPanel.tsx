import { useEffect, useState, type FormEvent } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { monitoringApi, type PlanBody, type PlanDecision, type PlanInput, type PlanOption, type PlanView } from "../../api/monitoring";
import { formatValue } from "./format";

const inr = (v: number | null | undefined) => formatValue(v, "INR");
const REPLY = { approve: "approves", veto: "refuses", needs_evidence: "needs evidence" } as const;
const ended = (s: string) => (s.endsWith(".") ? s : `${s}.`);

function Changes({ option }: { option: PlanOption }) {
  return (
    <ul className="m-0 grid list-none gap-0.5 p-0">
      {option.changes.map((c) => (
        <li key={c.campaign_id} className="flex gap-2">
          <span className="min-w-0 truncate">{c.step === "raise" ? "Raise" : "Cut"} {c.name}</span>
          <span className="ml-auto shrink-0 tabular-nums">{inr(c.spend_per_day)} a day</span>
        </li>
      ))}
    </ul>
  );
}

function Outcome({ title, decision }: { title: string; decision: PlanDecision }) {
  const { best, wanted } = decision;
  const stops = wanted.replies.filter((r) => r.reply !== "approve");
  return (
    <section aria-label={title} className="flex min-w-0 flex-col gap-1.5 text-sm">
      <h4 className="m-0 text-sm font-semibold">{title}</h4>
      {best.changes.length > 0 ? (
        <>
          <Changes option={best} />
          <p className="m-0 text-xs text-muted-foreground">Expected profit over the test: {inr(best.profit)} (bad case {inr(best.adverse)}).</p>
        </>
      ) : <p className="m-0">Change nothing.</p>}
      {stops.map((r) => <p key={r.role} className="m-0 text-xs text-[var(--warning)]">{r.role} {REPLY[r.reply]} for a larger plan: {ended(r.reason)}</p>)}
      {decision.left_out > 0 && <p className="m-0 text-xs text-muted-foreground">{decision.left_out} smaller campaigns were not compared.</p>}
    </section>
  );
}

function MetaShare({ body }: { body: PlanBody }) {
  const { share, meters } = body.a06;
  return (
    <details className="text-sm">
      <summary className="cursor-pointer font-medium">Meta ads against its history and its share of the goal</summary>
      <p className="my-1.5">
        {share.meets_share === null ? "Unknown whether Meta does enough: its monthly budget and profit target are not entered."
          : share.meets_share ? "At today's costs Meta meets its assigned share." : `At today's costs Meta falls ${inr(share.shortfall)} a month short of its profit target.`}
        {share.company_sales_short_if_met ? ` Even with Meta on target the company would be ${inr(share.company_sales_short_if_met)} a day short on sales.` : ""}
        {share.cpa != null && ` An order costs ${inr(share.cpa)} in ads and breaks even at ${inr(share.break_even_cpa)}.`}
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-xs tabular-nums">
          <thead><tr className="border-b text-left text-muted-foreground"><th className="py-1 font-normal">Last 7 days</th><th className="font-normal">Now</th><th className="font-normal">Usual</th><th className="font-normal">Against history</th><th className="font-normal">Against goal</th></tr></thead>
          <tbody>
            {meters.map((m) => {
              const show = (v: number | null) => formatValue(v, m.unit, m.unit === "multiple" ? "multiple" : null);
              return (
                <tr key={m.id} className="border-b last:border-b-0">
                  <th scope="row" className="py-1 text-left font-normal">{m.label}</th>
                  <td>{show(m.value)}</td><td>{show(m.normal)}</td>
                  <td>{m.vs_normal.band ?? (m.reason ? "Not enough data" : "–")}</td><td>{m.vs_goal.band ?? "–"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </details>
  );
}

function Inputs({ inputs, onSaved }: { inputs: PlanInput[]; onSaved: (v: PlanView) => void }) {
  const [key, setKey] = useState(inputs[0]?.key ?? "");
  const [value, setValue] = useState("");
  const [asOf, setAsOf] = useState(() => new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" }));
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const chosen = inputs.find((i) => i.key === key);
  const save = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      onSaved(await monitoringApi.addPlanInput({ key, value: Number(value), as_of: asOf }));
      setValue("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the figure");
    } finally {
      setSaving(false);
    }
  };
  return (
    <details className="text-sm" open={inputs.some((i) => !i.current)}>
      <summary className="cursor-pointer font-medium">Figures entered by hand</summary>
      <ul className="my-1.5 grid list-none gap-1 p-0 text-xs">
        {inputs.map((i) => (
          <li key={i.key} className="flex flex-wrap gap-x-2">
            <span>{i.label} <span className="text-muted-foreground">({i.owner})</span></span>
            <span className={i.current ? "ml-auto tabular-nums" : "ml-auto text-[var(--warning)] tabular-nums"}>
              {i.value === null ? "not entered" : `${formatValue(i.value, i.unit)} on ${i.as_of}${i.current ? "" : " · out of date"}`}
            </span>
          </li>
        ))}
      </ul>
      <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => void save(e)}>
        <div className="grid gap-1"><Label htmlFor="plan-key">Figure</Label>
          <NativeSelect id="plan-key" value={key} onChange={(e) => setKey(e.target.value)}>{inputs.map((i) => <option key={i.key} value={i.key}>{i.label}</option>)}</NativeSelect></div>
        <div className="grid gap-1"><Label htmlFor="plan-value">Value</Label>
          <Input id="plan-value" type="number" step="any" required value={value} onChange={(e) => setValue(e.target.value)} className="w-36" /></div>
        <div className="grid gap-1"><Label htmlFor="plan-date">True on</Label>
          <Input id="plan-date" type="date" required value={asOf} onChange={(e) => setAsOf(e.target.value)} className="w-40" /></div>
        <Button type="submit" variant="outline" disabled={saving}>{saving ? "Saving…" : "Save"}</Button>
      </form>
      {chosen?.help && <p className="mt-1 mb-0 text-xs text-muted-foreground">{chosen.help}</p>}
      {error && <p role="alert" className="mt-1 mb-0 text-xs text-destructive">{error}</p>}
    </details>
  );
}

/** The company goal, the best plan every department accepts, and what is still missing. A record only. */
export function PlanPanel() {
  const [view, setView] = useState<PlanView | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    monitoringApi.plan().then((v) => { if (!cancelled) setView(v); }, (e) => { if (!cancelled) setError(e instanceof Error ? e.message : "Could not load the plan"); });
    return () => { cancelled = true; };
  }, []);
  const body = view?.plan?.body;
  const left = body?.decision.goal.remaining;
  return (
    <section aria-label="Business plan" className="flex min-w-0 flex-col gap-3 rounded-xl border bg-card p-3">
      <header className="flex flex-wrap items-center gap-2">
        <h3 className="m-0 text-sm font-semibold">Business plan{body ? `: ${inr(body.goal.net_sales_per_day)} a day` : ""}</h3>
        <Badge variant="secondary">Record only, nothing is applied</Badge>
        {body && <span className="ml-auto text-xs text-muted-foreground">Data to {body.data_until} · review on {body.review_on}</span>}
      </header>
      {error && <p role="alert" className="m-0 text-sm text-destructive">{error}</p>}
      {view && !body && <p className="m-0 text-sm text-muted-foreground">No plan yet. One is made every hour.</p>}
      {body && left && (
        <>
          <p className="m-0 text-sm">
            Net sales average {inr(body.position.net_sales_per_day)} a day over 7 days ({inr(body.position.net_sales_per_day_28d)} over 28).{" "}
            {body.decision.goal.reached ? "The best plan reaches the goal."
              : body.decision.goal.reached === null ? "Whether the best plan reaches the goal is not known yet."
              : <><strong>No plan compared reaches the goal.</strong> Still short after the best one: {inr(left.sales)} of sales and {body.gap.profit_is_minimum ? "at least " : ""}{inr(left.profit)} of profit a day{left.cash ? `, and ${inr(left.cash)} of cash` : ""}.</>}
            {body.decision.next && <> Next: <strong>{body.decision.next.owner}</strong>, because {ended(body.decision.next.why)}</>}
          </p>
          <div className="grid gap-4 md:grid-cols-2">
            <Outcome title="Within today's budget rules" decision={body.within_rules} />
            <Outcome title="If the budget cap were lifted" decision={body.decision} />
          </div>
          <MetaShare body={body} />
          <ul className="m-0 grid gap-0.5 pl-4 text-xs text-muted-foreground">{body.assumptions.map((a) => <li key={a}>{a}</li>)}</ul>
        </>
      )}
      {view && <Inputs inputs={view.inputs} onSaved={setView} />}
    </section>
  );
}
