// Typed client for the HealthSave Observatory v2 read API (the same contract the LLM narrator
// consumes). Shapes mirror server/api/v2_metrics.py responses.

import { cookies } from "next/headers";
import { cache } from "react";

import {
  ownerScope,
  PARTICIPANT_COOKIE,
  parseOwnerCookie,
  PRIMARY_ONLY,
  readOwner,
  resolveViewedPerson,
  scopePath,
  type ViewedPerson,
} from "./participants";
import type { Checks } from "./checks";
import { clearSwrCache, invalidateSwr, swrCache } from "./ttlCache";

export type MetricSummary = {
  id: string;
  display_name: string;
  category: string;
  value_type: string;
  canonical_unit: string | null;
};

export type SeriesPoint = {
  t: string;
  // Ranged observations (sleep stages, workouts, ECG) carry their true end.
  // Optional so a newer web image degrades safely against an older v2 server.
  interval_end?: string | null;
  value: number | null;
  code: string | null;
  unit: string | null;
  source_id: string;
  stream_id: string | null;
  confidence: number | null;
  semantic_key?: string | null;
  aggregation_scope?: string;
  is_primary?: boolean;
};

export type MetricSeries = {
  metric: MetricSummary;
  range: string;
  start: string;
  end: string;
  points: SeriesPoint[];
  day_totals?: Record<string, {
    value: number;
    stream_id: string | null;
    source_id: string;
    aggregation_scope: string;
  }>;
  phone_today?: string;
};

// The raw series route answers at most this many readings, newest first kept.
// Mirrors storage.ports.SERIES_ROW_LIMIT.
export const SERIES_ROW_LIMIT = 5000;

// One day of one device stream in one aggregation scope, from
// /api/v2/metrics/{id}/daily. `value` is the day's number by `rollup`:
// mean, sum, latest, min, max, count, or the day total the phone sent.
export type DailyBucket = {
  day: string;
  t: string;
  source_id: string;
  stream_id: string | null;
  aggregation_scope: string;
  unit: string | null;
  rollup: string;
  value: number | null;
  count: number;
  numeric_count: number;
  mean: number | null;
  min: number | null;
  max: number | null;
  sum: number | null;
  latest: number | null;
  first_at: string;
  last_at: string;
};

export type MetricDaily = {
  metric: MetricSummary;
  range: string;
  start: string;
  end: string;
  view: "daily";
  day_totals?: MetricSeries["day_totals"];
  phone_today?: string;
  time_zone: string | null;
  // Where these days start, in minutes after midnight. An older server does not say it.
  day_boundary_minutes?: number | null;
  row_limit: number;
  reading_count: number;
  buckets: DailyBucket[];
};

// One item per requested metric id: a known id carries metric+points (the
// /metrics/{id}/series item shape); an unknown id carries metric_id+error.
export type SeriesBatchItem = {
  metric?: MetricSummary;
  points?: SeriesPoint[];
  day_totals?: MetricSeries["day_totals"];
  phone_today?: string;
  metric_id?: string;
  error?: string;
};

export type SeriesBatch = {
  range: string;
  start: string;
  end: string;
  series: SeriesBatchItem[];
};

const API_BASE = process.env.API_BASE ?? "http://localhost:8000";
// Server-side only - the key stays in the Next server (these are server
// components), never shipped to the browser.
const API_KEY = process.env.API_KEY ?? "";

// A hung backend must degrade a card, not wedge the whole SSR stream. LLM
// probe calls override this (provider healthchecks legitimately take longer).
const DEFAULT_TIMEOUT_MS = Number(process.env.API_TIMEOUT_MS ?? 5000);

// Typed failure: the safe* loaders flatten errors to null for rendering, but
// the status survives here so logging (and any page that cares) can tell a
// 401 key mismatch from a timeout from "backend down" - they need different
// operator actions and must not all look like "no data".
export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number | null, // null = network/timeout, no response
    public readonly detail: string | null = null,
    public readonly timedOut: boolean = false, // no answer in time; the server may still be at work
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function readDetail(res: Response): Promise<string | null> {
  try {
    const payload = (await res.json()) as { detail?: unknown };
    if (!payload?.detail) return null;
    return typeof payload.detail === "string" ? payload.detail : JSON.stringify(payload.detail);
  } catch {
    return null; // non-JSON error body
  }
}

// Shared with safeOwners (lib/load.ts): one cache key for the owner list.
export const OWNERS_CACHE_KEY = "owners";
export const OWNERS_TTL_MS = 30_000;

export type ParticipantView = { person: ViewedPerson; owners: OwnerView[] | null };

// Who this request is about, decided once (React cache) from the cookie AND the
// server's owner list - see resolveViewedPerson. The list is only read when a
// participant cookie is set, so a single-person install pays nothing. Outside a
// request (tests, build) there is no cookie: the primary person.
export const participantView = cache(async (): Promise<ParticipantView> => {
  let raw: string | undefined;
  try {
    raw = (await cookies()).get(PARTICIPANT_COOKIE)?.value;
  } catch {
    return { person: { kind: "primary" }, owners: null };
  }
  const requested = parseOwnerCookie(raw);
  if (requested === null) return { person: { kind: "primary" }, owners: null };
  let owners: OwnerView[] | null;
  try {
    owners = (await swrCache(OWNERS_CACHE_KEY, OWNERS_TTL_MS, fetchOwners)).owners;
  } catch {
    owners = null;
  }
  return { person: resolveViewedPerson(requested, owners), owners };
});

// The owner reads go to (null = the primary person).
export async function currentOwner(): Promise<string | null> {
  return readOwner((await participantView()).person);
}

