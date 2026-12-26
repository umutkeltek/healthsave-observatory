import { english } from "./pageText";
// Shared server-side loaders for the dashboard views. Each wraps a fetcher in a
// graceful null so a card can render its own "backend unreachable" state instead
// of crashing the page. Reused across the Overview and the per-view routes.
//
// The hot read paths are wrapped in React cache(): the layout chrome and
// several Suspense-streamed sections read the same surfaces (readiness,
// privacy, latest, findings) in one render pass, and cache() collapses those
// to a single upstream fetch per request.

import { cache } from "react";

import {
  ApiError,
  currentOwner,
  type AnalyticalTimeSettings,
  type Candidates,
  type Correlation,
  type ExperimentList,
  type ExportMetricInfo,
  fetchAnalyticalTime,
  fetchCandidates,
  fetchCorrelations,
  fetchExperiments,
  fetchExportMetrics,
  fetchFindings,
  fetchHabitTestChoices,
  fetchHabitTests,
  fetchIntelligence,
  fetchLabMarker,
  fetchLabs,
  fetchLatest,
  fetchMessages,
  fetchMetrics,
  fetchMoments,
  fetchNarratives,
  fetchOwners,
  fetchPrivacy,
  fetchReadiness,
  fetchReceipts,
  fetchDaily,
  fetchSeries,
  fetchSeriesBatch,
  fetchSources,
  fetchStreams,
  fetchYear,
  type Finding,
  type HabitTest,
  type HabitTestChoices,
  type IntelligenceView,
  type LabMarkerDetail,
  type LabsOverview,
  type InsightsLatest,
  MESSAGES_CACHE_KEY,
  type MessagesView,
  type MetricDaily,
  type MetricSeries,
  type MetricSummary,
  type Moment,
  type NarrativeHistoryItem,
  OWNERS_CACHE_KEY,
  OWNERS_TTL_MS,
  type OwnerView,
  type Privacy,
  type Readiness,
  type Receipts,
  type SourceView,
  type StreamView,
  type YearInHealth,
} from "./api";
import { isCutAtRowLimit } from "./dailyView";
import { type AnalyticalTimeBasis, isReadableZone, UTC_TIME_BASIS } from "./analyticalTime";
import { formatAgo } from "./format";
import { isNarratorQuiet } from "./narrator";
import { hasUsablePoints, type RangeSeries } from "./ranges";
import { ownerCacheKey, PRIMARY_ONLY } from "./participants";
import { forgetSwrValue, swrCache } from "./ttlCache";

// The one logged choke point for swallowed fetch failures: a card rendering
// its empty state is fine UX, but the operator debugging "dashboard shows
// nothing" needs the 401-vs-timeout-vs-refused distinction in the server log.
// Deduped per label+message so a hot page doesn't spam.
const _warned = new Set<string>();
function swallow(label: string, error: unknown): null {
  // A primary-only surface while a participant is selected is not a failure.
  if (error instanceof ApiError && error.detail === PRIMARY_ONLY) return null;
  const message = error instanceof Error ? error.message : String(error);
  const key = `${label}:${message}`;
  if (!_warned.has(key)) {
    _warned.add(key);
    console.warn(`[load] ${label} degraded to null: ${message}`);
  }
  return null;
}

// Process-level SWR keyed per person: with a participant selected (migration
// 029) a cached answer for one person must never serve another.
async function ownerSwr<T>(key: string, ttlMs: number, fetcher: () => Promise<T>): Promise<T> {
  return swrCache(ownerCacheKey(key, await currentOwner()), ttlMs, fetcher);
}

// The people this Observatory holds data for; the shell shows its participant
// switcher only when there is more than one. Not person data, so one cache key.
export const safeOwners = cache(async (): Promise<OwnerView[] | null> => {
  try {
    return (await swrCache(OWNERS_CACHE_KEY, OWNERS_TTL_MS, fetchOwners)).owners;
  } catch (error) {
    return swallow("owners", error);
  }
});

