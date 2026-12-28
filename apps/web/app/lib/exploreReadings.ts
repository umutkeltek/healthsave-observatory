import { analyticalDayOfWeek, analyticalWeekKey, calendarDayKey, readingDayKey, type AnalyticalTimeBasis } from "./analyticalTime";
import { bucketBy, dayOfWeekPivot, DOW_LABELS, type Bucket, type Stat } from "./analytics";
import type { DailyBucket, MetricSeries, SeriesPoint } from "./api";
import { filterWindow, type ChartKind, type ExploreState } from "./explore";
import type { Message } from "./pageText";
import { phoneReadings } from "./todayPresentation";

const counted = new Set([
  "activity.steps", "activity.active_energy", "activity.basal_energy",
  "activity.exercise_minutes", "activity.flights_climbed", "activity.stand_minutes",
  "activity.move_minutes", "activity.push_count", "activity.swimming_stroke_count", "activity.nike_fuel",
]);

export function usesActivityDays(id: string, chart: ChartKind, { grain, stat }: ExploreState): boolean {
  return (counted.has(id) || id.startsWith("activity.distance_"))
    && (stat === "sum" || stat === "mean")
    && (chart === "weekday" || (chart === "line" && (grain === "day" || grain === "week")));
}

export function exploreLineReadings(
  series: MetricSeries | null | undefined,
  state: ExploreState,
  basis: AnalyticalTimeBasis,
  chart: ChartKind = "line",
): SeriesPoint[] {
  const { stat, from, to } = state;
  if (!series?.day_totals || !usesActivityDays(series.metric.id, chart, state)) {
    return filterWindow(series?.points ?? [], from, to);
  }
  const today = series.phone_today ?? calendarDayKey(series.end, basis);
  return phoneReadings(series, basis).filter((point) => {
    const day = readingDayKey(point, basis);
    return day && (!from || day >= from) && (!to || day <= to)
      && (stat !== "mean" || (today && day < today));
  });
}

export type ExploreRead = {
  name?: string;
  points: SeriesPoint[];
  buckets?: DailyBucket[];
  error?: Message;
};

function combine(buckets: DailyBucket[], stat: Stat, key: (day: string) => string): Bucket[] {
  const groups = new Map<string, Bucket>();
  for (const b of buckets) {
    const value = stat === "mean" ? b.sum ?? (b.mean === null ? null : b.mean * b.numeric_count) : b[stat];
    if (!b.numeric_count || value === null || !Number.isFinite(value)) continue;
    const t = key(b.day);
    const group = groups.get(t);
    if (!group) {
      groups.set(t, { t, value, n: b.numeric_count });
    } else {
      group.n += b.numeric_count;
      if (stat === "min") group.value = Math.min(group.value, value);
      else if (stat === "max") group.value = Math.max(group.value, value);
      else group.value += value;
    }
  }
  return [...groups.values()].map(({ t, value, n }) => ({
    t, n, value: Number((stat === "mean" ? value / n : value).toFixed(3)),
  })).sort((a, b) => a.t.localeCompare(b.t));
}

export function exploreWeekdays({ points, buckets }: ExploreRead, stat: Stat, basis: AnalyticalTimeBasis) {
  if (!buckets) return dayOfWeekPivot(points, stat, basis);
  const cells = combine(buckets, stat, (day) => DOW_LABELS[analyticalDayOfWeek(day)]);
  return DOW_LABELS.map((label, dow) => {
    const cell = cells.find((c) => c.t === label);
    return { dow, label, value: cell?.value ?? 0, n: cell?.n ?? 0 };
  });
}

export function exploreLinePoints({ points, buckets }: ExploreRead, { grain, stat }: ExploreState, basis: AnalyticalTimeBasis) {
  if (buckets) return combine(buckets, stat, grain === "week" ? analyticalWeekKey : (day) => day);
  if (grain === "raw") {
    return points.filter((p): p is SeriesPoint & { value: number } => p.value !== null);
  }
  return bucketBy(points, grain, stat, basis);
}
