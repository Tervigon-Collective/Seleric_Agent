import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { botsApi, type AdChangeRequest, type BotCreative } from "../../api/bots";
import { POLL_MS } from "../../stores/bots";
import { AlertIcon } from "../icons";

const STATUS: Record<AdChangeRequest["status"], string> = {
  previewed: "Waiting", executing: "Running", executed: "Done on Meta", failed: "Failed", expired: "Expired", rejected: "Rejected",
  unconfirmed: "Sent, not confirmed — check Ads Manager",
};

/** D-267: the uploaded image or video, so nobody approves an ad they have not seen. */
function CreativePreview({ botId, file }: { botId: string; file: BotCreative }) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let made: string | null = null;
    botsApi.creativeUrl(botId, file.key).then((u) => { made = u; setUrl(u); }).catch(() => setFailed(true));
    return () => { if (made) URL.revokeObjectURL(made); };
  }, [botId, file.key]);
  const label = `${file.filename} (${(file.size_bytes / (1024 * 1024)).toFixed(1)} MB)`;
  if (failed || !url) return <p className="m-0 text-xs text-muted-foreground">{failed ? `Could not load ${label}` : `Loading ${label}…`}</p>;
  return (
    <figure className="m-0">
      {file.content_type.startsWith("video/")
        ? <video src={url} controls preload="metadata" className="max-h-56 max-w-xs rounded-lg border" aria-label={label} />
        : <img src={url} alt={label} className="max-h-56 max-w-xs rounded-lg border object-contain" />}
      <figcaption className="text-xs text-muted-foreground">{label}</figcaption>
    </figure>
  );
}

/** D-262: Meta changes this bot filed. A named approver runs or rejects each one; the MCP re-checks its guardrails
 * against live values at approval. No login yet (B9): the name is recorded, not verified. */
export function PendingChanges({ botId }: { botId: string }) {
  const [rows, setRows] = useState<AdChangeRequest[]>([]);
  const [approvers, setApprovers] = useState<string[]>([]);
  const [enabled, setEnabled] = useState(false);
  const [approver, setApprover] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const r = await botsApi.proposals(botId);
      setRows(r.proposals);
      setApprovers(r.approvers);
      setEnabled(r.enabled);
    } catch { /* the panel stays as it was; the page shows API errors elsewhere */ }
  }, [botId]);

  useEffect(() => {
    void load();
    const id = window.setInterval(() => { if (!document.hidden) void load(); }, POLL_MS);
    return () => window.clearInterval(id);
  }, [load]);

  const decide = async (r: AdChangeRequest, approve: boolean) => {
    if (approve && !window.confirm(`Run this change on Meta now?\n\n${r.summary}${r.change ? `\n${r.change}` : ""}`)) return;
    setBusy(r.request_id);
    setMessage(null);
    try {
      const out = await botsApi.decideProposal(botId, r.request_id, approve, approver);
      setMessage(out.status === "failed" ? `Failed: ${out.error ?? "the MCP refused it"}`
        : out.status === "unconfirmed" ? `Sent to Meta but not confirmed: ${out.error ?? "check Ads Manager"}`
        : approve ? "Done on Meta." : "Rejected.");
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Could not reach Seleric");
    } finally {
      setBusy(null);
      void load();
    }
  };

  const today = new Date().toDateString();
  const shown = rows.filter((r) => r.status === "previewed" || new Date(r.created_at).toDateString() === today);
  if (shown.length === 0) return null;
  const waiting = shown.filter((r) => r.status === "previewed").length;
  return (
    <section aria-label="Changes waiting for approval" className="mx-auto w-full max-w-[1240px] border-b px-7 py-4 max-md:px-4 min-[96rem]:px-10">
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="m-0 text-sm font-bold">Waiting for approval <span className="tabular-nums text-muted-foreground">{waiting}</span></h3>
        {waiting > 0 && (
          <NativeSelect aria-label="Approver" value={approver} onChange={(e) => setApprover(e.target.value)}>
            <NativeSelectOption value="">Approve as…</NativeSelectOption>
            {approvers.map((a) => <NativeSelectOption key={a} value={a}>{a}</NativeSelectOption>)}
          </NativeSelect>
        )}
      </div>
      {!enabled && waiting > 0 && (
        <p className="m-0 mt-2 flex gap-2 text-[12.5px] text-[var(--warning)]"><AlertIcon className="mt-0.5 size-4 shrink-0" />Ad actions are switched off on this server (ADS_ACTIONS_ENABLED); you can reject but not run changes.</p>
      )}
      {message && <p role="status" className="m-0 mt-2 text-[12.5px] text-muted-foreground">{message}</p>}
      <ul className="m-0 mt-2 list-none p-0">
        {shown.map((r) => (
          <li key={r.request_id} className="flex flex-wrap items-start gap-x-4 gap-y-2 border-t py-3 first:border-t-0">
            <div className="min-w-0 flex-1">
              <p className="m-0 text-[14px] font-semibold wrap-anywhere">{r.summary}</p>
              {r.change && <p className="m-0 text-[13px] tabular-nums">{r.change}</p>}
              <p className="m-0 mt-0.5 max-w-[80ch] text-[12.5px] text-muted-foreground">{r.reason}</p>
              {(r.creatives ?? []).length > 0 && (
                <div className="mt-2 flex flex-wrap gap-3">
                  {(r.creatives ?? []).map((f) => <CreativePreview key={f.key} botId={botId} file={f} />)}
                </div>
              )}
              <p className="m-0 mt-0.5 text-xs text-muted-foreground">
                {STATUS[r.status]}{r.approved_by ? ` · ${r.approved_by}` : ""}{r.status === "failed" && r.result?.error ? ` · ${r.result.error}` : ""}
                {r.status === "previewed" ? ` · until ${new Date(r.expires_at).toLocaleString()}` : ""}
                {` · ${r.calls.map((c) => c.tool).join(" → ")}`}
              </p>
            </div>
            {r.status === "previewed" && (
              <div className="flex gap-2">
                <Button className="pointer-coarse:h-11" disabled={!approver || !enabled || busy !== null} onClick={() => void decide(r, true)}>Approve</Button>
                <Button variant="ghost" className="pointer-coarse:h-11" disabled={!approver || busy !== null} onClick={() => void decide(r, false)}>Reject</Button>
              </div>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
