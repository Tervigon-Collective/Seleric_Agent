import { api, type HttpClient } from "./http";

export type TriggerKind = "cron" | "signal" | "watch" | "webhook";
export type RunKind = "manual" | "chat" | TriggerKind;
export type RunStatus = "queued" | "running" | "completed" | "partial" | "failed" | "skipped";
export type ActivityOutcome = "attempted" | "denied" | "failed" | "completed" | "skipped";

export interface BotTrigger {
  trigger_id: string;
  kind: TriggerKind;
  config: {
    cron?: string; timezone?: string; detector_prefix?: string; severities?: string[];
    tool?: string; args?: Record<string, unknown>; fields?: string[]; interval_min?: number;
    /** D-257 schedules: what to do, in plain words; its email layout; its own recipients. */
    title?: string; task?: string; email?: string[];
    format_doc?: { bank: string; document_id: string; name: string };
    /** D-268: live ad reads taken before each run so the brief can track the last decisions. */
    snapshot?: { tool: string; args?: Record<string, unknown>; fields: string[] }[];
  };
  enabled: boolean;
  next_run_at: string | null;
  last_fired_at: string | null;
  state?: { checked_at?: string; error?: string | null };
  /** Webhook only, and only in the reply that created it: shown once, never stored. */
  secret?: string;
}

export interface BotSkill {
  skill_id: string;
  name: string;
  body: string;
  enabled: boolean;
  author: string;
  updated_at: string;
  tools?: string[];
  library?: string | null;
  /** D-260: false = follows the library's current text; true = this bot's own copy. */
  edited?: boolean;
  /** D-260: edited, and the library has changed since: Settings offers Update. */
  library_differs?: boolean;
}

/** D-257 skill library (config/bots/skills): what a bot can be good at, and the read tools that brings. */
export interface LibrarySkill { key: string; name: string; summary: string; tools: string[]; body: string }

/** D-257: a document uploaded to the bot's (or the brand's shared) Hindsight bank. */
export interface KnowledgeDoc {
  document_id: string;
  name: string;
  scope: MemoryBank;
  bank: string;
  status: "ready" | "processing" | "failed";
  updated_at: string | null;
  error: string | null;
}

export interface MemoryItem {
  id: string;
  text: string;
  date: string;
  fact_type: string | null;
  document_id: string | null;
  mentioned_at: string | null;
  tags: string[];
}

export type MemoryBank = "bot" | "shared";

export interface BotRunSummary {
  run_id: string;
  status: RunStatus;
  outcome: string | null;
  trigger_kind: RunKind;
  created_at: string;
  finished_at: string | null;
}

export interface Bot {
  bot_id: string;
  brand_id: number;
  name: string;
  template: string;
  role: string;
  enabled: boolean;
  instructions: string;
  instructions_version: number;
  tools: string[];
  limits: Record<string, number>;
  notify?: { email?: string[] };
  version: number;
  updated_at: string;
  updated_by: string;
  triggers?: BotTrigger[];
  skills?: BotSkill[];
  /** The bot's own tools plus its enabled skills' tools: what a run may call. */
  run_tools?: string[];
  next_run_at?: string | null;
  last_run?: BotRunSummary | null;
}

/** D-253: the run's answer as data. eda_checks are computed in code from bot_eda; the rest is read out of the answer. */
export interface EdaCheck { metric: string; label: string; unit: "inr" | "count" | "pct"; now: number; p10: number; p50: number | null; p90: number; read: "Low" | "Normal" | "High" }
/** D-274: where a recommendation stands on Meta now (from the latest 15-minute check); absent = not judged yet. */
export interface LiveVerdict { state: "open" | "done" | "changed" | "not_running"; note?: string; checked_at?: string; key?: string }
export interface Proposal {
  entity: string; field: string; current: number | null; proposed: number | null; condition: string; reason: string;
  live?: LiveVerdict | null;
  /** The decision thread that follows this change: its approval or Meta change, then its impact at 3, 24 and 72 h. */
  thread_id?: string;
}
/** D-262: a Meta change the bot filed; a named person approves it here, then it runs through the MCP guardrails. */
export interface BotCreative { key: string; filename: string; content_type: string; size_bytes: number }

