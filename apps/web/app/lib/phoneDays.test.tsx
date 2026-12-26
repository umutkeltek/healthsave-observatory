import homes from "../../../../tests/fixtures/phone_days.json";
import { bucketBy } from "./analytics";
import { afterEach, beforeEach, expect, test } from "bun:test";
import { AppRouterContext, type AppRouterInstance } from "next/dist/shared/lib/app-router-context.shared-runtime";
import { renderToReadableStream, renderToStaticMarkup } from "react-dom/server";
import ActivityPage from "../activity/page";
import { I18nProvider } from "../components/I18nProvider";
import { MultiSeriesChart } from "../components/MultiSeriesChart";
import { TodayMetricCard } from "../components/TodayMetricCard";
import { ExploreSections } from "../components/sections/ExploreSections";
import { UTC_TIME_BASIS } from "./analyticalTime";
import { exploreLineReadings } from "./exploreReadings";
import { inRequest } from "./testRequest";
import { clearSwrCache } from "./ttlCache";
import type { MetricSeries, SeriesPoint } from "./api";
import { dailyReadings, todayReadings, weekSummary } from "./todayPresentation";

const basis = { time_zone: "Europe/Istanbul", day_boundary_minutes: 240 };
const now = Date.now();
const ago = (n: number) => new Date(now - n * 86_400_000).toISOString().slice(0, 10);
const day = ago(2);
const before = ago(3);

function point(t: string, value: number, stream_id = "phone"): SeriesPoint {
  return {
    t, value, stream_id, source_id: "health", aggregation_scope: "interval_component",
    code: null, unit: "count", confidence: null, phone_day: day,
  };
}

const walks: MetricSeries = {
  metric: { id: "activity.steps", display_name: "Steps", category: "activity", value_type: "quantity", canonical_unit: "count" },
  range: "30d", start: ago(30), end: ago(0),
  points: [
    point(`${before}T22:00:00Z`, 3000),
    point(`${day}T10:00:00Z`, 7600),
    point(`${day}T11:00:00Z`, 5000),
  ],
  phone_days: { phone: { [day]: 8000 } },
};

const series = {
  ...walks,
  points: [{ ...point(`${before}T10:00:00Z`, 7200), phone_day: before }, ...walks.points],
  phone_days: { phone: { [before]: 7200, [day]: 8000 } },
};

const realFetch = globalThis.fetch;
beforeEach(() => {
  clearSwrCache();
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    const path = new URL(String(input)).pathname;
    if (path.endsWith("/analytical-time")) return Response.json(basis);
    if (path.endsWith("/metrics")) return Response.json([series.metric]);
    if (path.endsWith("/v2/series")) return Response.json({ ...series, series: [series] });
    if (path.endsWith("/activity.steps/series")) return Response.json(series);
    return Response.json({ ...series, points: [], phone_days: undefined });
  }) as typeof fetch;
});

afterEach(() => {
  globalThis.fetch = realFetch;
  clearSwrCache();
});

test("Today shows the total for the phone, even for walks before 4 am", () => {
  const html = renderToStaticMarkup(<TodayMetricCard series={series} basis={basis} id="activity.steps" title="Steps" />);
  expect(html).toContain("8,000");
  expect(dailyReadings(todayReadings(walks, basis), basis)).toEqual([{ date: day, value: 8000 }]);
});

test("Activity reads the same totals in the week card and the 30-day chart", async () => {
  const html = await inRequest("", async () => {
    const stream = await renderToReadableStream(await ActivityPage());
    await stream.allReady;
    return new Response(stream).text();
  });
  expect(html).toContain("7,600");
  expect(html).toContain("30-day steps");
  expect(html).toContain("Daily totals. Days start at midnight in Europe/Istanbul.");
  expect(weekSummary(series, basis, new Date().toISOString()).average).toBe(7600);
});

test("Explore daily sums draw the same two local dates as the export", async () => {
  const view = await inRequest("", () => ExploreSections({ state: {
    range: "30d", grain: "day", stat: "sum", from: before, to: day,
    panels: [{ chart: "line", metrics: ["activity.steps"] }],
  } }));
  const html = renderToStaticMarkup(
    <AppRouterContext.Provider value={{} as AppRouterInstance}>
      <I18nProvider locale="en" availableLocales={["en"]}>{view}</I18nProvider>
    </AppRouterContext.Provider>,
  );
  const expected = renderToStaticMarkup(<MultiSeriesChart basis={UTC_TIME_BASIS} unit="count"
    series={[{ label: "Steps", points: [{ t: before, value: 7200 }, { t: day, value: 8000 }] }]} />);
  expect(html).toContain(expected);
  expect(walks.points.map(p => p.value)).toEqual([3000, 7600, 5000]);
});

