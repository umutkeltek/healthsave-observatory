import { calendarDayKey, readingDayKey, type AnalyticalTimeBasis } from "./analyticalTime";
import { bucketBy } from "./analytics";
import type { MetricSeries, SeriesPoint } from "./api";
import { filterWindow, type ChartKind, type ExploreState } from "./explore";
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

export function exploreLinePoints(points: SeriesPoint[], { grain, stat }: ExploreState, basis: AnalyticalTimeBasis) {
  if (grain === "raw") {
    return points.filter((p): p is SeriesPoint & { value: number } => p.value !== null);
  }
  return bucketBy(points, grain, stat, basis);
}