// Writes go to the primary person's records only (moments, experiments,
// settings): refuse them while a participant is selected instead of quietly
// writing into the coach's own data.
async function assertWritable(path: string): Promise<void> {
  if ((await currentOwner()) !== null && ownerScope(path) === "primary") {
    throw new Error(`${PRIMARY_ONLY}: switch back to the primary person to change this`);
  }
}

async function getJson<T>(
  requestedPath: string,
  timeoutMs = DEFAULT_TIMEOUT_MS,
  scope = ownerScope(requestedPath),
): Promise<T> {
  // A neutral path reads the same for everyone, so it never asks who is being
  // viewed - which is also what lets participantView read the owner list.
  const owner = scope === "neutral" ? null : await currentOwner();
  const path = scopePath(requestedPath, owner);
  if (path === null) {
    // Primary-only surface while a participant is selected: no data, not an outage.
    throw new ApiError(`${requestedPath} -> ${PRIMARY_ONLY}`, 409, PRIMARY_ONLY);
  }
  const headers: Record<string, string> = {};
  if (API_KEY) headers["X-API-Key"] = API_KEY;
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      cache: "no-store",
      headers,
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (cause) {
    throw new ApiError(`${path} -> ${cause instanceof Error ? cause.name : "network error"}`, null);
  }
  if (!res.ok) {
    const detail = await readDetail(res);
    throw new ApiError(`${path} -> ${res.status}${detail ? `: ${detail}` : ""}`, res.status, detail);
  }
  return res.json() as Promise<T>;
}

// Server-side POST - used by the experiment write actions. The key never
// reaches the browser (these run in server actions). On error we surface the
// backend's `detail` (e.g. a 422 readiness rationale) so the UI can show it.
// Which cached reads (lib/ttlCache.ts key prefixes) a successful write
// changes: "all" when it can change any of them, nothing for a read-only POST.
type Invalidation = readonly string[] | "all";

function invalidate(changed: Invalidation): void {
  if (changed === "all") clearSwrCache();
  else if (changed.length > 0) invalidateSwr(changed);
}

async function postJson<T>(
  path: string,
  body: unknown,
  changed: Invalidation,
  timeoutMs = DEFAULT_TIMEOUT_MS,
): Promise<T> {
  await assertWritable(path);
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (API_KEY) headers["X-API-Key"] = API_KEY;
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method: "POST",
      cache: "no-store",
      headers,
      body: JSON.stringify(body ?? {}),
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (cause) {
    throw new ApiError(
      `${path} -> ${cause instanceof Error ? cause.name : "network error"}`,
      null,
      null,
      cause instanceof Error && cause.name === "TimeoutError",
    );
  }
  if (!res.ok) {
    let detail = `${path} -> ${res.status}`;
    try {
      const payload = (await res.json()) as { detail?: unknown };
      if (payload?.detail) {
        detail = typeof payload.detail === "string" ? payload.detail : JSON.stringify(payload.detail);
      }
    } catch {
      // non-JSON error body - keep the status line
    }
    throw new ApiError(detail, res.status, detail);
  }
  // No cached read may show what this write changed as it was before.
  invalidate(changed);
  return res.json() as Promise<T>;
}

// Server-side PUT - mirrors postJson. Used by the Intelligence settings apply.
async function putJson<T>(
  path: string,
  body: unknown,
  changed: Invalidation,
  timeoutMs = DEFAULT_TIMEOUT_MS,
  conditions: Record<string, string> = {},
): Promise<T> {
  await assertWritable(path);
  const headers: Record<string, string> = { "Content-Type": "application/json", ...conditions };
  if (API_KEY) headers["X-API-Key"] = API_KEY;
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method: "PUT",
      cache: "no-store",
      headers,
      body: JSON.stringify(body ?? {}),
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (cause) {
    throw new ApiError(`${path} -> ${cause instanceof Error ? cause.name : "network error"}`, null);
  }
  if (!res.ok) {
    let detail = `${path} -> ${res.status}`;
    try {
      const payload = (await res.json()) as { detail?: unknown };
      if (payload?.detail) {
        detail = typeof payload.detail === "string" ? payload.detail : JSON.stringify(payload.detail);
      }
    } catch {
      // non-JSON error body - keep the status line
    }
    throw new ApiError(detail, res.status, detail);
  }
  // No cached read may show what this write changed as it was before.
  invalidate(changed);
  return res.json() as Promise<T>;
}

// Server-side DELETE. The key never reaches the browser.
async function deleteJson<T>(path: string, changed: Invalidation, timeoutMs = DEFAULT_TIMEOUT_MS): Promise<T> {
  await assertWritable(path);
  const headers: Record<string, string> = {};
  if (API_KEY) headers["X-API-Key"] = API_KEY;
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method: "DELETE",
      cache: "no-store",
      headers,
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (cause) {
    throw new ApiError(`${path} -> ${cause instanceof Error ? cause.name : "network error"}`, null);
  }
  if (!res.ok) {
    let detail = `${path} -> ${res.status}`;
    try {
      const payload = (await res.json()) as { detail?: unknown };
      if (payload?.detail) {
        detail = typeof payload.detail === "string" ? payload.detail : JSON.stringify(payload.detail);
      }
    } catch {
      // non-JSON error body - keep the status line
    }
    throw new ApiError(detail, res.status, detail);
  }
  // No cached read may show what this write changed as it was before.
  invalidate(changed);
  return res.json() as Promise<T>;
}

export function fetchMetrics(): Promise<MetricSummary[]> {
  return getJson<MetricSummary[]>("/api/v2/metrics");
}

// The whole range as one bucket per day and per device stream. Used when the
// raw series would be cut at SERIES_ROW_LIMIT. It reads every reading in the
// range (about 2.4 s for a million on a laptop), so it gets a longer timeout
// than a page read: a home server may be several times slower.
export const DAILY_TIMEOUT_MS = 30_000;