// Curated sparkline metrics for the Data view grid. Each is a real ontology
// metric_id the v2 series endpoint serves; an empty one renders its own state.
// Default Today grid: the cardiovascular core + the activity/mobility surface
// the iOS device actually has. Walking metrics were added when full-export
// support landed — they're sparse but real, so the UI must surface them so
// users see they exist and have data, not bury them.
export const GRID_METRICS: { id: string; title: string }[] = [
  { id: "vital.heart_rate", title: "Heart Rate" },
  { id: "vital.resting_heart_rate", title: "Resting Heart Rate" },
  { id: "vital.walking_heart_rate_average", title: "Walking Heart Rate" },
  { id: "vital.hrv_sdnn", title: "Heart Rate Variability (SDNN)" },
  { id: "vital.respiratory_rate", title: "Respiratory Rate" },
  { id: "mobility.walking_speed", title: "Walking Speed" },
  { id: "mobility.walking_step_length", title: "Step Length" },
  { id: "activity.steps", title: "Steps" },
  { id: "activity.exercise_minutes", title: "Exercise Minutes" },
  { id: "activity.active_energy", title: "Active Energy" },
  { id: "body.weight", title: "Body Weight" },
];

export async function safeAnalyticalTime(): Promise<AnalyticalTimeSettings | null> {
  try {
    return await swrCache("analytical-time", 30_000, fetchAnalyticalTime);
  } catch (error) {
    return swallow("analytical-time", error);
  }
}

export const safeMessages = cache(async (): Promise<MessagesView | null> => {
  try {
    return await fetchMessages();
  } catch (error) {
    return swallow("messages", error);
  }
});

// Whether anything about this person goes out by itself, for the places that
// say what leaves the server. One of them is on every page, so the answer may
// be a minute old. Null: it could not be read, so nothing may be claimed.
export async function messagesLeave(): Promise<boolean | null> {
  try {
    return sendsMessages(await ownerSwr(MESSAGES_CACHE_KEY, 60_000, fetchMessages));
  } catch (error) {
    // A participant has no messages, and neither has a server older than them.
    if (error instanceof ApiError && (error.detail === PRIMARY_ONLY || error.status === 404)) return false;
    return swallow("messages", error);
  }
}

export function sendsMessages({ destination, settings }: MessagesView): boolean {
  return destination !== null && (settings.weekly_note || settings.feed_reminder || settings.habit_line);
}

// Whose midnight cuts the days on every page. When the zone cannot be read
// the days are UTC days, and each page names the zone it used.
export async function safeTimeBasis(): Promise<AnalyticalTimeBasis> {
  const saved = await safeAnalyticalTime();
  return saved && isReadableZone(saved.time_zone) ? saved : UTC_TIME_BASIS;
}

// One series read, three outcomes. The backend's 404 means it does not know
// the metric: "not-found", which is not an outage.
export type SeriesRead =
  | { kind: "series"; series: MetricSeries }
  | { kind: "not-found" }
  | { kind: "unreachable" };

export async function safeSeriesRead(id: string, range = "7d"): Promise<SeriesRead> {
  try {
    return { kind: "series", series: await ownerSwr(`series:${id}:${range}`, 30_000, () => fetchSeries(id, range)) };
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return { kind: "not-found" };
    swallow("loader", error);
    return { kind: "unreachable" };
  }
}

export async function safeSeries(id: string, range = "7d"): Promise<MetricSeries | null> {
  const read = await safeSeriesRead(id, range);
  return read.kind === "series" ? read.series : null;
}

