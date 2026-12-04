import { useEffect, useState, type FormEvent } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { monitoringApi, type PlanBody, type PlanDecision, type PlanInput, type PlanView } from "../../api/monitoring";
import { formatValue } from "./format";

const inr = (v: number | null | undefined) => formatValue(v, "INR");
const REPLY = { approve: "approves", veto: "refuses", needs_evidence: "needs evidence" } as const;
const ended = (s: string) => (s.endsWith(".") ? s : `${s}.`);

function Outcome({ decision }: { decision: PlanDecision }) {
  const { best, wanted } = decision;
  const stops = wanted.replies.filter((r) => r.reply !== "approve");
  return (
    <section aria-label="Best plan" className="flex min-w-0 flex-col gap-1.5 text-sm">
      <h4 className="m-0 text-sm font-semibold">Best plan every department accepts</h4>
      {best.changes.length > 0 ? (
        <>
          <ul className="m-0 grid list-none gap-0.5 p-0">
            {best.changes.map((c) => (
              <li key={c.owner} className="flex gap-2">
                <span className="min-w-0 truncate">{c.step === "raise" ? "Raise" : "Cut"} {c.name}</span>
                <span className="ml-auto shrink-0 tabular-nums">{inr(Math.abs(c.spend_per_day))} a day</span>
              </li>
            ))}
          </ul>
          <p className="m-0 text-xs text-muted-foreground">Expected profit over the test: {inr(best.profit)} (bad case {inr(best.adverse)}).</p>
        </>
      ) : <p className="m-0">Change nothing.</p>}
      {stops.map((r) => <p key={r.role} className="m-0 text-xs text-[var(--warning)]">{r.role} {REPLY[r.reply]} for a more profitable plan: {ended(r.reason)}</p>)}
    </section>
  );
}

/** Feasibility, eligibility and evidence are separate questions: a plan can be worth doing and still not be ours to apply. */
export function Answers({ body }: { body: PlanBody }) {
  const { any, eligible } = body;
  const rows: [string, string][] = [
    ["Goal", { feasible: "The best plan reaches the goal.", none_among_compared: `None of the ${any.search.compared} plans compared reaches the goal.`, insufficient_evidence: "Not known yet: figures are missing." }[any.feasibility]],
    ["Can be applied", eligible.best.changes.length > 0 ? `${eligible.best.changes.length} changes are within every limit. ${body.applied_by}` : `Nothing by Seleric. ${body.applied_by}`],
    ["Evidence", `An estimate: ${body.evidence_quality.why}.${body.evidence_quality.missing.length ? ` Missing figures: ${body.evidence_quality.missing.length}.` : ""}`],
  ];
  return (
    <dl className="m-0 grid content-start gap-x-3 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
      {rows.map(([k, v]) => <div key={k} className="contents"><dt className="text-muted-foreground">{k}</dt><dd className="m-0">{v}</dd></div>)}
    </dl>
  );
}