// A year of steps in a home with two devices reads every reading too. Short
// ranges keep the page's timeout, so a hung server still shows quickly.
function seriesTimeout(range: string): number {
  return ["90d", "1y", "all"].includes(range) ? DAILY_TIMEOUT_MS : DEFAULT_TIMEOUT_MS;
}

export function fetchSeries(metricId: string, range = "7d"): Promise<MetricSeries> {
  return getJson<MetricSeries>(`/api/v2/metrics/${metricId}/series?range=${range}`, seriesTimeout(range));
}

export function fetchDaily(metricId: string, range = "30d", activityTotals = false): Promise<MetricDaily> {
  const totals = activityTotals ? "&activity_totals=true" : "";
  return getJson<MetricDaily>(`/api/v2/metrics/${metricId}/daily?range=${range}${totals}`, DAILY_TIMEOUT_MS);
}

// Batch read: the dashboard grid's one-request replacement for per-metric
// fan-out. Max 24 ids per request (server-enforced).
export function fetchSeriesBatch(metricIds: string[], range = "7d"): Promise<SeriesBatch> {
  const ids = encodeURIComponent(metricIds.join(","));
  return getJson<SeriesBatch>(`/api/v2/series?ids=${ids}&range=${range}`, seriesTimeout(range));
}

// Receipts - the Local Vault's real chain-of-custody data. Mirrors
// server/api/v2_receipts.py.

export type ReceiptEvent = {
  id: number;
  actor: string | null;
  event_type: string;
  before_revision: number | null;
  after_revision: number | null;
  metadata: Record<string, unknown>;
  created_at: string | null;
};

export type Receipts = {
  events_unavailable: boolean;
  count: number;
  events: ReceiptEvent[];
  ingest: {
    sources: { source_plugin_id: string | null; last_ingested_at: string | null }[];
    latest_sync_run: Record<string, unknown> | null;
  };
};

export function fetchReceipts(limit = 20): Promise<Receipts> {
  // Composes the canonical-coverage aggregates - the slowest reads in the
  // store. The backend now SWR-caches that aggregate (60s TTL), so steady
  // state is fast; 10s covers the once-per-TTL refresh + cold start.
  return getJson<Receipts>(`/api/v2/receipts?limit=${limit}`, 10_000);
}

// Narrative history + on-demand analysis trigger. Mirrors server/api/v2_insights.py.

export type NarrativeHistoryItem = {
  insight_type: string;
  narrative: string;
  created_at: string | null;
};

export type NarrativesList = {
  narratives: NarrativeHistoryItem[];
  count: number;
};

export function fetchNarratives(
  type?: "daily_briefing" | "weekly_summary",
  limit = 10,
): Promise<NarrativesList> {
  const typeParam = type ? `type=${type}&` : "";
  return getJson<NarrativesList>(`/api/v2/insights/narratives?${typeParam}limit=${limit}`);
}

export type TriggerResult = {
  status: string;
  run_type: string;
  count?: number;
};

export type TriggerType =
  | "correlation_analysis"
  | "recovery_check"
  | "daily_briefing"
  | "weekly_summary";

export function postInsightsTrigger(type: TriggerType): Promise<TriggerResult> {
  // Analysis runs inline server-side (daily_briefing includes a real LLM
  // narration round-trip) - give it well past the default timeout.
  // Analysis results are not in the read cache, but a run can log audit events
  // (narrator_failover) that /api/v2/receipts returns.
  return postJson<TriggerResult>("/api/v2/insights/trigger", { type }, ["receipts"], 90_000);
}

// Version axes (open endpoint). Mirrors server/api/v2_meta.py.

export type MetaView = {
  v2_status: string;
  versions: Record<string, string>;
  decision_record: string;
};

export function fetchMeta(): Promise<MetaView> {
  return getJson<MetaView>("/api/v2/meta");
}

export type AnalyticalTimeSettings = {
  time_zone: string;
  day_boundary_minutes: number;
  day_boundary: string;
  revision: number;
  sleep_day_assignment: string;
};

export type UpdateAnalyticalTimePayload = {
  time_zone: string;
  day_boundary_minutes: number;
};

export function fetchAnalyticalTime(): Promise<AnalyticalTimeSettings> {
  // Everyone in the house shares one time zone: a participant's days start when
  // the primary person's do, as on the server. Only changing it is primary-only.
  return getJson<AnalyticalTimeSettings>("/api/v2/settings/analytical-time", DEFAULT_TIMEOUT_MS, "neutral");
}

export function updateAnalyticalTime(
  payload: UpdateAnalyticalTimePayload,
): Promise<AnalyticalTimeSettings> {
  // The time basis decides day buckets, so any cached read can change.
  return putJson<AnalyticalTimeSettings>("/api/v2/settings/analytical-time", payload, "all");
}

// Save the time zone only while none was ever saved. The server decides, so two
// browsers at once, or a cached "nothing saved", can never replace a choice.
// False: somebody saved one before.
export async function saveFirstTimeZone(timeZone: string): Promise<boolean> {
  try {
    await putJson<AnalyticalTimeSettings>(
      "/api/v2/settings/analytical-time",
      { time_zone: timeZone, day_boundary_minutes: 0 },
      "all",
      DEFAULT_TIMEOUT_MS,
      { "If-None-Match": "*" },
    );
    return true;
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 412) throw error;
    invalidate("all");
    return false;
  }
}

// Messages this server sends to its person (/api/v2/messages). The destination
// goes in and never comes back: an answer has its kind and a masked tail.
export type MessageSettings = {
  weekly_note: boolean;
  feed_reminder: boolean;
  habit_line: boolean;
  include_numbers: boolean;
  note_weekday: number; // 0 is Monday
  note_hour: number;
  dashboard_url: string | null;
};