// One request for many metrics, keyed by metric id. Falls back to the
// per-metric endpoint when /api/v2/series is unavailable (older backend), so
// a newer web can deploy ahead of the API without blanking the grid. The
// cache key is the joined id string - call through safeSeriesMany.
const batchSeriesCached = cache(
  async (idsKey: string, range: string): Promise<Map<string, MetricSeries>> => {
    const ids = idsKey.split("\u0000");
    const map = new Map<string, MetricSeries>();
    try {
      const batch = await ownerSwr(`series-batch:${idsKey}:${range}`, 30_000, () =>
        fetchSeriesBatch(ids, range),
      );
      for (const item of batch.series) {
        if (item.metric && item.points) {
          map.set(item.metric.id, {
            metric: item.metric,
            range: batch.range,
            start: batch.start,
            end: batch.end,
            points: item.points,
            ...(item.day_totals && { day_totals: item.day_totals, phone_today: item.phone_today }),
          });
        } else if (item.error) {
          // A typo'd pinned/grid id should be visible, not a forever-empty card.
          swallow("series-batch-item", new Error(`${item.metric_id}: ${item.error}`));
        }
      }
      return map;
    } catch (error) {
      // Documented fallback for an older backend without /api/v2/series (404)
      // - but a 500/timeout/auth failure lands here too, so log before
      // fanning out or a batch-endpoint regression stays invisible.
      swallow("series-batch", error);
      const series = await Promise.all(ids.map((id) => safeSeries(id, range)));
      for (const s of series) if (s) map.set(s.metric.id, s);
      return map;
    }
  },
);

export function safeSeriesMany(ids: string[], range = "7d"): Promise<Map<string, MetricSeries>> {
  // NUL separator: ids are cookie-influenced strings, so a comma join could
  // collide ("a,b"+"c" vs "a"+"b,c"); NUL can't appear in a metric id.
  return batchSeriesCached(ids.join("\u0000"), range);
}

// The static registry catalog, the two heavy coverage reads, and the series
// batch/per-metric reads ride the process-level SWR cache: first request
// after boot pays the real cost, every later page view is served instantly
// and refreshed in the background.
export const safeMetrics = cache(async (): Promise<MetricSummary[] | null> => {
  try {
    return await ownerSwr("metrics-catalog", 300_000, fetchMetrics);
  } catch (error) {
    return swallow("loader", error);
  }
});

export const safeReadiness = cache(async (): Promise<Readiness | null> => {
  try {
    const key = ownerCacheKey("readiness", await currentOwner());
    const coverage = await swrCache(key, 30_000, fetchReadiness);
    if (coverage.metrics.length === 0) forgetSwrValue(key, coverage);
    return coverage;
  } catch (error) {
    return swallow("loader", error);
  }
});

export const safeLatest = cache(async (): Promise<InsightsLatest | null> => {
  try {
    return await fetchLatest();
  } catch (error) {
    return swallow("loader", error);
  }
});

export const safeFindings = cache(async (): Promise<Finding[] | null> => {
  try {
    return (await fetchFindings()).findings;
  } catch (error) {
    return swallow("loader", error);
  }
});

export const safeExportMetrics = cache(async (): Promise<ExportMetricInfo[] | null> => {
  try {
    // Counts one full-table aggregate per exportable metric - ride the SWR
    // cache like the other heavy coverage reads.
    return await ownerSwr("export-metrics", 60_000, fetchExportMetrics);
  } catch (error) {
    return swallow("loader", error);
  }
});

export const safeCorrelations = cache(async (): Promise<Correlation[] | null> => {
  try {
    return (await fetchCorrelations()).correlations;
  } catch (error) {
    return swallow("loader", error);
  }
});

export async function safeCandidates(): Promise<Candidates | null> {
  try {
    return await fetchCandidates();
  } catch (error) {
    return swallow("loader", error);
  }
}

export async function safeExperiments(): Promise<ExperimentList | null> {
  try {
    return await fetchExperiments();
  } catch (error) {
    return swallow("loader", error);
  }
}

// Not held between requests: after midnight the line on Today must change side.
export const safeHabitTests = cache(async (): Promise<HabitTest[] | null> => {
  try {
    return await fetchHabitTests();
  } catch (error) {
    return swallow("habit tests", error);
  }
});

export async function safeHabitTestChoices(): Promise<HabitTestChoices | null> {
  try {
    return await fetchHabitTestChoices();
  } catch (error) {
    return swallow("habit test choices", error);
  }
}

export const safePrivacy = cache(async (): Promise<Privacy | null> => {
  try {
    return await fetchPrivacy();
  } catch (error) {
    return swallow("loader", error);
  }
});

export const safeReceipts = cache(async (): Promise<Receipts | null> => {
  try {
    return await ownerSwr("receipts", 60_000, () => fetchReceipts());
  } catch (error) {
    return swallow("loader", error);
  }
});

