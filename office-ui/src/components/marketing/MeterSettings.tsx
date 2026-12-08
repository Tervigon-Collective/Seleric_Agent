import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { botsApi, type MeterSettings } from "../../api/bots";
import { useMeterStore } from "../../stores/meter";

/** D-281: the campaign meter's window, cut points and the spend below which nothing is graded. */
export function MeterSettingsDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const [value, setValue] = useState<MeterSettings | null>(null);
  const [defaults, setDefaults] = useState<MeterSettings | null>(null);
  const [version, setVersion] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!open) return;
    setError(null);
    botsApi.meterSettings().then((r) => { setValue(r.value); setDefaults(r.defaults); setVersion(r.version); })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [open]);
  const set = (k: keyof MeterSettings, pct = false) => (e: { target: { value: string } }) =>
    setValue((v) => v && { ...v, [k]: e.target.value === "" ? NaN : Number(e.target.value) / (pct ? 100 : 1) });
  const save = async () => {
    if (!value) return;
    setBusy(true);
    setError(null);
    try {
      const r = await botsApi.saveMeterSettings(version, value);
      setValue(r.value); setVersion(r.version);
      await Promise.all([useMeterStore.getState().load("campaign"), useMeterStore.getState().load("ad")]);
      onOpenChange(false);
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };
  const pct = (v: number) => (Number.isFinite(v) ? Math.round(v * 100) : "");
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Campaign meter</DialogTitle>
          <DialogDescription>Each Meta campaign (and ad) is graded by profit per rupee spent against all of them over the same days. The lowest share is Bad, the highest Good, the rest Average.</DialogDescription>
        </DialogHeader>
        {value ? (
          <div className="grid grid-cols-2 gap-4">
            <label className="col-span-2 flex flex-col gap-1.5 text-sm font-medium">Days to compare (7–60)
              <Input type="number" min={7} max={60} value={Number.isFinite(value.days) ? value.days : ""} onChange={set("days")} />
            </label>
            <label className="flex flex-col gap-1.5 text-sm font-medium">Bad below (%)
              <Input type="number" min={1} max={98} value={pct(value.low)} onChange={set("low", true)} />
            </label>
            <label className="flex flex-col gap-1.5 text-sm font-medium">Good above (%)
              <Input type="number" min={2} max={99} value={pct(value.high)} onChange={set("high", true)} />
            </label>
            <label className="col-span-2 flex flex-col gap-1.5 text-sm font-medium">Minimum spend to grade (₹ in the window)
              <Input type="number" min={0} value={Number.isFinite(value.min_spend) ? value.min_spend : ""} onChange={set("min_spend")} />
              <span className="text-xs font-normal text-muted-foreground">Below this a campaign shows "Too little spend to grade", so a small test cannot move the lines.</span>
            </label>
            {defaults && <p className="col-span-2 m-0 text-xs text-muted-foreground">Default: {defaults.days} days, bad below {pct(defaults.low)}%, good above {pct(defaults.high)}%, ₹{defaults.min_spend.toLocaleString("en-IN")} minimum.</p>}
          </div>
        ) : !error && <p className="text-sm text-muted-foreground">Loading…</p>}
        {error && <p role="alert" className="m-0 text-sm text-destructive">{error}</p>}
        <DialogFooter>
          {defaults && <Button variant="ghost" className="mr-auto" onClick={() => setValue(defaults)}>Use defaults</Button>}
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button disabled={!value || busy} onClick={() => void save()}>{busy ? "Saving…" : "Save"}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
