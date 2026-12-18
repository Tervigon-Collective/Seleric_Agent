import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { botsApi, type TodaySettings } from "../../api/bots";
import { useTodaySettingsStore } from "../../stores/todaySettings";

/** Daily net-sales goal and rolling-average window for the Today progress bar. */
export function TodaySettingsDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const [value, setValue] = useState<TodaySettings | null>(null);
  const [defaults, setDefaults] = useState<TodaySettings | null>(null);
  const [version, setVersion] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!open) return;
    setError(null);
    botsApi.todaySettings().then((r) => { setValue(r.value); setDefaults(r.defaults); setVersion(r.version); })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [open]);
  const set = (k: keyof TodaySettings) => (e: { target: { value: string } }) =>
    setValue((v) => v && { ...v, [k]: e.target.value === "" ? NaN : Number(e.target.value) });
  const save = async () => {
    if (!value) return;
    setBusy(true);
    setError(null);
    try {
      const r = await botsApi.saveTodaySettings(version, value);
      setValue(r.value); setVersion(r.version);
      useTodaySettingsStore.getState().adopt(r.value, r.version);
      onOpenChange(false);
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };
  const num = (v: number) => (Number.isFinite(v) ? v : "");
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Today</DialogTitle>
          <DialogDescription>
            The daily net-sales goal drives the progress bar and “% of today&apos;s goal”. The average window labels the rolling average under net sales.
          </DialogDescription>
        </DialogHeader>
        {value ? (
          <div className="grid gap-4">
            <label className="flex flex-col gap-1.5 text-sm font-medium">Daily net-sales goal (₹)
              <Input type="number" min={1} step={1000} value={num(value.daily_goal_net_sales)} onChange={set("daily_goal_net_sales")} />
            </label>
            <label className="flex flex-col gap-1.5 text-sm font-medium">Average window (days, 7–90)
              <Input type="number" min={7} max={90} value={num(value.avg_days)} onChange={set("avg_days")} />
            </label>
            {defaults && (
              <p className="m-0 text-xs text-muted-foreground">
                Default: ₹{defaults.daily_goal_net_sales.toLocaleString("en-IN")} a day, {defaults.avg_days}-day average (from hot_path.yaml).
              </p>
            )}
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