export const safeNarratives = cache(async (): Promise<NarrativeHistoryItem[] | null> => {
  try {
    return (await fetchNarratives()).narratives;
  } catch (error) {
    return swallow("loader", error);
  }
});

export async function safeIntelligence(): Promise<IntelligenceView | null> {
  try {
    return await fetchIntelligence();
  } catch (error) {
    return swallow("loader", error);
  }
}

// Shared "is there anything to show?" verdict for the Today page's streamed
// sections. Every input is cache()'d, so each section can ask independently
// at the cost of one upstream read per surface per request.
//
// Three-way on purpose: "empty" (backend answered, no data yet - keep
// syncing) and "unreachable" (every read failed - wrong API_BASE/API_KEY or
// backend down) demand DIFFERENT user actions; collapsing them made the hero
// tell a misconfigured user to sync forever. The loaders only return null on
// a thrown fetch, so all-null ⇒ unreachable.
export type DataState = "data" | "empty" | "unreachable";

// True when a participant is being viewed: primary-only reads (findings,
// correlations, briefs, experiments) are then withheld, not failed.
export async function viewingParticipant(): Promise<boolean> {
  return (await currentOwner()) !== null;
}

export async function dataState(): Promise<DataState> {
  const [readiness, latest, findings] = await Promise.all([
    safeReadiness(),
    safeLatest(),
    safeFindings(),
  ]);
  const hasData =
    (readiness?.metrics.length ?? 0) > 0 ||
    Boolean(latest?.daily_briefing) ||
    (findings?.length ?? 0) > 0;
  if (hasData) return "data";
  if (readiness === null && latest === null && findings === null) return "unreachable";
  return "empty";
}

export async function hasAnyData(): Promise<boolean> {
  return (await dataState()) === "data";
}

// ── Range-fallback loader ────────────────────────────────────────────────
// When the requested range answers with no usable readings, re-read the
// widest window so the view can show the data that does exist - as a
// "fallback" the caller must label as all time (see rangeSeriesView). A
// requested range that could not be read is "unreachable": never answer a
// failed read with another window's data.
export async function safeSeriesForRange(id: string, range: string): Promise<RangeSeries> {
  const requested = await safeSeries(id, range);
  if (requested === null) return { kind: "unreachable" };
  if (hasUsablePoints(requested)) return { kind: "requested", series: requested };
  if (range === "all") return { kind: "empty", olderData: "none" };
  const allTime = await safeSeries(id, "all");
  if (allTime === null) return { kind: "empty", olderData: "unknown" };
  if (hasUsablePoints(allTime)) return { kind: "fallback", series: allTime };
  return { kind: "empty", olderData: "none" };
}

export async function safeDaily(id: string, range: string, activityTotals = false): Promise<MetricDaily | null> {
  try {
    const key = `daily:${id}:${range}${activityTotals ? ":activity" : ""}`;
    return await ownerSwr(key, 30_000, () => fetchDaily(id, range, activityTotals));
  } catch (error) {
    return swallow("loader", error);
  }
}

// The Signal chart's read: the raw range, plus the daily view when the raw
// read was cut at the row limit. A fallback read is all time, so its daily
// view is all time too. `dailyFailed` means the chart shows the cut readings
// and must say so.
export type ChartRead = { read: RangeSeries; daily: MetricDaily | null; dailyFailed: boolean };

export async function safeChartForRange(id: string, range: string): Promise<ChartRead> {
  const read = await safeSeriesForRange(id, range);
  if ((read.kind !== "requested" && read.kind !== "fallback") || !isCutAtRowLimit(read.series)) {
    return { read, daily: null, dailyFailed: false };
  }
  const daily = await safeDaily(id, read.kind === "fallback" ? "all" : range);
  return { read, daily, dailyFailed: daily === null };
}

// Identity / provenance loaders - the Sources view. Each returns the inner
// array (mirroring safeFindings) and degrades to null when the backend is
// unreachable so the page can fall back to a clearly-labelled demo.

export async function safeMoments(limit = 50): Promise<Moment[]> {
  try {
    const result = await ownerSwr("moments", 30_000, () => fetchMoments(limit));
    return result.moments;
  } catch (error) {
    return swallow("moments", error) ?? [];
  }
}

