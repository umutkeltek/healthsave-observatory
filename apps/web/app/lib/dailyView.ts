import { english } from "./pageText";
import { type DailyBucket, type MetricDaily, type MetricSeries, SERIES_ROW_LIMIT, type SeriesPoint } from "./api";

// What the Signal chart draws for one range. The raw series route keeps only
// the newest SERIES_ROW_LIMIT readings, so a long range of a dense metric was
// cut to its last weeks. When the raw read is full, the page reads the daily
// route instead: one value per day for each device stream and scope, never
// averaged across sources.

const OWN_READINGS_SCOPE = "interval_component";
const SHORT_HISTORY_DAYS = 45;
const LONG_RANGES = new Set(["90d", "1y", "all"]);
const DAY_MS = 86_400_000;

export function isCutAtRowLimit(series: MetricSeries | null): boolean {
  return (series?.points.length ?? 0) >= SERIES_ROW_LIMIT;
}

// One chart line: a device stream (or a source without one) in one scope.
export function dailyGroupKey(bucket: Pick<DailyBucket, "stream_id" | "source_id" | "aggregation_scope">): string {
  return `${bucket.stream_id ?? bucket.source_id}|${bucket.aggregation_scope}`;
}

export function splitDailyGroupKey(key: string): { id: string; dayTotal: boolean } {
  const [id, scope = OWN_READINGS_SCOPE] = key.split("|");
  return { id, dayTotal: scope !== OWN_READINGS_SCOPE };
}

// Buckets as chart points. `source_id` carries the line key, so the page's
// per-source grouping keeps every device and scope on its own line.
export function dailyPoints(daily: MetricDaily): SeriesPoint[] {
  return daily.buckets
    .filter((bucket) => bucket.value !== null && Number.isFinite(bucket.value))
    .map((bucket) => ({
      t: bucket.t,
      value: bucket.value,
      code: null,
      unit: bucket.unit,
      source_id: dailyGroupKey(bucket),
      stream_id: bucket.stream_id,
      confidence: null,
      aggregation_scope: bucket.aggregation_scope,
    }))
    .sort((a, b) => Date.parse(a.t) - Date.parse(b.t));
}

// A daily point's date as the owner's calendar shows it. `t` is the owner's
// local midnight with its offset, so its date part is the day; formatting the
// instant instead would move it to the server's zone (a day early east of UTC).
export function dailyDateLabel(t: string, tr = english): string {
  const day = t.slice(0, 10);
  const instant = Date.parse(`${day}T12:00:00Z`);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day) || !Number.isFinite(instant)) return t;
  return new Date(instant).toLocaleDateString(tr.locale, { month: "short", day: "numeric", timeZone: "UTC" });
}

// Lines of a device's own readings. A day-total line is the phone's total over
// all sources, so it is never counted as one more source or compared with one.
export function readingLineKeys(keys: string[]): string[] {
  return keys.filter((key) => !splitDailyGroupKey(key).dayTotal);
}

export type DailyGroupSummary = {
  key: string;
  readings: number;
  numericReadings: number;
  lastAt: string;
};

export function dailyGroupSummaries(daily: MetricDaily): DailyGroupSummary[] {
  const byKey = new Map<string, DailyGroupSummary>();
  for (const bucket of daily.buckets) {
    const key = dailyGroupKey(bucket);
    const current = byKey.get(key);
    if (!current) {
      byKey.set(key, { key, readings: bucket.count, numericReadings: bucket.numeric_count, lastAt: bucket.last_at });
      continue;
    }
    current.readings += bucket.count;
    current.numericReadings += bucket.numeric_count;
    if (Date.parse(bucket.last_at) > Date.parse(current.lastAt)) current.lastAt = bucket.last_at;
  }
  return [...byKey.values()];
}

const ROLLUP_WORDS: Record<string, string> = {
  mean: "the day's average",
  sum: "the day's sum",
  day_total: "the day total the phone sent",
  phone_day_total: "the day's total on this phone",
  latest: "the day's last reading",
  min: "the day's lowest reading",
  max: "the day's highest reading",
  count: "the number of readings that day",
};

export function dailyValueWords(daily: MetricDaily, tr = english): string {
  const rollups = [...new Set(daily.buckets.map((bucket) => bucket.rollup))].filter((r) => r in ROLLUP_WORDS);
  return rollups.map((r) => tr.label(ROLLUP_WORDS[r])).join("; ");
}

export type ChartViewLabel = { kind: "daily" | "readings" | "cut"; text: string };

// The one line above the chart that says which view it shows.
export function chartViewLabel(
  series: MetricSeries | null,
  daily: MetricDaily | null,
  dailyFailed: boolean, tr = english,
): ChartViewLabel | null {
  const limit = SERIES_ROW_LIMIT.toLocaleString(tr.locale);
  if (daily) {
    const words = dailyValueWords(daily, tr);
    return {
      kind: "daily",
      text:
        tr("Daily view: one value per day for each source{0}. ", words ? ` (${words})` : "") +
        tr("This range holds {0} readings, ", daily.reading_count.toLocaleString(tr.locale)) +
        tr("more than the {0} that can be drawn one by one.", limit),
    };
  }
  if (dailyFailed) {
    return {
      kind: "cut",
      text: tr("Showing only the newest {0} readings. The daily view of the whole range could not be read right now.", limit),
    };
  }
  const count = series?.points.length ?? 0;
  if (count === 0) return null;
  return { kind: "readings", text: tr("Every reading: {0} readings, each drawn as it arrived.", count.toLocaleString(tr.locale)) };
}

// One honest note when a long range holds only a few weeks of phone data. It
// names both causes: the iPhone app's first sync sends up to the last 30 days and
// older days come through Backfill, and since iOS 27 Apple Health can share
// data only from a date the person chose. The server cannot tell which one
// applies, and the note never asks the person to share more.
export function shortHistoryNote(args: {
  range: string;
  earliest: string | null;
  fromPhone: boolean;
  complete: boolean;
  now: Date;
}, tr = english): string | null {
  const { range, earliest, fromPhone, complete, now } = args;
  if (!LONG_RANGES.has(range) || !fromPhone || !complete || !earliest) return null;
  const first = Date.parse(earliest);
  if (!Number.isFinite(first)) return null;
  const days = Math.max(1, Math.ceil((now.getTime() - first) / DAY_MS));
  if (days >= SHORT_HISTORY_DAYS) return null;
  return (
    tr("Only {0} {1} on this server so far. ", days, days === 1 ? tr("day is") : tr("days are")) +
    tr("The HealthSave iPhone app's first sync sends up to the last 30 days; older readings arrive when Backfill Past Data finishes in the app (it runs while the app is open). ") +
    tr("Apple Health may also share only part of your history: since iOS 27 it can let HealthSave read data from a chosen date only, and days before that date are not sent to this server. ") +
    tr("You can see this choice in the iPhone's Health settings, under Data Access & Devices → HealthSave.")
  );
}
