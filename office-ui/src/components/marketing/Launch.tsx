import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "cn";
import { botsApi, type BotCreative } from "../../api/bots";
import { useBotsStore } from "../../stores/bots";
import { CreativePreview } from "../bots/PendingChanges";
import { CheckIcon, InfoIcon, PaperclipIcon } from "../icons";
import { card, openBotChat, PageHeader, setParam } from "./parts";

/**
 * D-278 Launch: the form gathers what a launch needs and hands it to a bot that can file Meta changes. The bot plans
 * the campaign from the team's Meta Ads setup SOP (D-269: the process lives in that document, not here), asks for
 * anything missing in its chat, and files it for one named approval in Today › Decide. Nothing goes live before that.
 */

const STEPS = ["Creative", "Product & audience", "Budget", "Review"] as const;
const PROPOSE_TOOL = "propose_ad_change";

interface Brief { product: string; link: string; audience: string; budget: string; text: string; name: string }
const EMPTY: Brief = { product: "", link: "", audience: "", budget: "", text: "", name: "" };

/** The chat message the bot plans from. */
export function launchMessage(file: BotCreative, b: Brief): string {
  const line = (label: string, v: string, fallback: string) => `${label}: ${v.trim() || fallback}`;
  return [
    `Launch a new Meta campaign with the uploaded creative ${file.filename}, following our Meta Ads setup SOP.`,
    line("Product", b.product, "ask me"),
    line("Landing page", b.link, "ask me"),
    line("Audience", b.audience, "the SOP default"),
    line("Daily budget", b.budget ? `₹${Number(b.budget).toLocaleString("en-IN")}` : "", "ask me"),
    line("Primary text", b.text, "draft it from the SOP and show me"),
    line("Campaign name", b.name, "the SOP's name format"),
    "Plan every setting from the SOP, ask me for anything missing, then file it for approval. Nothing goes live until a named person approves it.",
  ].join("\n");
}

function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="flex min-w-0 flex-col gap-1.5 text-[13px] font-medium">
      {label}
      {children}
      {hint && <span className="text-xs font-normal text-muted-foreground">{hint}</span>}
    </label>
  );
}

