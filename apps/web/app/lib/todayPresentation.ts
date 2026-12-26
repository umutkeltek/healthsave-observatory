import { english, type PageText } from "./pageText";
import {
  analyticalDayKey,
  type AnalyticalTimeBasis,
  calendarDayKey,
  dayTotalKey,
  isDayTotal,
  localMidnightMs,
  metricBasis,
  UTC_TIME_BASIS,
  readingDayKey,
} from "./analyticalTime";
import type { Finding, MetricSeries, SeriesPoint } from "./api";
import { findingGroups, type FindingGroup } from "./findingGroups";
import { groupFindingsForDisplay } from "./findingPresentation";
import { formatAgo } from "./format";
import { hasDailyTotalSemantics, hasOwnerDailyTotalSemantics } from "./series";
import { deriveNight, groupSleepNights } from "./sleep";

type Reading = SeriesPoint & { value: number };
export const DEFAULT_TODAY_METRICS = [
  { id: "sleep.duration", title: "Sleep" },
  { id: "vital.resting_heart_rate", title: "Resting heart rate" },
  { id: "vital.hrv_sdnn", title: "HRV · SDNN" },
  { id: "vital.hrv_rmssd", title: "HRV · RMSSD" },
  { id: "vital.respiratory_rate", title: "Respiratory rate" },
  { id: "activity.steps", title: "Steps" },
  { id: "activity.active_energy", title: "Active energy" },
];

// Default readings shown only when they hold data. Most records carry SDNN
// alone; an RMSSD card would then only say "no readings". When RMSSD does
// stream (iPhone on iOS 27, Android, Whoop) it gets its own card beside SDNN.
export const OPTIONAL_TODAY_METRICS: ReadonlySet<string> = new Set(["vital.hrv_rmssd"]);

export function presentTodayDefs<T extends { id: string }>(
  defs: T[],
  pinned: boolean,
  series: ReadonlyMap<string, MetricSeries | null>,
): T[] {
  if (pinned) return defs;
  return defs.filter(
    (def) => !OPTIONAL_TODAY_METRICS.has(def.id) || todayReadings(series.get(def.id) ?? null).length > 0,
  );
}

export type RecoveryRecency = "current" | "older" | "unknown";
export function recoveryRecency(
  computedAt: string | null | undefined,
  now = Date.now(),
): RecoveryRecency {
  const time = computedAt ? Date.parse(computedAt) : NaN;
  if (!Number.isFinite(time) || time > now) return "unknown";
  return now - time < 24 * 3_600_000 ? "current" : "older";
}

export type TodayRange = 7 | 30;
export function todaySelection(
  params: { get: (key: string) => string | null } | null,
  ids: string[],
  initialId: string,
) {
  const requestedId = params?.get("metric");
  return {
    selectedId:
      requestedId && ids.includes(requestedId) ? requestedId : initialId,
    range: (params?.get("range") === "7d" ? 7 : 30) as TodayRange,
  };
}

export function todaySelectionUrl(
  currentUrl: string,
  id: string,
  range: TodayRange,
) {
  const url = new URL(currentUrl);
  url.searchParams.set("metric", id);
  url.searchParams.set("range", `${range}d`);
  return `${url.pathname}${url.search}${url.hash}`;
}

export type TodayTrendOption = {
  id: string;
  title: string;
  unit: string | null;
  source: string;
  kind: "daily-total" | "nightly" | "daily-median";
  days: { date: string; value: number }[];
  today: string; // the local date the windows end on, for this kind of reading
  dayLabel: string; // whose midnight the dates follow, in words
  latestAt: string | null;
};

// Keep the last canonical snapshot of each day, never sum or average snapshots.
export function dailyReadings(
  readings: Reading[],
  basis: AnalyticalTimeBasis,
): { date: string; value: number }[] {
  if (!hasDailyTotalSemantics(readings)) return dailyMedians(readings, basis);
  const days = new Map<string, { date: string; value: number }>();
  for (const point of [...readings].sort(
    (a, b) => Date.parse(a.t) - Date.parse(b.t),
  )) {
    const date = dayTotalKey(point.t, basis);
    if (date) days.set(date, { date, value: point.value });
  }
  return [...days.values()];
}

// The date "today" has on a chart. A day total counts from the phone's
// midnight; everything else counts from the hour the person's day starts.
export function todayKey(kind: "day-total" | "readings", basis: AnalyticalTimeBasis, now: string): string {
  const key = kind === "day-total" ? calendarDayKey(now, basis) : analyticalDayKey(now, basis);
  if (!key) throw new Error(`not a moment: ${now}`);
  return key;
}

