import { useConversationStore } from "../../stores/conversation";
import { useShellStore } from "../../stores/shell";
import type { Anomaly } from "./anomalies";
import { formatValue } from "./format";

/**
 * Ask Seleric from anywhere in Monitoring: open the chat over the page (so the user keeps their place), start a fresh
 * conversation, and ask. It only asks; anything that would change something still needs approval in the chat.
 */
export async function askSeleric(context: string, prompt: string): Promise<void> {
  useShellStore.getState().askAbout(context);
  await useConversationStore.getState().createThread();
  await useConversationStore.getState().submit(prompt);
}

/** Investigate an anomaly: what changed and what is driving it. */
export async function investigate({ metric: m }: Anomaly): Promise<void> {
  const title = m.label || m.name || m.metric_id;
  const value = formatValue(m.value, m.unit, m.display);
  const expected = m.judgement?.expected != null ? formatValue(m.judgement.expected, m.unit, m.display) : null;
  await askSeleric(`${title} · ${value}${expected ? ` vs ${expected} expected` : ""}`,
    `Investigate ${title}: it is ${value}${expected ? `, expected ${expected}` : ""}. What changed, and what is driving it? Show the evidence.`);
}