export type MessageDestinationView = { kind: string; hint: string; readable: boolean };

export type MessageDelivery = { kind: "weekly" | "gap" | "habit" | "test"; delivered_at: string };

export type MessageProblem = {
  kind: "weekly" | "gap" | "habit";
  due_on: string;
  answer: string;
  // Null when the server has stopped trying.
  next_try_at: string | null;
};

export type MessagesView = {
  can_store_destination: boolean;
  destination: MessageDestinationView | null;
  settings: MessageSettings;
  time_zone: string;
  next_note_at: string | null;
  last_delivered: MessageDelivery | null;
  problem: MessageProblem | null;
};

export type SaveMessagesPayload = MessageSettings & {
  destination?: { kind: string; fields: Record<string, string> };
};

export type MessagePreview = { title: string; lines: string[] };

export type MessageTestAnswer = { delivered: boolean; answer: string | null };

export const MESSAGES_CACHE_KEY = "messages";
// The server gives the other service a minute to answer.
const SEND_TIMEOUT_MS = 70_000;

export function fetchMessages(): Promise<MessagesView> {
  return getJson<MessagesView>("/api/v2/messages");
}

export function fetchMessagePreview(includeNumbers: boolean): Promise<MessagePreview> {
  return getJson<MessagePreview>(`/api/v2/messages/preview?include_numbers=${includeNumbers}`);
}

export function saveMessages(payload: SaveMessagesPayload): Promise<MessagesView> {
  return putJson<MessagesView>("/api/v2/messages", payload, [MESSAGES_CACHE_KEY]);
}

export function forgetMessageDestination(): Promise<MessagesView> {
  return deleteJson<MessagesView>("/api/v2/messages/destination", [MESSAGES_CACHE_KEY]);
}

export function sendTestMessage(): Promise<MessageTestAnswer> {
  return postJson<MessageTestAnswer>("/api/v2/messages/test", {}, [MESSAGES_CACHE_KEY], SEND_TIMEOUT_MS);
}

export type MomentKind =
  | "illness"
  | "alcohol"
  | "late_meal"
  | "travel"
  | "medication_change"
  | "supplement_change"
  | "hard_training"
  | "stress"
  | "caffeine"
  | "injury"
  | "menstrual"
  | "custom";

export type Moment = {
  id: number;
  kind: MomentKind;
  grade: "mild" | "moderate" | "severe" | null;
  title: string;
  note: string | null;
  start_at: string;
  end_at: string | null;
  created_at: string | null;
  updated_at: string | null;
};

export type MomentListResponse = { moments: Moment[]; count: number };

export type CreateMomentPayload = {
  kind: string;
  title: string;
  start_at: string;
  end_at?: string | null;
  grade?: string | null;
  note?: string | null;
};

export function fetchMoments(limit = 50): Promise<MomentListResponse> {
  return getJson<MomentListResponse>(`/api/v2/moments?limit=${limit}`);
}

export function createMoment(payload: CreateMomentPayload): Promise<Moment> {
  return postJson<Moment>("/api/v2/moments", payload, ["moments"]);
}

export function updateMoment(id: number, payload: CreateMomentPayload): Promise<Moment> {
  return putJson<Moment>(`/api/v2/moments/${id}`, payload, ["moments"]);
}

export function deleteMoment(id: number): Promise<{ ok: boolean }> {
  return deleteJson<{ ok: boolean }>(`/api/v2/moments/${id}`, ["moments"]);
}

// Data-readiness - Insight Action Loop card #1. Mirrors server/api/v2_readiness.py.

export type GateVerdict = {
  is_sufficient: boolean;
  missing: string | null;
  days_until_sufficient: number | null;
};

export type MetricReadiness = {
  metric_id: string;
  display_name: string;
  category: string | null;
  observation_count: number;
  days_with_data: number;
  first_observation_at: string | null;
  last_observation_at: string | null;
  // Keyed by analysis type (anomaly_detection, trend_analysis).
  analyzable: Record<string, GateVerdict>;
};

export type SourceReadiness = {
  source_plugin_id: string | null;
  observation_count: number;
  last_ingested_at: string | null;
};

export type Readiness = {
  as_of: string;
  last_observation_at: string | null;
  last_ingested_at: string | null;
  sources: SourceReadiness[];
  metrics: MetricReadiness[];
  summary: { metrics_with_data: number };
};

export function fetchReadiness(): Promise<Readiness> {
  // Per-metric coverage over the whole canonical store - the heaviest read
  // (it was the old first-byte bottleneck). The backend now SWR-caches both
  // aggregates (60s TTL); 10s covers the once-per-TTL refresh + cold start.
  return getJson<Readiness>("/api/v2/readiness", 10_000);
}

// Insights - Weekly Brief (narratives) + Evidence (findings).
// Mirrors server/api/v2_insights.py /latest + /findings.

export type Narrative = {
  insight_type: string;
  narrative: string;
  created_at: string | null;
};

// Last narrator attempt per job from analysis_runs - lets the brief card say
// "last attempt failed" instead of an indistinguishable "no briefing yet".
export type NarratorRun = {
  status: string; // "running" | "completed" | "skipped" | "failed"
  error: string | null;
  at: string | null;
  completed_at: string | null;
  provider: string | null;
};

export type InsightsLatest = {
  daily_briefing: Narrative | null;
  weekly_summary: Narrative | null;
  runs: {
    daily_briefing: NarratorRun | null;
    weekly_summary: NarratorRun | null;
  };
  // Which checks run by themselves and when. Missing on an older server.
  checks?: Checks;
};