export interface AdChangeRequest {
  request_id: string;
  bot_run_id: string | null;
  status: "previewed" | "executing" | "executed" | "failed" | "expired" | "rejected" | "unconfirmed";
  summary: string;
  reason: string;
  change: string | null;
  calls: { tool: string; arguments: Record<string, unknown> }[];
  /** D-267: uploaded files this change puts on Meta, shown before anyone approves. */
  creatives?: BotCreative[];
  /** D-280: the one campaign it changes, in the ledger's terms, so Decide can show it beside the bots' advice. */
  target?: { campaign_key: string; change: "budget" | "pause" | "resume" | null; after: number | null } | null;
  approved_by: string | null;
  result: { error?: string | null } | null;
  created_at: string;
  expires_at: string;
}
/** D-278: one record per change to a Meta campaign (bots.decisions), as the Marketing pages read it. */
/** D-280 Did it work: a follow-up reading's verdict from orders against the usual (null: too few, or a pause/launch). */
export type Verdict = "working" | "not_working" | "no_change";
export interface LedgerEvent {
  at: string;
  text: string;
  /** D-278: a named person turned the change down. */
  rejected_by?: string;
  /** D-280: ads switching off/on, seen by the ads watch: on the campaign's timeline, not followed up. */
  delivery?: boolean;
  /** D-280: the follow-up reading this event is (3, 24 or 72 h) and its verdict. */
  checkpoint?: number;
  verdict?: Verdict | null;
}
export interface LedgerDecision {
  decision_id: string;
  brand_id: number;
  campaign_key: string;
  campaign_name: string;
  change: "cut" | "raise" | "pause" | "resume" | "launch";
  state: "recommended" | "taken" | "dropped";
  before_value: number | null;
  after_value: number | null;
  taken_by: string | null;
  taken_at: string | null;
  thread_id: string | null;
  events: LedgerEvent[];
  checkpoints: number[];
  recommended_by: { run_id: string; bot: string; at: string; current: number | null; proposed: number | null; reason: string; condition?: string }[];
  created_at: string;
  updated_at: string;
  /** Open recommendations only: the newest run that proposed it, so Approve runs that run's proposal. */
  source?: { run_id: string; bot_id: string; index: number; proposal: Proposal } | null;
  live?: LiveVerdict | null;
}
/** The newest watch read of a campaign on Meta. ``delivering`` = at least one ad can serve (D-274); absent on older payloads. */
export interface LiveCampaign {
  key: string;
  name: string;
  brand_id: number;
  daily_budget: number | null;
  status: string | null;
  /** false = ACTIVE on Meta but every ad paused (not spending). */
  delivering?: boolean | null;
  checked_at: string | null;
}
export interface Ledger { decisions: LedgerDecision[]; campaigns: LiveCampaign[]; server_time: string }
export interface Mover { entity: string; figure: string; note: string }
export interface AnswerCheck { label: string; now: string; normal: string; read: string }
/** A06's account meters, as the planner and the API read them. ``null`` band = no target or too little data, never "healthy". */
export interface MeterView {
  period: string;
  entities: { name: string; meters: { id: string; label: string; unit: string; value: number | null; normal: number | null; reason: string | null; vs_goal: string | null; vs_normal: string | null }[] }[];
  worst_campaigns: { campaign_id: string; name: string; profit: number; spend: number; orders: number }[];
}
/** Shared day forecast (GET /v1/bots/forecast): Chronos P50 + order-date return basis. Not owned by CE. */
export interface DayForecast {
  brand_id: string;
  day: string;
  /** Chronos net (= forecasted gross − forecasted returns); CE spend basis. */
  p50: number;
  forecast: number;
  net_sales?: number | null;
  p10: number | null;
  p90: number | null;
  downside: number | null;
  strong: number | null;
  return_rate: number | null;
  estimated_returns: number | null;
  /** Forecasted gross for performance marketing. */
  sales_before_returns: number | null;
  gross_sales?: number | null;
  margin: number | null;
  engine?: string | null;
  model_id?: string | null;
  forecast_source?: string | null;
  forecast_engine?: string | null;
  computed_at?: string | null;
  age_s?: number;
  ttl_s?: number;
  fresh?: boolean;
  /** Optional pace fields if a brief later attaches them; not required for the headline. */
  today?: { cut: number | null; placement: number | null; pace_target: number | null; reforecast: number | null } | null;
}

