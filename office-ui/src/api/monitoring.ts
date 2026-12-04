import { api, type HttpClient } from "./http";

export type MetricStatus = "alert" | "watch" | "good" | "ok" | "no_data";
export type Shape = "additive" | "ratio" | "signed";

/** How a metric raises an alert: outside its normal range the bad way, or worse than expected by a set amount. */
export type AlertRule = { on: "anomaly" } | { on: "worse_by"; threshold: number };

export interface Judgement {
  status: MetricStatus;
  shape: Shape;
  basis: string;
  observed: number | null;
  expected: number | null;
  low: number | null;
  high: number | null;
  z: number | null;
  direction: string | null;
  is_anomaly: boolean;
  worse_by: number | null;
  unit: "%" | "pp" | "abs" | null;
  delta_pct: number | null;
  reason: string;
  history_points: number;
  observed_on: string | null;
}

export interface MetricView {
  metric_id: string;
  name: string | null;
  label: string | null;
  unit: string | null;
  /** How to write the value: a share as a percent, a multiple (MER, ROAS) as 1.5x. */
  display: "percent" | "multiple" | "currency" | "count" | "seconds" | null;
  shape: Shape | null;
  value: number | null;
  /** The day `value` belongs to. Differs from the domain's data day when the source had no row for that day. */
  observed_on: string | null;
  status: MetricStatus;
  polarity_known: boolean;
  direction_bad: "up" | "down" | null;
  rule: AlertRule | null;
  series: { ts: string; value: number }[];
  judgement: Judgement | null;
  freshness: string;
  quality_flags: string[];
}

export interface ConfigMetric {
  metric_id: string;
  catalogue_metric: string;
  label: string | null;
  alert: AlertRule | null;
  direction_bad: "up" | "down" | "none" | null;
  headline: boolean;
  filters: Record<string, string>;
}

export interface DomainView {
  id: string;
  title: string;
  description: string;
  enabled: boolean;
  custom: boolean;
  version: number;
  updated_at: string | null;
  updated_by: string | null;
  metrics: ConfigMetric[];
  pending: boolean;
  counts: Partial<Record<MetricStatus, number>>;
  snapshot: {
    status: "OK" | "DEGRADED" | "UNAVAILABLE";
    as_of: string;
    computed_at: string;
    age_s: number;
    stale: boolean;
    window: { start?: string; end?: string };
    signals: string[];
    metrics: MetricView[];
  } | null;
}

export interface MonitoringState {
  interval_s: number;
  max_metrics_per_domain: number;
  domains: DomainView[];
}

export interface Candidate {
  id: string;
  name: string;
  unit: string | null;
  domain: string;
  direction_bad: "up" | "down" | null;
  dimensions: string[];
}

/** What the page sends when saving a domain: the user's selection, not the shipped entry details. */
export interface SaveBody {
  enabled: boolean;
  metrics: { metric_id: string; label?: string; alert?: AlertRule; direction_bad?: "up" | "down" | "none"; headline?: boolean }[];
  expected_version?: number;
}

const enc = encodeURIComponent;

export class MonitoringApi {
  constructor(private readonly http: HttpClient = api) {}

  state(): Promise<MonitoringState> {
    return this.http.request("/v1/monitoring/state");
  }
  catalogue(domain: string): Promise<{ domain: string; metrics: Candidate[] }> {
    return this.http.request(`/v1/monitoring/catalogue/${enc(domain)}`);
  }
  save(domain: string, body: SaveBody): Promise<DomainView> {
    return this.http.request(`/v1/monitoring/config/${enc(domain)}`, { method: "PUT", body: JSON.stringify(body) });
  }
  reset(domain: string): Promise<DomainView> {
    return this.http.request(`/v1/monitoring/config/${enc(domain)}`, { method: "DELETE" });
  }
  refresh(domain: string): Promise<DomainView> {
    return this.http.request(`/v1/monitoring/refresh/${enc(domain)}`, { method: "POST" });
  }
  plan(): Promise<PlanView> {
    return this.http.request("/v1/monitoring/plan");
  }
  addPlanInput(body: { key: string; value: number; as_of: string; for_date: string | null; entered_by: string; source: string }): Promise<PlanView> {
    return this.http.request("/v1/monitoring/plan/inputs", { method: "POST", body: JSON.stringify(body) });
  }
}

/** Shadow business planner: what it would decide, checked by every department. It applies nothing. */
export interface PlanInput {
  key: string; label: string; unit: string; owner: string; help: string | null; dated: boolean;
  people: string[]; current: boolean;
  value: number | null; as_of: string | null; valid_until: string | null; entered_by: string | null;
  entries: { for_date: string; value: number; current: boolean; entered_by: string }[];
}

export interface PlanOption {
  kind: "nothing" | "raise" | "reduce" | "reallocate";
  changes: { owner: string; name: string; step: "raise" | "lower"; spend_per_day: number; blocked: string | null }[];
  spend: number; profit: number; adverse: number;
  replies: { role: string; reply: "approve" | "veto" | "needs_evidence"; reason: string }[];
}

export interface PlanDecision {
  best: PlanOption; wanted: PlanOption;
  feasibility: "feasible" | "none_among_compared" | "insufficient_evidence";
  search: { compared: number; left_out: string[] };
  goal: { reached: boolean | null; remaining: { sales: number; profit: number; cash: number | null } };
  next: { owner: string; why: string } | null;
}

export interface PlanBody {
  goal: { label: string; net_sales: number; certified: boolean | null };
  no_change: { not_approved: string[]; sales_per_day: { low: number | null; central: number; high: number | null } };
  any: PlanDecision; eligible: PlanDecision;
  omitted: { name: string; why: string }[];
  meta_share: { verdict: "met" | "short" | "needs_evidence"; cpa?: number; break_even_cpa?: number; shortfall?: number };
  bridge: { company_profit: number | null };
  evidence_quality: { level: string; missing: string[]; why: string };
  applied_by: string; assumptions: string[]; data_until: string; review_on: string;
}

export interface PlanView { plan: { plan_id: string; created_at: string; body: PlanBody } | null; inputs: PlanInput[] }

export const monitoringApi = new MonitoringApi();