// Windows end today, not at the last observation: stale data stays visibly stale.
export function trendWindow(
  days: TodayTrendOption["days"],
  count: number,
  today: string,
) {
  const end = Date.parse(`${today}T00:00:00Z`);
  const start = end - (count - 1) * 86_400_000;
  return days.filter(
    ({ date }) => Date.parse(date) >= start && Date.parse(date) <= end,
  );
}

// What the big chart shows before the person picks a reading: the usual first
// one if it draws a line, else the first reading that does, else any with a day.
export function openingTrend(
  options: TodayTrendOption[],
  usual: TodayTrendOption,
  count: number,
): TodayTrendOption {
  const inOrder = [usual, ...options];
  const recorded = (item: TodayTrendOption) => trendWindow(item.days, count, item.today).length;
  return (
    inOrder.find((item) => recorded(item) >= 2) ??
    inOrder.find((item) => recorded(item) === 1) ??
    usual
  );
}

export type WeekSummary = {
  latest: { value: number; when: string } | null;
  average: number | null;
};

// The last week on the person's own calendar. Today's total still grows until
// midnight, so the average of a day total takes the seven finished days before
// today; single readings count from the last seven days, today included.
export function weekSummary(
  series: MetricSeries | null,
  saved: AnalyticalTimeBasis,
  now: string,
  tr = english,
): WeekSummary {
  const basis = series ? metricBasis(series.metric.id, saved) : saved;
  const readings = todayReadings(series, basis);
  const totals = hasDailyTotalSemantics(readings);
  const today = todayKey(totals ? "day-total" : "readings", basis, now);
  const recent = readings.flatMap((point) => {
    const date = readingDayKey(point, basis);
    return date && trendWindow([{ date, value: point.value }], totals ? 8 : 7, today).length ? [{ ...point, date }] : [];
  });
  const latest = recent.at(-1);
  const counted = totals ? recent.filter((point) => point.date !== today) : recent;
  return {
    latest: latest
      ? {
          value: latest.value,
          when: !totals ? formatAgo(latest.t, tr) : latest.date === today ? tr("today so far") : readingDate(latest.date, tr),
        }
      : null,
    average: counted.length ? counted.reduce((sum, point) => sum + point.value, 0) / counted.length : null,
  };
}