// The FindingCard content model (additive) - the ONE card grammar the whole
// product speaks (web, Body Brief, agent surface). Mirrors
// packages/py/contracts/findings.py; V2Model has no alias generator, so wire
// keys are the snake_case field names. Every field is computed by the Brain-1
// statistical producers - the LLM never fills a card field.

export type CardDirection = "up" | "down" | "flat";
export type CardConfidence = "low" | "medium" | "high";

export type CardWindow = {
  label: string | null;
  start: string | null;
  end: string | null;
  n: number | null;
};

export type CardDelta = {
  absolute: number | null;
  pct: number | null;
  unit: string | null;
  direction: CardDirection | null;
};

export type CardEffectSize = {
  value: number | null;
  kind: string | null; // z_score | spearman_rho | slope_per_day | cohens_d ...
  label: string | null; // small | moderate | large | weak | strong
  p_value: number | null;
};

export type CardCoverage = {
  is_sufficient: boolean | null;
  observation_count: number | null;
  days_with_data: number | null;
  days_until_sufficient: number | null;
  note: string | null;
};

export type CardSource = {
  source_plugin_id: string | null;
  label: string | null;
};

export type CardConfounder = {
  kind: string;
  description: string;
  metric: string | null;
};

// Speaks the /api/v2/experiments/candidates vocabulary so next_question can be
// promoted straight into POST /api/v2/experiments with no parallel schema.
export type CardExperimentCandidate = {
  metric_a: string;
  metric_b: string;
  verdict: string | null;
  lever: string | null;
  outcome: string | null;
  suggested_protocol: string | null;
  required_days: number | null;
};

export type CardNextQuestion = {
  prose: string;
  experiment_candidate: CardExperimentCandidate | null;
};

export type FindingCard = {
  schema_version: number;
  claim: string;
  metric: string;
  finding_type: string | null;
  current_window: CardWindow | null;
  baseline_window: CardWindow | null;
  delta: CardDelta | null;
  effect_size: CardEffectSize | null;
  coverage: CardCoverage | null;
  sources: CardSource[];
  confidence: CardConfidence | null;
  limitations: string[];
  confounders: CardConfounder[];
  next_question: CardNextQuestion | null;
};

export type Finding = {
  id: number;
  finding_type: string | null;
  metric: string | null;
  severity: string | null;
  structured_data: Record<string, unknown>;
  created_at: string | null;
  // Additive FindingCard content model. A legacy finding persisted before the
  // card schema carries card=null + schema_version 0 - represented honestly,
  // never fabricated.
  card: FindingCard | null;
  schema_version: number;
};

export type FindingsList = {
  findings: Finding[];
  count: number;
};

export function fetchLatest(): Promise<InsightsLatest> {
  return getJson<InsightsLatest>("/api/v2/insights/latest");
}

export function fetchFindings(type?: string): Promise<FindingsList> {
  const query = type ? `?type=${encodeURIComponent(type)}` : "";
  return getJson<FindingsList>(`/api/v2/insights/findings${query}`);
}

// Persisted cross-metric correlations - the statistical engine's output; the
// web only renders them. Mirrors /api/v2/insights/correlations (fields come
// from structured_data, so every one is nullable on the wire).

export type Correlation = {
  metric_a: string | null;
  metric_b: string | null;
  coefficient: number | null;
  method: string | null;
  period_days: number | null;
  p_value: number | null;
  created_at: string | null;
};

export type CorrelationsList = { correlations: Correlation[]; count: number };

export function fetchCorrelations(period?: string): Promise<CorrelationsList> {
  const query = period ? `?period=${encodeURIComponent(period)}` : "";
  return getJson<CorrelationsList>(`/api/v2/insights/correlations${query}`);
}

// Experiment candidates - "what to try next". Mirrors
// server/api/v2_experiments.py /candidates.

export type ExperimentReadiness = {
  verdict: string; // "testable" | "not_controllable"
  lever: string | null;
  outcome: string | null;
  suggested_protocol: string | null;
  required_days: number | null;
  rationale: string;
};

export type Candidate = {
  metric_a: string;
  metric_b: string;
  coefficient: number | null;
  method: string | null;
  period_days: number | null;
  p_value: number | null;
  created_at: string | null;
  readiness: ExperimentReadiness;
};

export type Candidates = {
  candidates: Candidate[];
  count: number;
  testable_count: number;
};

export function fetchCandidates(): Promise<Candidates> {
  return getJson<Candidates>("/api/v2/experiments/candidates");
}

// Egress posture - "what leaves this host". Mirrors server/api/v2_privacy.py.

export type EgressClass = {
  payload_class: string;
  allowed: boolean;
  leaves_host: boolean;
  reason: string;
};

export type Privacy = {
  // False when both brief jobs are switched off; absent on an older server.
  briefs_enabled?: boolean;
  provider: string;
  destination: string; // "local" | "cloud"
  is_local: boolean;
  allow_cloud_egress: boolean;
  cloud_active: boolean;
  cloud_prompt_redaction?: boolean;
  raw_observations_leave_host: boolean;
  egress: EgressClass[];
};

export function fetchPrivacy(): Promise<Privacy> {
  return getJson<Privacy>("/api/v2/privacy");
}

// Re-exported for server callers; client components import it from ./narrator.
export { isNarratorOff } from "./narrator";

// Experiments - committed n-of-1 ABAB runs. Mirrors the lifecycle routes in
// server/api/v2_experiments.py (ExperimentView et al.).

export type Phase = {
  label: string; // "A" (baseline) | "B" (intervention)
  index: number;
  start: string;
  end: string;
};

export type Progress = {
  current_phase: string | null;
  day_index: number;
  total_days: number;
  days_remaining: number;
  is_complete: boolean;
  pct: number;
};

