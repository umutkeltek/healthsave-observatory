import type { AnalyticalTimeBasis } from "./analyticalTime";
import { SERIES_ROW_LIMIT, type MetricDaily } from "./api";
import { isCutAtRowLimit } from "./dailyView";
import { fetchRange, filterWindow, type ChartKind, type ExploreState } from "./explore";
import { exploreLineReadings, usesActivityDays, type ExploreRead } from "./exploreReadings";
import { safeDaily, safeSeries } from "./load";

function readKind(id: string, chart: ChartKind, state: ExploreState) {
  if (usesActivityDays(id, chart, state)) return "activity";
  if (chart === "weekday" || (chart === "line" && (state.grain === "day" || state.grain === "week"))) {
    return "measured";
  }
  return "raw";
}

// The daily request can include an earlier part of the first day than the
// rolling series. Skip the series only when the remaining days fill it.
function fillsSeries(daily: MetricDaily): boolean {
  const first = daily.buckets[0]?.day;
  return daily.buckets.reduce((n, b) => b.day === first ? n : n + b.count, 0) >= SERIES_ROW_LIMIT;
}

export async function loadExplore(state: ExploreState, basis: AnalyticalTimeBasis) {
  const range = fetchRange(state);
  const reads = new Map<string, Promise<ExploreRead>>();
  const key = (id: string, chart: ChartKind) => `${readKind(id, chart, state)}:${id}`;

  async function load(id: string, chart: ChartKind): Promise<ExploreRead> {
    const kind = readKind(id, chart, state);
    if (kind === "activity") {
      const daily = await safeDaily(id, range, true);
      if (!daily?.day_totals || !daily.phone_today) {
        return { points: [], error: "Daily totals could not load. Try again or choose a shorter range." };
      }
      return {
        name: daily.metric.display_name,
        points: exploreLineReadings({ ...daily, points: [] }, state, basis, chart),
      };
    }
    const daily = kind === "measured" ? await safeDaily(id, range) : null;
    const series = daily?.buckets && fillsSeries(daily) ? null : await safeSeries(id, range);
    const name = series?.metric.display_name ?? daily?.metric.display_name;
    if (series && !isCutAtRowLimit(series)) {
      return { name, points: filterWindow(series.points, state.from, state.to) };
    }
    if (daily?.buckets) {
      const buckets = daily.buckets.filter(({ day, numeric_count }) =>
        numeric_count > 0 && (!state.from || day >= state.from) && (!state.to || day <= state.to));
      return { name, points: [], buckets };
    }
    if (kind === "measured") return { name, points: [], error: "Could not load the full range. Try again." };
    if (series) return { name, points: [], error: "This range may include more than 5,000 readings. Choose a shorter range." };
    return { name, points: [] };
  }

  for (const { metrics, chart } of state.panels) {
    for (const id of metrics) {
      const k = key(id, chart);
      if (!reads.has(k)) reads.set(k, load(id, chart));
    }
  }
  const results = new Map(await Promise.all([...reads].map(async ([k, read]) => [k, await read] as const)));
  return {
    get: (id: string, chart: ChartKind) => results.get(key(id, chart))!,
    all: [...results.values()],
  };
}