/** @deprecated Prefer DayForecast from /v1/bots/forecast. Kept for older inbox plan payloads. */
export interface PlanSummary {
  day: string;
  forecast: number | null;
  p50?: number | null;
  downside: number | null;
  strong: number | null;
  mae: number | null;
  margin: number | null;
  return_rate: number | null;
  forecast_source?: string | null;
  forecast_engine?: string | null;
  today: { cut: number | null; placement: number | null; pace_target: number | null; reforecast: number | null } | null;
  /** Checkpoint hour still waiting for settled data (through H:00), else null/undefined. */
  settled_pending?: number | null;
  no_cut?: boolean | null;
}

export type Band = "good" | "average" | "bad";
/** D-283: profit-per-rupee lines: Good at or above ``good_at`` (₹0 = break-even), Bad below ``bad_below``. */
export interface MeterSettings { days: number; bad_below: number; good_at: number; min_spend: number }
/** Today pace: daily net-sales goal and rolling-average window (bots.settings key ``today``). */
export interface TodaySettings { daily_goal_net_sales: number; avg_days: number }
export interface MeterEntity {
  id: string;
  name: string;
  campaign: string;
  spend: number;
  profit: number;
  per_rupee: number;
  band: Band | null;
  /** Why there is no band: too little spend to judge, or too few graded to set cut points. */
  reason: "low_spend" | "too_few" | null;
}
/** D-281 Bad / Average / Good by modelled profit per rupee, against every Meta campaign (or ad) in the window. */
export interface PeerMeter {
  level: "campaign" | "ad";
  status?: "no_plan";
  settings: MeterSettings;
  version: number;
  window?: { start: string; end: string };
  basis?: { margin: number; return_rate: number; plan_at: string };
  cuts?: { low: number; high: number } | null;
  graded?: number;
  entities?: MeterEntity[];
}

/** GET /v1/bots/hot — per-brand SQLite hot path (live Tier A attribution + Meta). */
export interface HotSnapshot {
  brand_id: string;
  day: string;
  refreshed_at?: string | null;
  stale: boolean;
  sources_ok: boolean;
  errors?: Record<string, string>;
  attribution_engine?: string;
  provisional: boolean;
  sales?: {
    net_sales: number;
    gross: number;
    orders: number;
    new_customers: number;
    as_of?: string | null;
    source?: string;
    provisional?: boolean;
    avg_confidence?: number | null;
  } | null;
  bars?: { day: string; net_sales: number; orders: number; provisional?: number; source?: string; as_of?: string | null }[];
  avg_28d?: { avg_net_sales: number; days: number } | null;
  contribution_before_ads?: number | null;
  ad_spend?: { spend: number; as_of?: string | null; provisional?: boolean } | null;
  ads_share_of_sales?: number | null;
  campaign_grades?: {
    level: string;
    entities: MeterEntity[];
    window_days?: number | null;
    counts?: { good: number; average: number; bad: number };
  };
  rates?: { margin?: number | null; return_rate?: number | null; as_of?: string | null } | null;
  forecast?: Partial<DayForecast> | null;
  /** Campaign Execution working pack freshness (sessions/campaigns/hourly) — not main agent. */
  bot_pack?: { plan_day: string; refreshed_at: string; source?: string } | null;
}