export type ExperimentResult = {
  kind: string; // "retrospective" | "controlled"
  computed_at: string;
  direction: string | null;
  diff: number | null;
  effect_size: number | null;
  p_value: number | null;
  inference: string | null;
  summary: string | null;
  n_a: number | null;
  n_b: number | null;
  mean_a: number | null;
  mean_b: number | null;
  n_blocks_used: number | null;
  caveat: string | null;
  adherence: Record<string, unknown> | null;
};

export type Experiment = {
  id: string;
  lever_metric_id: string;
  outcome_metric_id: string;
  lever: string; // human-readable tail
  outcome: string;
  design: string;
  block_days: number;
  start_date: string;
  hypothesis: string | null;
  status: string; // "collecting" | "completed" | "abandoned"
  created_at: string;
  calendar: Phase[];
  progress: Progress;
  results: Record<string, ExperimentResult>;
};

export type ExperimentList = {
  experiments: Experiment[];
  count: number;
};

export function fetchExperiments(status?: string): Promise<ExperimentList> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  return getJson<ExperimentList>(`/api/v2/experiments${query}`);
}

export function fetchExperiment(id: string): Promise<Experiment> {
  return getJson<Experiment>(`/api/v2/experiments/${id}`);
}

// Write helpers - server-side only, called from server actions (lib/actions.ts).

export function analyzeExperiment(id: string): Promise<Experiment> {
  return postJson<Experiment>(`/api/v2/experiments/${id}/analyze`, {}, []);
}

export function abandonExperiment(id: string): Promise<Experiment> {
  return postJson<Experiment>(`/api/v2/experiments/${id}/abandon`, {}, []);
}

// A fair test of one habit in the person's own words. Mirrors
// server/api/v2_habit_tests.py. The server sends the sides up to today and,
// before the end, no numbers.

export type HabitSide = "with" | "without";

export type HabitTestResult = {
  days_with: number;
  days_without: number;
  mean_with: number | null;
  mean_without: number | null;
  difference: number | null;
  one_in: number | null;
  detectable: number | null;
  days_missed: number;
  stretches: { side: HabitSide; first: string; last: string; with_value: number; possible: number }[];
};

export type HabitTest = {
  id: string;
  habit: string;
  label_with: string;
  label_without: string;
  outcome_metric_id: string;
  status: "running" | "finished" | "stopped";
  start_date: string;
  last_day: string;
  total_days: number;
  could_find: number | null;
  day: string; // today where the person lives
  day_number: number; // 0 before the start, total_days + 1 after the end
  today: { side: HabitSide; until: string; changes_today: boolean; missed: boolean } | null;
  sides: { side: HabitSide; first: string; last: string }[];
  counted_with: number | null;
  counted_without: number | null;
  missed_days: string[];
  finished_on: string | null;
  answer: "changed" | "no_clear_difference" | "not_enough_days" | null;
  result: HabitTestResult | null;
};

export type HabitTestChoice = {
  metric_id: string;
  days: number;
  enough: boolean;
  could_find: number | null;
};

export type HabitTestChoices = {
  choices: HabitTestChoice[];
  days_needed: number;
  days_looked_at: number;
};

export type StartHabitTestPayload = {
  habit: string;
  label_with: string;
  label_without: string;
  outcome_metric_id: string;
};

export async function fetchHabitTests(): Promise<HabitTest[]> {
  return (await getJson<{ tests: HabitTest[] }>("/api/v2/habit-tests")).tests;
}

// Reads three months of every result, which can take a small server some seconds.
export function fetchHabitTestChoices(): Promise<HabitTestChoices> {
  return getJson<HabitTestChoices>("/api/v2/habit-tests/choices", DAILY_TIMEOUT_MS);
}

export function startHabitTest(payload: StartHabitTestPayload): Promise<HabitTest> {
  return postJson<HabitTest>("/api/v2/habit-tests", payload, [], DAILY_TIMEOUT_MS);
}

export function stopHabitTest(id: string): Promise<HabitTest> {
  return postJson<HabitTest>(`/api/v2/habit-tests/${id}/stop`, {}, []);
}

export function markHabitDay(id: string, day: string, missed: boolean): Promise<HabitTest> {
  const path = `/api/v2/habit-tests/${id}/missed-days/${day}`;
  return missed ? putJson<HabitTest>(path, {}, []) : deleteJson<HabitTest>(path, []);
}

// Identity - Source / Device / Stream provenance (R2). Mirrors
// server/api/v2_identity.py. Streams join to sources on plugin_id; the
// dashboard renders this as the provenance / chain-of-origin surface.

export type SourceView = {
  id: string;
  plugin_id: string;
  display_name: string | null;
  first_seen_at: string;
  last_seen_at: string;
};

export type StreamView = {
  id: string;
  source_plugin_id: string;
  origin_key: string;
  device_label: string | null;
  first_seen_at: string;
  last_seen_at: string;
};

export type DeviceView = {
  device_label: string | null;
  stream_count: number;
  first_seen_at: string;
  last_seen_at: string;
};

export type SourcesResponse = { count: number; sources: SourceView[] };
export type StreamsResponse = { count: number; streams: StreamView[] };
export type DevicesResponse = { count: number; devices: DeviceView[] };

// Intelligence (LLM narrator) settings - the write surface. Mirrors
// server/api/v2_intelligence.py. Secrets are write-only: a key is sent in a
// request body and NEVER returned (the view carries only key_last4).

export type IntelMode = "off" | "local" | "cloud";

export type ConnectionView = {
  id: number;
  provider: string;
  display_name: string | null;
  base_url: string | null;
  destination: string; // "local" | "cloud"
  enabled: boolean;
  key_last4: string | null;
  last_test_status: string | null;
  last_test_at: string | null;
  model?: string | null; // present on the primary view
};

