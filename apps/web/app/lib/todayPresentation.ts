import { english, type PageText } from "./pageText";
import type { AnalyticalTimeBasis } from "./analyticalTime";
import type { Finding, MetricSeries, SeriesPoint } from "./api";
import { findingGroups, type FindingGroup } from "./findingGroups";
import { groupFindingsForDisplay } from "./findingPresentation";
import { hasOwnerDailyTotalSemantics } from "./series";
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
  latestAt: string | null;
};

// Keep the last canonical snapshot of each day, never sum or average snapshots.
export function dailyReadings(
  readings: Reading[],
): { date: string; value: number }[] {
  if (!hasOwnerDailyTotalSemantics(readings)) return dailyMedians(readings);
  const days = new Map<string, { date: string; value: number }>();
  for (const point of [...readings].sort(
    (a, b) => Date.parse(a.t) - Date.parse(b.t),
  )) {
    const date = new Date(point.t).toISOString().slice(0, 10);
    days.set(date, { date, value: point.value });
  }
  return [...days.values()];
}

// Windows end today, not at the last observation: stale data stays visibly stale.
export function trendWindow(
  days: TodayTrendOption["days"],
  count: number,
  now: string,
) {
  const end = Date.parse(`${now.slice(0, 10)}T00:00:00Z`);
  const start = end - (count - 1) * 86_400_000;
  return days.filter(
    ({ date }) => Date.parse(date) >= start && Date.parse(date) <= end,
  );
}

export function readingDate(iso: string, tr = english): string {
  return new Date(iso).toLocaleDateString(tr.locale, {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
}

export function findingEvidenceHref(id: number): string {
  return `/findings?finding=${id}#selected-finding`;
}

// A glance must never turn disagreement between devices into an average.
// Prefer the canonical daily total or primary stream; otherwise show the
// latest stream. The full source comparison remains available in the detail.
export function todayReadings(series: MetricSeries | null): Reading[] {
  if (!series) return [];
  const readings = series.points
    .filter(
      (point): point is Reading =>
        point.value !== null &&
        Number.isFinite(point.value) &&
        Number.isFinite(Date.parse(point.t)),
    )
    .sort((a, b) => Date.parse(a.t) - Date.parse(b.t));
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
): { date: string; value: number }[] {
  const days = new Map<string, number[]>();
  for (const point of readings) {
    const date = new Date(point.t).toISOString().slice(0, 10);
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
): MetricSeries | null {
  if (!series) return null;
  const points = [...groupSleepNights(series.points)].flatMap(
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