/** GET /v1/bots/hot/debug — Meta × Shopify × attribution reconcile. */
export interface HotDebugFunnel {
  sessions: number;
  pdp_sessions?: number;
  atc_sessions: number;
  checkout_sessions: number;
  converted_sessions: number;
  purchases: number;
  sessionless_purchases?: number;
  revenue?: number;
  atc_rate?: number | null;
  checkout_rate?: number | null;
  conversion_rate?: number | null;
  purchase_cvr?: number | null;
  as_of?: string | null;
  data_source?: string | null;
  source?: string;
  hourly?: { hour: number; sessions: number; atc_sessions?: number; checkout_sessions?: number; converted_sessions?: number; purchases?: number }[];
}

export interface HotDebugSnapshot {
  brand_id: string;
  day: string;
  /** Preset or custom window label when not full IST day. */
  window?: string | null;
  since?: string | null;
  until?: string | null;
  refreshed_at?: string | null;
  stale?: boolean;
  errors?: Record<string, string>;
  generated_at?: string;
  funnel?: HotDebugFunnel | null;
  streams?: {
    meta_live?: { ok: boolean; as_of?: string | null; account_spend?: number | null; campaigns?: number; source?: string };
    google_live?: { ok: boolean; as_of?: string | null; account_spend?: number | null; campaigns?: number; source?: string };
    shopify_orders?: { ok: boolean; as_of?: string | null; orders?: number; total_sales?: number; source?: string; note?: string };
    attribution?: {
      ok: boolean; campaigns?: number; net_sales?: number; no_campaign_sales?: number; no_campaign_orders?: number;
      source?: string; engine?: string; as_of?: string | null;
    };
    live_funnel?: {
      ok: boolean; sessions?: number; atc_sessions?: number; checkout_sessions?: number; converted_sessions?: number;
      purchases?: number; atc_rate?: number | null; checkout_rate?: number | null; conversion_rate?: number | null;
      as_of?: string | null; data_source?: string | null; source?: string;
    };
    bot_pack?: { plan_day: string; refreshed_at: string; source?: string } | null;
  };
  channels?: { lt_channel?: string | null; net_sales: number; gross_sales?: number; orders: number; as_of?: string | null }[];
  attribution_gaps?: {
    live_day_sales?: number;
    live_named_campaign_sales?: number;
    live_no_campaign_id?: number;
    live_no_campaign_orders?: number;
    commerce_true_unattributed?: number;
    commerce_channel_without_campaign?: number;
    note?: string;
  };
  totals?: {
    meta_spend?: number;
    google_spend?: number;
    ad_spend_total?: number;
    sales_day?: number;
    sales_source?: string;
    order_sales?: number;
    attributed_sales?: number;
    unattributed_to_campaign?: number;
    sales_gap_day_vs_orders?: number;
    sales_gap_day_vs_attr?: number;
    ads_share?: number | null;
  };
  campaigns?: {
    key: string;
    name: string;
    campaign_id?: string | null;
    meta_spend: number;
    cube_spend: number;
    spend_delta: number;
    attr_sales: number;
    cube_sales: number;
    order_sales: number;
    orders?: number;
    roas_meta?: number | null;
    flags?: string[];
  }[];
  orders?: {
    order_name: string;
    total_sales: number;
    platform?: string | null;
    channel?: string | null;
    campaign_name?: string | null;
    bucket?: string | null;
    source?: string | null;
  }[];
}

export interface RunReport {
  version: number;
  a06?: MeterView;
  plan?: PlanSummary;
  eda_checks: EdaCheck[];
  headline?: string;
  proposals?: Proposal[];
  movers?: Mover[];
  checks?: AnswerCheck[];
  unverified?: string[];
  extract_failed?: boolean;
}