export type FallbackView = {
  priority: number;
  connection_id: number;
  provider: string | null;
  model: string;
  destination: string | null;
};

export type ConsentView = { granted: boolean; version: string | null; at: string | null };

export type IntelligenceView = {
  mode: IntelMode;
  managed_by_env: boolean;
  env_provider: string | null;
  allow_cloud_egress: boolean;
  redact_cloud_prompts: boolean;
  revision: number;
  consent: ConsentView;
  primary: ConnectionView | null;
  fallback: FallbackView[];
};

export type ConnectionInputPayload = {
  provider: string;
  model: string;
  base_url?: string | null;
  api_key?: string | null;
  display_name?: string | null;
};

export type PrimaryInputPayload = ConnectionInputPayload & {
  temperature?: number | null;
  max_tokens?: number | null;
};

export type ApplyIntelligencePayload = {
  mode: IntelMode;
  primary?: PrimaryInputPayload | null;
  fallback?: ConnectionInputPayload[] | null;
  redact_cloud_prompts?: boolean | null;
};

export type ConsentPayload = {
  granted: boolean;
  consent_version?: string | null;
  consent_text_hash?: string | null;
};

export type TestConnectionPayload = {
  connection_id?: number | null;
  provider?: string | null;
  model?: string | null;
  base_url?: string | null;
  api_key?: string | null;
};

export type TestConnectionResult = {
  ok: boolean;
  destination: string;
  model: string;
  latency_ms: number | null;
  error: string | null;
};

export type DetectCandidate = { url: string; reachable: boolean; models: string[] };
export type DetectLocalResult = { candidates: DetectCandidate[] };

export function fetchIntelligence(): Promise<IntelligenceView> {
  return getJson<IntelligenceView>("/api/v2/intelligence");
}

export function fetchDetectLocal(): Promise<DetectLocalResult> {
  return getJson<DetectLocalResult>("/api/v2/intelligence/detect-local");
}

export function applyIntelligence(body: ApplyIntelligencePayload): Promise<IntelligenceView> {
  // Privacy setting changes are logged as receipt events (the Today vault note).
  return putJson<IntelligenceView>("/api/v2/intelligence", body, ["receipts"]);
}

export function postConsent(body: ConsentPayload): Promise<IntelligenceView> {
  return postJson<IntelligenceView>("/api/v2/intelligence/consent", body, ["receipts"]);
}

export function postTestConnection(body: TestConnectionPayload): Promise<TestConnectionResult> {
  // The probe logs a provider_healthcheck audit event, which /api/v2/receipts returns.
  return postJson<TestConnectionResult>("/api/v2/intelligence/test-connection", body, ["receipts"]);
}

// Export - the per-metric CSV/JSON dump surface. Mirrors server/api/v2_export.py;
// metric names here are the legacy public export names (heart_rate, hrv, …),
// NOT ontology ids - always drive the UI from this list.

export type ExportMetricInfo = {
  metric: string;
  display_name: string;
  count: number;
  oldest: string | null;
  newest: string | null;
};

export function fetchExportMetrics(): Promise<ExportMetricInfo[]> {
  return getJson<ExportMetricInfo[]>("/api/v2/export/metrics", 10_000);
}

export function fetchSources(): Promise<SourcesResponse> {
  return getJson<SourcesResponse>("/api/v2/sources");
}

export function fetchStreams(): Promise<StreamsResponse> {
  return getJson<StreamsResponse>("/api/v2/streams");
}

export function fetchDevices(): Promise<DevicesResponse> {
  return getJson<DevicesResponse>("/api/v2/devices");
}

// Labs - blood test results (GET /api/v2/labs*). Mirrors server/api/v2_labs.py.
// Every result carries its own lab's printed range; results from different
// labs are separate rows and the server never averages them.
export type LabBand = "below" | "within" | "above" | "no_range" | "censored" | "unverified";

export type LabResult = {
  id: string;
  specimen_at: string;
  date_only: boolean;
  value: number;
  comparator: string | null;
  unit: string;
  display_unit: string;
  reference_low: number | null;
  reference_high: number | null;
  lab: string;
  stream_id: string;
  source_plugin_id: string;
  panel: string | null;
  quality_flags: string[];
  band: LabBand;
  band_fraction: number | null;
};

export type LabAssessment = {
  latest_band: LabBand;
  previous_specimen_at: string | null;
  previous_from_other_lab: boolean;
  change: number | null;
  change_pct: number | null;
  direction: "up" | "down" | "flat" | null;
  change_withheld: string | null;
  prior_count: number;
  prior_min: number | null;
  prior_max: number | null;
  versus_history: "below_prior_range" | "within_prior_range" | "above_prior_range" | null;
  outside_streak: number;
};

export type LabMarker = {
  loinc: string;
  metric_id: string;
  name: string;
  unit: string;
  display_unit: string;
  result_count: number;
  lab_count: number;
  first_specimen_at: string;
  last_specimen_at: string;
  results: LabResult[];
  assessment: LabAssessment | null;
  gap_count: number;
  related_metric_id: string | null;
};

export type LabSource = {
  stream_id: string;
  lab: string;
  source_plugin_id: string;
  result_count: number;
  first_specimen_at: string;
  last_specimen_at: string;
};

export type LabsOverview = { markers: LabMarker[]; labs: LabSource[]; count: number; result_count: number };

export type LabGap = {
  earlier_id: string;
  later_id: string;
  earlier_lab: string;
  later_lab: string;
  earlier_specimen_at: string;
  later_specimen_at: string;
  earlier_value: number;
  later_value: number;
  unit: string;
  days_apart: number;
  difference: number | null;
  difference_pct: number | null;
  earlier_band: LabBand;
  later_band: LabBand;
  bands_disagree: boolean;
};