export function LaunchPage() {
  const bots = useBotsStore((s) => s.bots).filter((b) => b.enabled && b.run_tools?.includes(PROPOSE_TOOL));
  const [botId, setBotId] = useState<string>("");
  const bot = bots.find((b) => b.bot_id === botId) ?? bots[0];
  const [step, setStep] = useState(0);
  const [file, setFile] = useState<BotCreative | null>(null);
  const [uploading, setUploading] = useState<string | null>(null);
  const [brief, setBrief] = useState<Brief>(EMPTY);
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const set = (k: keyof Brief) => (e: { target: { value: string } }) => setBrief((b) => ({ ...b, [k]: e.target.value }));
  const close = () => setParam("launch", null);

  const upload = async (f: File | undefined) => {
    if (!f || !bot) return;
    setUploading(f.name);
    setError(null);
    try { setFile(await botsApi.uploadCreative(bot.bot_id, f)); }
    catch (e) { setError(e instanceof Error ? e.message : "Upload failed"); }
    finally { setUploading(null); if (picker.current) picker.current.value = ""; }
  };

  const send = async () => {
    if (!bot || !file) return;
    setSending(true);
    setError(null);
    try {
      await botsApi.run(bot.bot_id, "chat", launchMessage(file, brief));
      setParam("launch", null, false);
      openBotChat(bot.bot_id);
    } catch (e) {
      setError(`Not sent: ${e instanceof Error ? e.message : "could not reach Seleric"}`);
    } finally { setSending(false); }
  };

  const ready = [!!file, !!brief.product.trim(), !!brief.budget && Number(brief.budget) > 0, true];
  const next = () => setStep((s) => Math.min(s + 1, STEPS.length - 1));
  if (!bots.length) {
    return (
      <>
        <PageHeader title="Launch a campaign" crumb={{ label: "Campaigns", onClick: close }} />
        <p className={cn(card, "m-0 px-[22px] py-5 text-[13.5px] text-muted-foreground")}>No bot can file Meta changes yet. Give a bot the "Meta Ads changes (approval)" skill in its settings, then launch from here.</p>
      </>
    );
  }
  return (
    <>
      <PageHeader title="Launch a campaign" crumb={{ label: "Campaigns", onClick: close }}
        sub="Follows the Meta Ads setup SOP. Nothing goes live until a named person approves it in Today." />
      <ol aria-label="Steps" className="m-0 mb-5 flex list-none items-center gap-3 p-0 max-md:flex-wrap">
        {STEPS.map((s, i) => (
          <li key={s} className="flex flex-1 items-center gap-3 last:flex-none">
            <Button variant="ghost" size="sm" disabled={i > step && !ready.slice(0, i).every(Boolean)} aria-current={i === step ? "step" : undefined}
              onClick={() => setStep(i)} className="h-auto gap-2.5 px-1 font-medium hover:bg-transparent">
              <span className={cn("grid size-6 place-items-center rounded-full text-xs",
                i < step ? "bg-[var(--success)] text-white" : i === step ? "bg-[var(--brand)] text-white" : "border text-muted-foreground")}>
                {i < step ? <CheckIcon className="size-3.5" /> : i + 1}
              </span>
              <span className={cn(i > step && "text-muted-foreground")}>{s}</span>
            </Button>
            {i < STEPS.length - 1 && <span aria-hidden className="h-px flex-1 bg-border max-md:hidden" />}
          </li>
        ))}
      </ol>
      <div className={cn(card, "overflow-hidden")}>
        <div className="flex flex-col gap-5 px-6 py-6 max-md:px-4">
          {bots.length > 1 && step === 0 && (
            <Field label="Planned by" hint="The bot reads the SOP, plans the launch and files it for approval.">
              <NativeSelect value={bot?.bot_id ?? ""} onChange={(e) => { setBotId(e.target.value); setFile(null); }}>
                {bots.map((b) => <NativeSelectOption key={b.bot_id} value={b.bot_id}>{b.name}</NativeSelectOption>)}
              </NativeSelect>
            </Field>
          )}
          {(step === 0 || step === 3) && (
            <div className="flex flex-wrap items-center gap-4 rounded-lg border bg-muted/30 p-4">
              {file ? <CreativePreview botId={bot!.bot_id} file={file} /> : (
                <p className="m-0 text-[13.5px] text-muted-foreground">{uploading ? `Uploading ${uploading}…` : "An image or a video. It is checked and stored when you pick it; Meta only gets it after approval."}</p>
              )}
              {step === 0 && <Button variant="outline" className="ml-auto" disabled={!!uploading} onClick={() => picker.current?.click()}><PaperclipIcon />{file ? "Replace" : "Choose a file"}</Button>}
              <input ref={picker} type="file" accept="image/*,video/*" className="hidden" aria-label="Creative file" onChange={(e) => void upload(e.target.files?.[0])} />
            </div>
          )}
          {(step === 1 || step === 3) && (
            <div className="grid gap-5 md:grid-cols-2">
              <Field label="Product"><Input value={brief.product} onChange={set("product")} placeholder="e.g. Aeropod luxury pet carrier bag" readOnly={step === 3} /></Field>
              <Field label="Audience" hint="Leave blank for the SOP default."><Input value={brief.audience} onChange={set("audience")} placeholder="SOP default" readOnly={step === 3} /></Field>
              <Field label="Landing page"><Input value={brief.link} onChange={set("link")} placeholder="https://" inputMode="url" readOnly={step === 3} /></Field>
            </div>
          )}
          {(step === 2 || step === 3) && (
            <div className="grid gap-5 md:grid-cols-2">
              <Field label="Daily budget (₹)"><Input value={brief.budget} onChange={set("budget")} inputMode="numeric" placeholder="3000" readOnly={step === 3} /></Field>
              <Field label="Name" hint="Leave blank: the bot uses the SOP's name format."><Input value={brief.name} onChange={set("name")} readOnly={step === 3} /></Field>
              <div className="md:col-span-2"><Field label="Primary text" hint="Leave blank and the bot drafts it from the SOP for you to check."><Textarea value={brief.text} onChange={set("text")} rows={3} readOnly={step === 3} /></Field></div>
            </div>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-3 border-t bg-muted/30 px-6 py-4 max-md:px-4">
          <Button variant="outline" onClick={step === 0 ? close : () => setStep(step - 1)}>{step === 0 ? "Cancel" : "Back"}</Button>
          {step < 3
            ? <Button disabled={!ready[step]} onClick={next}>Next</Button>
            : <Button disabled={!file || sending} onClick={() => void send()}>{sending ? "Sending…" : "Send for approval"}</Button>}
          <span className="text-[12.5px] text-muted-foreground">{step < 3 ? `Step ${step + 1} of 4` : `${bot!.name} plans it from the SOP; it appears in Today › Decide once filed.`}</span>
          {error && <p role="alert" className="m-0 w-full text-[13px] text-destructive">{error}</p>}
        </div>
      </div>
      <p className="m-0 mt-3 flex gap-2 text-[12.5px] text-muted-foreground">
        <InfoIcon className="mt-0.5 size-4 shrink-0" />
        <span>Sending opens the bot's chat so you can answer its questions. Uploading a creative in the chat still works; both end as one approval.</span>
      </p>
    </>
  );
}