export interface BotRun extends BotRunSummary {
  bot_id: string;
  /** The trigger that fired the run (null for manual and chat runs). */
  trigger_id?: string | null;
  reason: string;
  query: string;
  answer: string | null;
  error: string | null;
  merged: { kind: string; reason: string; data?: string }[];
  instructions_version: number | null;
  mission_id: string | null;
  tool_calls: number;
  started_at: string | null;
  report?: RunReport | null;
  dismissed_at?: string | null;
  dismissed_by?: string | null;
  /** Inbox rows only. */
  bot_name?: string;
}

export interface BotActivity {
  id: number;
  run_id: string;
  at: string;
  kind: "trigger" | "tool" | "answer" | "note" | "memory" | "delivery";
  tool: string | null;
  target: string | null;
  scope: string | null;
  decision: string | null;
  outcome: ActivityOutcome;
  summary: string;
  detail: Record<string, unknown>;
}

export interface BotTemplate {
  template: string;
  name: string;
  role: string;
  tools: string[];
  /** Short New-bot dialog text (never a multi-page playbook). */
  goal?: string;
  /** What create installs when instructions are omitted; may be a long playbook. */
  instructions?: string;
}

export type BotChanges = Partial<Pick<Bot, "name" | "role" | "enabled" | "instructions" | "tools" | "limits" | "notify">>;