test("a second phone stays separate and older days of the same ring stay visible", () => {
  const old = { ...point(`${ago(14)}T12:00:00Z`, 4100), phone_day: undefined };
  const series = {
    ...walks,
    points: [old, ...walks.points, point(`${day}T15:00:00Z`, 5000, "second")],
    phone_days: { ...walks.phone_days, second: { [day]: 5000 } },
  };
  expect(dailyReadings(todayReadings(series, basis), basis)).toEqual([
    { date: ago(14), value: 4100 }, { date: day, value: 8000 },
  ]);
});

test("a phone's all-source total still comes first", () => {
  const total = { ...point(`${before}T21:00:00Z`, 8500), aggregation_scope: "owner_all_source_day_total" };
  const series = { ...walks, points: [total, ...walks.points] };
  expect(todayReadings(series, basis)).toEqual([total]);
});

test("raw, hourly and average views keep the samples from both apps", () => {
  const state = { range: "30d", stat: "sum", grain: "day" } as const;
  for (const grain of ["raw", "hour"] as const) {
    expect(exploreLineReadings(series, { ...state, grain, panels: [] }, basis)).toEqual(series.points);
  }
  expect(exploreLineReadings(series, { ...state, stat: "mean", panels: [] }, basis)).toEqual(series.points);
  expect(exploreLineReadings(series, { ...state, from: day, panels: [] }, basis).map(p => p.value)).toEqual([8000]);
});

test("a device's earlier daily snapshots replace their components", () => {
  const earlier = { ...point(`${before}T10:00:00Z`, 3000), phone_day: undefined };
  const snapshot = { ...earlier, t: `${ago(4)}T21:00:00Z`, aggregation_scope: "device_day_total", value: 4200 };
  const days = todayReadings({ ...walks, points: [earlier, snapshot, ...walks.points] }, basis);
  expect(days.map(p => p.value)).toEqual([4200, 8000]);
});

const morning = "2026-12-26T08:00:00Z";
function dates(firstAgo: number, lastAgo: number) {
  return Array.from({ length: firstAgo - lastAgo + 1 }, (_, i) =>
    new Date(Date.parse(morning) - (firstAgo - i) * 86_400_000).toISOString().slice(0, 10));
}

for (const { home, devices, expected } of homes) {
  const points: SeriesPoint[] = [];
  const phones: Record<string, Record<string, number>> = {};
  for (const [stream, first, last, value] of devices as [string, number, number, number][]) {
    for (const date of dates(first, last)) {
      const all = stream === "all";
      const phone = !all && stream !== "raw";
      if (phone) (phones[stream] ??= {})[date] = value;
      points.push({
        ...point(`${date}T${all ? "00" : "10"}:00:00+03:00`, value, stream),
        phone_day: phone ? date : undefined,
        aggregation_scope: all ? "owner_all_source_day_total" : "interval_component",
      });
    }
  }
  const input = { ...walks, points, phone_days: Object.keys(phones).length ? phones : undefined };
  const days = expected.flatMap(([first, last, value]) =>
    dates(first, last).map(date => ({ date, value })));

  test(`Today and Activity keep each day — ${home}`, () => {
    const readings = todayReadings(input, basis);
    expect(dailyReadings(readings, basis)).toEqual(days);
    const week = weekSummary(input, basis, morning);
    expect(week.latest?.value).toBe(days.at(-1)!.value);
    const finished = days.filter(d => dates(7, 1).includes(d.date));
    expect(week.average).toBeCloseTo(finished.reduce((sum, d) => sum + d.value, 0) / 7);
    if (!input.phone_days) expect(readings).toEqual(points);
  });

  test(`Explore sums keep each day and week — ${home}`, () => {
    for (const grain of ["day", "week"] as const) {
      const selected = exploreLineReadings(input, { range: "30d", panels: [], grain, stat: "sum" }, basis);
      const buckets = bucketBy(selected, grain, "sum", basis);
      if (grain === "day") {
        expect(buckets.map(({ t, value }) => ({ date: t, value }))).toEqual(days);
      } else {
        expect(buckets.at(-1)?.value).toBe(days.filter(d => d.date >= "2026-12-21")
          .reduce((sum, d) => sum + d.value, 0));
      }
    }
  });
}