// Takes a date (YYYY-MM-DD), not a moment: a date has no time zone, so it is
// written exactly as it stands.
export function readingDate(day: string, tr = english): string {
  return new Date(`${day}T00:00:00Z`).toLocaleDateString(tr.locale, {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
}

// When the newest reading was taken. A day total carries the midnight its day
// began, so its age in hours would only tell the time of day.
export function lastReadingLabel(
  at: string | null | undefined,
  dayTotal: boolean,
  basis: AnalyticalTimeBasis,
  tr = english,
  now: string = new Date().toISOString(),
): string {
  const day = at && dayTotal ? dayTotalKey(at, basis) : null;
  if (!day) return formatAgo(at, tr);
  return day === todayKey("day-total", basis, now) ? tr("today so far") : readingDate(day, tr);
}

export function findingEvidenceHref(id: number): string {
  return `/findings?finding=${id}#selected-finding`;
}

function validReadings(series: MetricSeries): Reading[] {
  return series.points
    .filter(
      (point): point is Reading =>
        point.value !== null &&
        Number.isFinite(point.value) &&
        Number.isFinite(Date.parse(point.t)),
    )
    .sort((a, b) => Date.parse(a.t) - Date.parse(b.t));
}

// The iPhone total covers its own apps and rings. Only a larger Android
// phone total can replace it. Without it, choose the largest device total.
export function phoneReadings(series: MetricSeries, basis: AnalyticalTimeBasis): Reading[] {
  const owner = new Map<string, Reading>();
  const totals = new Map<string, Map<string, number>>();
  const streams = new Map<string, Map<string, number>>();
  const sources = new Map<string, string>();
  for (const [stream, days] of Object.entries(series.phone_days ?? {})) {
    totals.set(stream, new Map(Object.entries(days)));
  }
  for (const point of validReadings(series)) {
    if (point.aggregation_scope === "owner_all_source_day_total") {
      const date = readingDayKey(point, basis);
      if (date && point.value > (owner.get(date)?.value ?? -Infinity)) owner.set(date, point);
      continue;
    }
    const stream = point.stream_id ?? point.source_id;
    sources.set(stream, point.source_id);
    if (point.phone_day && totals.get(stream)?.has(point.phone_day)) continue;
    const date = readingDayKey(point, basis);
    if (!date) continue;
    const snapshot = isDayTotal(point);
    const target = snapshot ? totals : streams;
    const days = target.get(stream) ?? new Map<string, number>();
    target.set(stream, days);
    const prior = days.get(date) ?? 0;
    days.set(date, snapshot ? Math.max(prior, point.value) : prior + point.value);
  }
  for (const [stream, days] of totals) {
    const merged = streams.get(stream) ?? new Map<string, number>();
    for (const [date, value] of days) merged.set(date, value);
    streams.set(stream, merged);
  }
  const chosen = new Map<string, { stream: string; value: number }>();
  for (const [stream, days] of streams) {
    for (const [date, deviceTotal] of days) {
      const apple = owner.get(date);
      const value = apple ? series.phone_days?.[stream]?.[date] : deviceTotal;
      if (value === undefined || (apple && value <= apple.value)) continue;
      const prior = chosen.get(date);
      if (!prior || value > prior.value || (value === prior.value && stream > prior.stream)) {
        chosen.set(date, { stream, value });
      }
    }
  }
  for (const [date, { stream, value }] of chosen) {
    owner.set(date, {
      t: new Date(localMidnightMs(date, basis)).toISOString(),
      value, unit: series.metric.canonical_unit, code: null, confidence: null,
      stream_id: stream, source_id: sources.get(stream) ?? stream,
      aggregation_scope: "phone_day_total",
    });
  }
  return [...owner].sort(([a], [b]) => a.localeCompare(b)).map(([, point]) => point);
}

// A glance must never turn disagreement between devices into an average.
// Prefer the canonical daily total or primary stream; otherwise show the
// latest stream. The full source comparison remains available in the detail.
export function todayReadings(series: MetricSeries | null, basis = UTC_TIME_BASIS): Reading[] {
  if (!series) return [];
  if (series.phone_days) return phoneReadings(series, basis);
  const readings = validReadings(series);
  if (hasOwnerDailyTotalSemantics(readings)) {
    return readings.filter(
      (point) => point.aggregation_scope === "owner_all_source_day_total",
    );
  }
  const primary = readings.filter((point) => point.is_primary);
  const candidates = primary.length > 0 ? primary : readings;
  const latest = candidates.at(-1);
  if (!latest) return [];
  return candidates.filter(
    (point) =>
      point.source_id === latest.source_id &&
      point.stream_id === latest.stream_id,
  );
}

export function dailyMedians(
  readings: Reading[],
  basis: AnalyticalTimeBasis,
): { date: string; value: number }[] {
  const days = new Map<string, number[]>();
  for (const point of readings) {
    const date = analyticalDayKey(point.t, basis);
    if (!date) continue;
    const values = days.get(date) ?? [];
    values.push(point.value);
    days.set(date, values);
  }
  return [...days]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([date, values]) => {
      values.sort((a, b) => a - b);
      const middle = Math.floor(values.length / 2);
      return {
        date,
        value:
          values.length % 2
            ? values[middle]
            : (values[middle - 1] + values[middle]) / 2,
      };
    });
}

// Reuse the Sleep page's interval reconciliation when no duration series is
// supplied. Stage counts are never a substitute for actual sleep duration.
export function sleepDurationFromStages(
  series: MetricSeries | null,
  basis: AnalyticalTimeBasis,
): MetricSeries | null {
  if (!series) return null;
  const points = [...groupSleepNights(series.points, basis)].flatMap(
    ([key, stages]) => {
      const night = deriveNight(key, stages);
      return night
        ? [
            {
              t: night.wakeTime,
              value: night.durationMin,
              code: null,
              unit: "min",
              source_id: "reconciled-sleep",
              stream_id: "reconciled-sleep",
              confidence: null,
            },
          ]
        : [];
    },
  );
  return {
    ...series,
    metric: {
      id: "sleep.duration",
      display_name: "Sleep",
      category: "sleep",
      value_type: "quantity",
      canonical_unit: "min",
    },
    points,
  };
}

export function todayFindings(
  findings: Finding[],
  basis: AnalyticalTimeBasis,
  tr: PageText = english,
): FindingGroup[] {
  const latest = new Map<string, FindingGroup>();
  for (const group of findingGroups(findings, basis, tr)) {
    const { finding } = group;
    if (finding.finding_type === "recovery_score") continue;
    const key = `${finding.finding_type}:${finding.metric ?? finding.id}`;
    if (!latest.has(key)) latest.set(key, group);
  }
  const groups = [...latest.values()];
  return groupFindingsForDisplay(groups.map((group) => group.finding))
    .flatMap((section) => section.findings)
    .slice(0, 3)
    .map((finding) => groups.find((group) => group.finding === finding)!);
}