const enc = encodeURIComponent;
const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export class BotsApi {
  constructor(private readonly http: HttpClient = api) {}
  list(): Promise<{ bots: Bot[] }> { return this.http.request("/v1/bots"); }
  templates(): Promise<{ templates: BotTemplate[]; read_tools: string[] }> { return this.http.request("/v1/bots/templates"); }
  create(template: string, opts?: { name?: string; role?: string; instructions?: string }): Promise<Bot> {
    return this.http.request("/v1/bots", json("POST", { template, ...opts }));
  }
  get(id: string): Promise<Bot> { return this.http.request(`/v1/bots/${enc(id)}`); }
  remove(id: string): Promise<unknown> { return this.http.request(`/v1/bots/${enc(id)}`, { method: "DELETE" }); }
  update(id: string, expectedVersion: number, changes: BotChanges): Promise<Bot> {
    return this.http.request(`/v1/bots/${enc(id)}`, json("PATCH", { expected_version: expectedVersion, ...changes }));
  }
  addTrigger(id: string, kind: TriggerKind, config: BotTrigger["config"]): Promise<BotTrigger> {
    return this.http.request(`/v1/bots/${enc(id)}/triggers`, json("POST", { kind, config }));
  }
  setTrigger(id: string, triggerId: string, enabled: boolean): Promise<unknown> {
    return this.http.request(`/v1/bots/${enc(id)}/triggers/${enc(triggerId)}`, json("PATCH", { enabled }));
  }
  editTrigger(id: string, triggerId: string, config: BotTrigger["config"]): Promise<{ triggers: BotTrigger[] }> {
    return this.http.request(`/v1/bots/${enc(id)}/triggers/${enc(triggerId)}`, json("PATCH", { config }));
  }
  deleteTrigger(id: string, triggerId: string): Promise<unknown> {
    return this.http.request(`/v1/bots/${enc(id)}/triggers/${enc(triggerId)}`, { method: "DELETE" });
  }
  runTrigger(id: string, triggerId: string): Promise<{ run_id: string; status: string }> {
    return this.http.request(`/v1/bots/${enc(id)}/triggers/${enc(triggerId)}/run`, { method: "POST" });
  }
  run(id: string, kind: "manual" | "chat", message = ""): Promise<{ run_id: string; status: string }> {
    return this.http.request(`/v1/bots/${enc(id)}/runs`, json("POST", { kind, message }));
  }
  runs(id: string, kind?: RunKind): Promise<{ runs: BotRun[] }> {
    return this.http.request(`/v1/bots/${enc(id)}/runs${kind ? `?kind=${kind}` : ""}`);
  }
  inbox(days = 1): Promise<{ runs: BotRun[] }> { return this.http.request(`/v1/bots/inbox?days=${days}`); }
  decisions(days = 7): Promise<Ledger> { return this.http.request(`/v1/bots/decisions?days=${days}`); }
  forecast(brandId = "20", force = false): Promise<DayForecast> {
    const q = new URLSearchParams({ brand_id: brandId });
    if (force) q.set("force", "true");
    return this.http.request(`/v1/bots/forecast?${q}`);
  }
  /** Today hot path from per-brand SQLite (live attribution + Meta). */
  hot(brandId = "20"): Promise<HotSnapshot> {
    return this.http.request(`/v1/bots/hot?brand_id=${encodeURIComponent(brandId)}`);
  }
  /** Realtime stream debug + campaign reconcile. Optional window (5m/30m/1h/…) or since/until ISO. */
  hotDebug(
    brandId = "20",
    opts?: { window?: string; since?: string; until?: string },
  ): Promise<HotDebugSnapshot> {
    const q = new URLSearchParams({ brand_id: brandId });
    if (opts?.window && opts.window !== "today") q.set("window", opts.window);
    if (opts?.since) q.set("since", opts.since);
    if (opts?.until) q.set("until", opts.until);
    return this.http.request(`/v1/bots/hot/debug?${q}`);
  }
  meter(level: "campaign" | "ad", brandId = "20"): Promise<PeerMeter> {
    return this.http.request(`/v1/bots/meter?level=${level}&brand_id=${encodeURIComponent(brandId)}`);
  }
  meterSettings(): Promise<{ value: MeterSettings; version: number; defaults: MeterSettings }> { return this.http.request("/v1/bots/meter/settings"); }
  saveMeterSettings(expectedVersion: number, value: MeterSettings): Promise<{ value: MeterSettings; version: number; defaults: MeterSettings }> {
    return this.http.request("/v1/bots/meter/settings", {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ expected_version: expectedVersion, value }),
    });
  }
  todaySettings(): Promise<{ value: TodaySettings; version: number; defaults: TodaySettings }> { return this.http.request("/v1/bots/today/settings"); }
  saveTodaySettings(expectedVersion: number, value: TodaySettings): Promise<{ value: TodaySettings; version: number; defaults: TodaySettings }> {
    return this.http.request("/v1/bots/today/settings", {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ expected_version: expectedVersion, value }),
    });
  }
  /** D-278: turn an open recommendation down by name; briefs do not reopen it for the rest of the day. */
  rejectDecision(decisionId: string, approver: string): Promise<{ decision_id: string; state: string; already?: boolean }> {
    return this.http.request(`/v1/bots/decisions/${encodeURIComponent(decisionId)}/reject`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ approver }),
    });
  }
  dismiss(runId: string, undo = false): Promise<{ run_id: string; dismissed_at: string | null }> {
    return this.http.request(`/v1/bots/runs/${enc(runId)}/dismiss`, json("POST", { undo }));
  }
  activity(id: string): Promise<{ activity: BotActivity[] }> { return this.http.request(`/v1/bots/${enc(id)}/activity`); }
  proposals(id: string): Promise<{ proposals: AdChangeRequest[]; approvers: string[]; enabled: boolean }> {
    return this.http.request(`/v1/bots/${enc(id)}/proposals`);
  }
  decideProposal(id: string, requestId: string, approve: boolean, approver: string): Promise<{ status: string; error?: string | null; summary?: string; already?: boolean; message?: string }> {
    return this.http.request(`/v1/bots/${enc(id)}/proposals/${enc(requestId)}/${approve ? "approve" : "reject"}`, json("POST", { approver }));
  }
  /** Needs-action Approve: reuse a filed request, or resolve the report proposal → file → run on Meta. */
  approveReportProposal(id: string, runId: string, index: number, approver: string): Promise<{ status: string; error?: string | null; summary?: string; already?: boolean; message?: string }> {
    return this.http.request(`/v1/bots/${enc(id)}/runs/${enc(runId)}/proposals/${index}/approve`, json("POST", { approver }));
  }
  saveSkill(id: string, skill: { skill_id?: string; name: string; body: string; enabled: boolean }): Promise<{ skills: BotSkill[] }> {
    return this.http.request(`/v1/bots/${enc(id)}/skills`, json("PUT", skill));
  }
  deleteSkill(id: string, skillId: string): Promise<unknown> {
    return this.http.request(`/v1/bots/${enc(id)}/skills/${enc(skillId)}`, { method: "DELETE" });
  }
  resetSkill(id: string, skillId: string): Promise<{ skills: BotSkill[] }> {
    return this.http.request(`/v1/bots/${enc(id)}/skills/${enc(skillId)}/library`, { method: "POST" });
  }
  skillLibrary(): Promise<{ skills: LibrarySkill[] }> { return this.http.request("/v1/bots/skills/library"); }
  addLibrarySkill(id: string, key: string): Promise<{ skills: BotSkill[] }> {
    return this.http.request(`/v1/bots/${enc(id)}/skills/library/${enc(key)}`, { method: "POST" });
  }
  knowledge(id: string): Promise<{ documents: KnowledgeDoc[]; storage: string; max_mb: number; types: string[] }> {
    return this.http.request(`/v1/bots/${enc(id)}/knowledge`);
  }
  /** D-267: an image or video for an ad, raw body; virus-scanned and kept for this bot's chat. */
  uploadCreative(id: string, file: File): Promise<BotCreative> {
    return this.http.request(`/v1/bots/${enc(id)}/creatives?name=${enc(file.name)}`, {
      method: "POST", body: file, headers: { "Content-Type": file.type || "application/octet-stream" },
    });
  }
  /** The file as a blob URL (the route needs the API key, so an <img src> cannot load it directly). */
  async creativeUrl(id: string, key: string): Promise<string> {
    const response = await this.http.fetchImpl(`${this.http.baseUrl}/v1/bots/${enc(id)}/creatives/${enc(key)}`,
      { headers: this.http.headers() });
    if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
    return URL.createObjectURL(await response.blob());
  }
  /** One file per request, sent as the raw body (the server takes no multipart). */
  upload(id: string, file: File, shared: boolean): Promise<{ document_id: string; name: string; status: string }> {
    return this.http.request(`/v1/bots/${enc(id)}/knowledge?name=${enc(file.name)}&shared=${shared}`, {
      method: "POST", body: file, headers: { "Content-Type": file.type || "application/octet-stream" },
    });
  }
  removeDocument(id: string, documentId: string, shared: boolean): Promise<unknown> {
    return this.http.request(`/v1/bots/${enc(id)}/knowledge/${enc(documentId)}?shared=${shared}`, { method: "DELETE" });
  }
  memory(id: string, bank: MemoryBank, q = ""): Promise<{ bank: string; items: MemoryItem[]; total: number }> {
    return this.http.request(`/v1/bots/${enc(id)}/memory?bank=${bank}${q ? `&q=${enc(q)}` : ""}`);
  }
  addNote(id: string, bank: MemoryBank, text: string): Promise<{ document_id: string }> {
    return this.http.request(`/v1/bots/${enc(id)}/memory`, json("POST", { bank, text }));
  }
  forget(id: string, bank: MemoryBank, documentId: string): Promise<unknown> {
    return this.http.request(`/v1/bots/${enc(id)}/memory/${enc(documentId)}?bank=${bank}`, { method: "DELETE" });
  }
}

export const botsApi = new BotsApi();