export function PlanInputs({ inputs, onSaved, bare = false }: { inputs: PlanInput[]; onSaved: (v: PlanView) => void; bare?: boolean }) {
  const [key, setKey] = useState(inputs[0]?.key ?? "");
  const [form, setForm] = useState({ value: "", as_of: new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" }), for_date: "", entered_by: "", source: "" });
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const chosen = inputs.find((i) => i.key === key);
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const save = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      onSaved(await monitoringApi.addPlanInput({ ...form, key, value: Number(form.value), for_date: chosen?.dated ? form.for_date : null }));
      setForm((f) => ({ ...f, value: "" }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the figure");
    } finally {
      setSaving(false);
    }
  };
  const state = (i: PlanInput) => {
    if (i.dated) return i.entries.length ? i.entries.map((e) => `${e.for_date}: ${formatValue(e.value, i.unit)}${e.current ? "" : " (out of date)"}`).join(" · ") : "not entered";
    return i.value === null ? "not entered" : `${formatValue(i.value, i.unit)} on ${i.as_of}${i.current ? "" : " · out of date"}`;
  };
  const fields = (
    <>
      <ul className="my-1.5 grid list-none gap-1 p-0 text-xs">
        {inputs.map((i) => (
          <li key={i.key} className="flex flex-wrap gap-x-2">
            <span>{i.label} <span className="text-muted-foreground">({i.owner})</span></span>
            <span className={i.current ? "ml-auto tabular-nums" : "ml-auto text-[var(--warning)] tabular-nums"}>{state(i)}</span>
          </li>
        ))}
      </ul>
      {chosen && chosen.people.length === 0
        ? <p className="m-0 text-xs text-muted-foreground">Nobody is set up to enter {chosen.owner} figures yet (PLAN_INPUT_OWNERS).</p> : null}
      <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => void save(e)}>
        <div className="grid gap-1"><Label htmlFor="plan-key">Figure</Label>
          <NativeSelect id="plan-key" value={key} onChange={(e) => { setKey(e.target.value); setForm((f) => ({ ...f, entered_by: "" })); }}>{inputs.map((i) => <option key={i.key} value={i.key}>{i.label}</option>)}</NativeSelect></div>
        {chosen?.dated && <div className="grid gap-1"><Label htmlFor="plan-for">Balance on</Label>
          <Input id="plan-for" type="date" required value={form.for_date} onChange={set("for_date")} className="w-40" /></div>}
        <div className="grid gap-1"><Label htmlFor="plan-value">Value</Label>
          <Input id="plan-value" type="number" step="any" required value={form.value} onChange={set("value")} className="w-36" /></div>
        <div className="grid gap-1"><Label htmlFor="plan-date">True on</Label>
          <Input id="plan-date" type="date" required value={form.as_of} onChange={set("as_of")} className="w-40" /></div>
        <div className="grid gap-1"><Label htmlFor="plan-person">Entered by</Label>
          <NativeSelect id="plan-person" required value={form.entered_by} onChange={set("entered_by")}><option value="">Choose</option>{chosen?.people.map((n) => <option key={n}>{n}</option>)}</NativeSelect></div>
        <div className="grid gap-1"><Label htmlFor="plan-source">Source</Label>
          <Input id="plan-source" required minLength={3} placeholder="Bank statement" value={form.source} onChange={set("source")} className="w-44" /></div>
        <Button type="submit" variant="outline" disabled={saving || !chosen?.people.length}>{saving ? "Saving…" : "Save"}</Button>
      </form>
      {chosen?.help && <p className="mt-1 mb-0 text-xs text-muted-foreground">{chosen.help}</p>}
      {error && <p role="alert" className="mt-1 mb-0 text-xs text-destructive">{error}</p>}
    </>
  );
  if (bare) return <div className="text-sm">{fields}</div>;
  return (
    <details className="text-sm" open={inputs.some((i) => !i.current)}>
      <summary className="cursor-pointer font-medium">Figures entered by hand</summary>
      {fields}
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
  const left = body?.any.goal.remaining;
  const share = body?.meta_share;
  return (
    <section aria-label="Business plan" className="flex min-w-0 flex-col gap-3 rounded-xl border bg-card p-3">
      <header className="flex flex-wrap items-center gap-2">
        <h3 className="m-0 text-sm font-semibold">Business plan{body ? `: ${inr(body.goal.net_sales)} a day` : ""}</h3>
        <Badge variant="secondary">Record only, nothing is applied</Badge>
        {body && <span className="ml-auto text-xs text-muted-foreground">Data to {body.data_until} · review on {body.review_on}</span>}
      </header>
      {error && <p role="alert" className="m-0 text-sm text-destructive">{error}</p>}
      {view && !body && <p className="m-0 text-sm text-muted-foreground">No plan yet.</p>}
      {body && left && share && (
        <>
          <p className="m-0 text-sm">
            If nothing changes, net sales stay near {inr(body.no_change.sales_per_day.central)} a day (recent weeks {inr(body.no_change.sales_per_day.low)} to {inr(body.no_change.sales_per_day.high)}).{" "}
            {(left.sales > 0 || left.profit > 0) && <>Still short after the best plan: <strong>{inr(left.sales)} of sales and {body.bridge.company_profit === null && "at least "}{inr(left.profit)} of profit a day</strong>{body.bridge.company_profit === null && ", before overhead"}. </>}
            {body.any.next && <>Next: <strong>{body.any.next.owner}</strong>, because {ended(body.any.next.why)}</>}
          </p>
          <div className="grid gap-4 md:grid-cols-2"><Answers body={body} /><Outcome decision={body.any} /></div>
          <p className="m-0 text-sm">
            Meta ads: {{ met: "on track for the profit asked of them.", short: `${inr(share.shortfall)} a month short of the profit asked of them.`, needs_evidence: "no monthly budget and profit target is entered, so whether they do enough is unknown." }[share.verdict]}
            {share.cpa != null && ` An order costs ${inr(share.cpa)} in ads and breaks even at ${inr(share.break_even_cpa)}.`}
          </p>
          <ul className="m-0 grid gap-0.5 pl-4 text-xs text-muted-foreground">
            {body.no_change.not_approved.length > 0 && <li>The goal&apos;s dates and accounting basis are not approved yet, so no result can be certified.</li>}
            {body.any.search.left_out.length > 0 && <li>Not compared: {body.any.search.left_out.join(", ")}.</li>}
            {body.omitted.map((o) => <li key={o.name + o.why}>{o.name}: {o.why}.</li>)}
            {body.assumptions.map((a) => <li key={a}>{a}</li>)}
          </ul>
        </>
      )}
      {view && <PlanInputs inputs={view.inputs} onSaved={setView} />}
    </section>
  );
}