// Labs: null means "backend unreachable" (the page says so); an empty record
// is a real LabsOverview with no markers.
export async function safeLabs(): Promise<LabsOverview | null> {
  try {
    return await fetchLabs();
  } catch (error) {
    return swallow("labs", error);
  }
}

export async function safeLabMarker(loinc: string): Promise<LabMarkerDetail | null> {
  try {
    return await fetchLabMarker(loinc);
  } catch (error) {
    return swallow("labs", error);
  }
}

// Year in Health. `summary` null with `notStarted` false means the backend
// failed or is unreachable (the page says so). `notStarted` means the year has
// not begun in the person's own time zone (the API's 422), which the server's
// clock cannot know: around New Year the page falls back to the year before.
// Not cached here: the API caches the year under the owner's last ingest time
// and time setting, so a sync shows on the next page view.
export type YearLoad = { summary: YearInHealth | null; notStarted: boolean };

export async function loadYear(year: number): Promise<YearLoad> {
  try {
    return { summary: await fetchYear(year), notStarted: false };
  } catch (error) {
    if (error instanceof ApiError && error.status === 422) return { summary: null, notStarted: true };
    return { summary: swallow("year", error), notStarted: false };
  }
}

export async function safeSources(): Promise<SourceView[] | null> {
  try {
    return (await fetchSources()).sources;
  } catch (error) {
    return swallow("loader", error);
  }
}

export async function safeStreams(): Promise<StreamView[] | null> {
  try {
    return (await fetchStreams()).streams;
  } catch (error) {
    return swallow("loader", error);
  }
}

// Recent values per readiness metric, for the inline row sparklines. Best-effort
// - a metric with no series just renders without one.
//
// Only the most-populated metrics get a sparkline: fetching a 30d series for
// EVERY metric is an N+1 storm that dominates home-page load at real scale
// (dozens of metrics x a series query each). The rest of the rows render
// gracefully without a sparkline.
const READINESS_SPARKLINE_LIMIT = 8;

export async function loadReadinessSparklines(
  readiness: Readiness | null,
): Promise<Record<string, number[]>> {
  if (!readiness) return {};
  const top = [...readiness.metrics]
    .sort((a, b) => (b.observation_count ?? 0) - (a.observation_count ?? 0))
    .slice(0, READINESS_SPARKLINE_LIMIT);
  const map = await safeSeriesMany(
    top.map((metric) => metric.metric_id),
    "30d",
  );
  const entries = top.map((metric) => {
    const series = map.get(metric.metric_id);
    const values = series
      ? series.points.map((p) => p.value).filter((v): v is number => v !== null)
      : [];
    return [metric.metric_id, values] as const;
  });
  return Object.fromEntries(entries);
}

// The shell's egress-posture chip, derived from the same privacy read the
// /privacy page uses. A narrator-off / no-egress host shows honestly as
// "on-host · no egress" instead of being bucketed as cloud; `ok=false` only
// when data *actually* leaves (a cloud provider with the opt-in active).
export type PostureChip = { text: string; ok: boolean };

export function postureChip(privacy: Privacy | null, tr = english, messages: boolean | null = false): PostureChip {
  // The privacy read failed: the posture is unknown. Never show the safe
  // (green) state for something that could not be checked.
  if (!privacy) return { text: tr("posture unknown"), ok: false };
  if (isNarratorQuiet(privacy)) {
    if (messages === null) return { text: tr("on-host"), ok: true };
    return { text: messages ? tr("on-host · except your messages") : tr("on-host · no egress"), ok: true };
  }
  if (privacy.is_local) return { text: tr("local · {0}", privacy.provider), ok: true };
  if (privacy.cloud_active) return { text: tr("cloud · {0}", privacy.provider), ok: false };
  return { text: tr("cloud (off) · {0}", privacy.provider), ok: true };
}

// "2h ago" style relative label for the shell's sync status. Server-side only.
// Delegates to the shared formatter so there's one definition of relative time.
export function agoLabel(iso: string | null | undefined, tr = english): string {
  return formatAgo(iso, tr);
}