export type LabCrossMatch = {
  related_metric_id: string;
  related_label: string;
  related_unit: string;
  stream_id: string | null;
  stream_label: string | null;
  card: FindingCard | null;
  reason: string | null;
};

export type LabMarkerDetail = LabMarker & { gaps: LabGap[]; cross_match: LabCrossMatch | null };

export function fetchLabs(): Promise<LabsOverview> {
  return getJson<LabsOverview>("/api/v2/labs");
}

export function fetchLabMarker(loinc: string): Promise<LabMarkerDetail> {
  return getJson<LabMarkerDetail>(`/api/v2/labs/${encodeURIComponent(loinc)}`);
}

// Year in Health (server/api/v2_year.py): one calendar year read as coverage.
// Masks hold one character per day of the window ("1" data, "0" none); the gap
// runs partition every "0". Headline numbers are per source, never averaged.
export type YearConfidence = "ok" | "low" | "none" | "future";

export type YearGap = {
  start: string;
  end: string;
  days: number;
  kind: "before_first" | "inside" | "after_last" | "no_data";
};

export type YearFamily = {
  id: string;
  label: string;
  metric_ids: string[];
  days_with_data: number;
  days_without_data: number;
  first_day: string | null;
  last_day: string | null;
  mask: string;
  gaps: YearGap[];
  longest_inside_gap: number;
  confidence: YearConfidence;
};

export type YearSource = {
  stream_id: string;
  label: string;
  source_plugin_id: string;
  first_day: string;
  last_day: string;
  days_with_data: number;
  months: number[];
  families: string[];
  first_seen_at: string | null;
  last_seen_at: string | null;
  new_this_year: boolean;
  stopped_this_year: boolean;
};

export type YearDeviceChange = {
  day: string;
  kind: "first_seen" | "last_seen";
  stream_id: string;
  label: string;
};

export type YearMonth = {
  month: number;
  days: number;
  days_with_data: number;
  coverage: number | null;
  families: string[];
  source_ids: string[];
  first_seen_ids: string[];
  last_seen_ids: string[];
  confidence: YearConfidence;
};

export type YearHeadline = {
  id: string;
  label: string;
  value: number;
  unit: string | null;
  stream_id: string | null;
  source_label: string | null;
  low: number | null;
  high: number | null;
  days: number | null;
  of_days: number | null;
  basis: string;
  confidence: YearConfidence;
};

export type YearWithheld = {
  id: string;
  label: string;
  stream_id: string | null;
  source_label: string | null;
  days: number;
  reason: string;
};

export type YearLimitation = { code: string; day: string | null; count: number | null };

export type YearInHealth = {
  year: number;
  owner_id: string;
  time_zone: string;
  day_boundary: string;
  generated_at: string;
  window_start: string;
  window_end: string;
  days_in_window: number;
  days_with_data: number;
  first_day: string | null;
  last_day: string | null;
  day_family_counts: number[];
  mask: string;
  gaps: YearGap[];
  longest_inside_gap: number;
  months: YearMonth[];
  families: YearFamily[];
  sources: YearSource[];
  device_changes: YearDeviceChange[];
  headlines: YearHeadline[];
  withheld: YearWithheld[];
  limitations: YearLimitation[];
  confidence: YearConfidence;
};

// A year of the canonical store is a heavy read on a large record (the API
// caches it); give it longer than the default card timeout.
const YEAR_TIMEOUT_MS = Number(process.env.API_YEAR_TIMEOUT_MS ?? 30000);

export function fetchYear(year: number): Promise<YearInHealth> {
  return getJson<YearInHealth>(`/api/v2/year/${year}`, YEAR_TIMEOUT_MS);
}

export type HealthAgeHabits = {
  resting_heart_rate: number | null;
  steps: number | null;
  sleep_hours: number | null;
  cardio_minutes: number | null;
};

export type HealthAgeSummary = {
  health_age: number | null;
  future_age: number | null;
  habits: HealthAgeHabits;
  days: Record<string, number>;
  parts: Record<string, number>;
  missing: string[];
  used_source_names: boolean;
  writer_backfill_needed: boolean;
  writer_match_ambiguous: boolean;
  daily_totals_need_backfill: string[];
  cardio_sync_coverage: "included" | "omitted" | "unverified";
  time_zone: string;
};

export type HealthAgeInputs = {
  age: number;
  time_zone?: string;
  steps?: number;
  sleep_hours?: number;
  cardio_minutes?: number;
};

export function fetchHealthAgeTimeZone(): Promise<{ time_zone: string }> {
  return getJson("/api/v2/health-age/time-zone");
}

export async function fetchHealthAge(inputs: HealthAgeInputs): Promise<HealthAgeSummary> {
  const path = scopePath("/api/v2/health-age", await currentOwner());
  if (path === null) throw new Error("Health Age is unavailable for this person.");
  return postJson<HealthAgeSummary>(path, inputs, [], YEAR_TIMEOUT_MS);
}

// People this Observatory holds data for (participant keys, migration 029).
// Mirrors server/api/v2_owners.py. The default owner comes first with a null
// label; a participant whose keys are all revoked stays listed (active false).
export type OwnerView = {
  id: string;
  label: string | null;
  is_default: boolean;
  active: boolean;
  scopes: string[];
  created_at: string | null;
  last_ingest_at: string | null;
};

export type OwnersResponse = { count: number; owners: OwnerView[] };

export function fetchOwners(): Promise<OwnersResponse> {
  return getJson<OwnersResponse>("/api/v2/owners");
}
