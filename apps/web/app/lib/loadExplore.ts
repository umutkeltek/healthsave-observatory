import type { AnalyticalTimeBasis } from "./analyticalTime";
import type { SeriesPoint } from "./api";
import { isCutAtRowLimit } from "./dailyView";
import { fetchRange, filterWindow, type ChartKind, type ExploreState } from "./explore";
import { exploreLineReadings, usesActivityDays } from "./exploreReadings";
import { safeDaily, safeSeries } from "./load";
import type { Message } from "./pageText";

type Read = { name?: string; points: SeriesPoint[]; error?: Message };

export async function loadExplore(state: ExploreState, basis: AnalyticalTimeBasis) {
  const range = fetchRange(state);
  const reads = new Map<string, Promise<Read>>();
  const key = (id: string, chart: ChartKind) => usesActivityDays(id, chart, state) ? `days:${id}` : id;

  async function load(id: string, chart: ChartKind): Promise<Read> {
    if (usesActivityDays(id, chart, state)) {
      const daily = await safeDaily(id, range, true);
      if (!daily?.day_totals || !daily.phone_today) {
        return { points: [], error: "Daily totals could not load. Try again or choose a shorter range." };
      }
      return {
        name: daily.metric.display_name,
        points: exploreLineReadings({ ...daily, points: [] }, state, basis, chart),
      };
    }
    const series = await safeSeries(id, range);
    const name = series?.metric.display_name;
    if (isCutAtRowLimit(series)) {
      return { name, points: [], error: "This range may include more than 5,000 readings. Choose a shorter range." };
    }
    return { name, points: filterWindow(series?.points ?? [], state.from, state.to) };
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
