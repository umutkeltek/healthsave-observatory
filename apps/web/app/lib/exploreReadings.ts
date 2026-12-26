import { readingDayKey, type AnalyticalTimeBasis } from "./analyticalTime";
import type { MetricSeries, SeriesPoint } from "./api";
import { filterWindow, type ExploreState } from "./explore";
import { todayReadings } from "./todayPresentation";

export function exploreLineReadings(
  series: MetricSeries | null | undefined,
  state: ExploreState,
  basis: AnalyticalTimeBasis,
): SeriesPoint[] {
  const { grain, stat, from, to } = state;
  if (!series?.phone_days || stat !== "sum" || (grain !== "day" && grain !== "week")) {
    return filterWindow(series?.points ?? [], from, to);
  }
  return todayReadings(series, basis).filter((point) => {
    const day = readingDayKey(point, basis);
    return day && (!from || day >= from) && (!to || day <= to);
  });
}
