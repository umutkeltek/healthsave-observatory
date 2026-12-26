import homes from "../../../../tests/fixtures/phone_days.json";
import { bucketBy } from "./analytics";
import { afterEach, beforeEach, expect, test } from "bun:test";
import { AppRouterContext, type AppRouterInstance } from "next/dist/shared/lib/app-router-context.shared-runtime";
import { renderToReadableStream, renderToStaticMarkup } from "react-dom/server";
import ActivityPage from "../activity/page";
import { I18nProvider } from "../components/I18nProvider";
import { MultiSeriesChart } from "../components/MultiSeriesChart";
import { TodayMetricCard } from "../components/TodayMetricCard";
import { GoalRibbon } from "../components/GoalRibbon";
import { MetricCard } from "../components/MetricCard";
import { BaselineRibbon } from "../components/BaselineRibbon";
import { ExplorePanelCard } from "../components/ExplorePanelCard";
import { getDictionary } from "./i18n";
import { loadReadinessSparklines } from "./load";
import { loadExplore } from "./loadExplore";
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
    code: null, unit: "count", confidence: null,
  };
}

function total(value: number, stream_id = "phone") {
  return {
    value, stream_id, source_id: "health",
    aggregation_scope: stream_id === "all" ? "owner_all_source_day_total" : "device_day_total",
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
  day_totals: { [day]: total(8000) },
};

const series = {
  ...walks,
  points: [point(`${before}T10:00:00Z`, 7200), ...walks.points],
  day_totals: { [before]: total(7200), [day]: total(8000) },
};

const realFetch = globalThis.fetch;
beforeEach(() => {
  clearSwrCache();
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    const path = new URL(String(input)).pathname;
    if (path.endsWith("/analytical-time")) return Response.json(basis);
    if (path.endsWith("/metrics")) return Response.json([series.metric]);
    if (path.endsWith("/v2/series")) return Response.json({ ...series, series: [series] });
    if (path.endsWith("/activity.steps/daily") && new URL(String(input)).searchParams.get("activity_totals") === "true") {
      return Response.json({ metric: series.metric, day_totals: series.day_totals, phone_today: ago(0) });
    }
    if (path.endsWith("/activity.steps/series")) return Response.json(series);
    return Response.json({ ...series, points: [], day_totals: undefined });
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

test("a busy watch cannot hide older iPhone totals beyond the 5,000 samples", () => {
  const capped = {
    ...walks,
    points: Array.from({ length: 5000 }, () => point(`${day}T10:00:00Z`, 15, "watch")),
    day_totals: { [day]: total(6100, "all"), [ago(29)]: total(6100, "all") },
  };
  expect(dailyReadings(todayReadings(capped, basis), basis)).toEqual([
    { date: ago(29), value: 6100 }, { date: day, value: 6100 },
  ]);
});

test("raw and hourly views keep samples while averages count each finished day once", () => {
  const state = { range: "30d", stat: "sum", grain: "day" } as const;
  for (const grain of ["raw", "hour"] as const) {
    expect(exploreLineReadings(series, { ...state, grain, panels: [] }, basis)).toEqual(series.points);
  }
  expect(exploreLineReadings(series, { ...state, stat: "mean", panels: [] }, basis).map(p => p.value)).toEqual([7200, 8000]);
  expect(exploreLineReadings(series, { ...state, from: day, panels: [] }, basis).map(p => p.value)).toEqual([8000]);
});

const morning = "2026-12-26T08:00:00Z";
function dates(firstAgo: number, lastAgo: number) {
  return Array.from({ length: firstAgo - lastAgo + 1 }, (_, i) =>
    new Date(Date.parse(morning) - (firstAgo - i) * 86_400_000).toISOString().slice(0, 10));
}

for (const { home, devices, expected } of homes) {
  const points: SeriesPoint[] = [];
  const hasPhone = devices.some(([stream]) => stream !== "all" && stream !== "raw");
  for (const [stream, first, last, value] of devices as [string, number, number, number][]) {
    for (const date of dates(first, last)) {
      const all = stream === "all";
      points.push({
        ...point(`${date}T${all ? "00" : "10"}:00:00+03:00`, value, stream),
        aggregation_scope: all ? "owner_all_source_day_total" : "interval_component",
      });
    }
  }
  const days = expected.flatMap(([first, last, value]) =>
    dates(first, last).map(date => ({ date, value })));
  const day_totals = hasPhone ? Object.fromEntries(days.map(({ date, value }) =>
    [date, total(value, points.find(p => p.t.startsWith(date) && p.value === value)?.stream_id ?? "phone")]
  )) : undefined;
  const input = { ...walks, points, day_totals, phone_today: hasPhone ? morning.slice(0, 10) : undefined };

  if (hasPhone) {
    test(`5,000 recent samples leave the whole month intact — ${home}`, () => {
      const capped = {
        ...input,
        points: Array.from({ length: 5000 }, (_, i) =>
          point(new Date(Date.parse(morning) - (5000 - i) * 216_000).toISOString(), 15, "watch")),
      };
      expect(dailyReadings(todayReadings(capped, basis), basis)).toEqual(days);
      const selected = exploreLineReadings(capped, {
        range: "30d", panels: [], grain: "day", stat: "sum",
      }, basis);
      expect(bucketBy(selected, "day", "sum", basis).map(({ t, value }) => ({ date: t, value }))).toEqual(days);
    });
  }

  test(`Today and Activity keep each day — ${home}`, () => {
    const readings = todayReadings(input, basis);
    expect(dailyReadings(readings, basis)).toEqual(days);
    const week = weekSummary(input, basis, morning);
    expect(week.latest?.value).toBe(days.at(-1)!.value);
    const finished = days.filter(d => dates(7, 1).includes(d.date));
    expect(week.average).toBeCloseTo(finished.reduce((sum, d) => sum + d.value, 0) / 7);
    if (!hasPhone) expect(readings).toEqual(points);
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

test("Today names the selected step source even when one device wins every day", () => {
  const card = (input: MetricSeries) => renderToStaticMarkup(
    <TodayMetricCard series={input} basis={basis} id="activity.steps" title="Steps"
      sourceLabels={{ phone: "Pixel", all: "HealthKit Statistics" }} />,
  );
  expect(card(series)).toContain("Daily total · Pixel");
  const apple = { ...series, day_totals: { [day]: total(6010, "all") } };
  expect(card(apple)).toContain("Daily total · Apple Health");
  expect(card(apple)).not.toContain("Pixel");
  expect(card({ ...series, day_totals: undefined })).not.toContain("Daily total ·");
});

test("weekly activity averages count zero days, skip gaps and leave out today in the home zone", () => {
  const state = { range: "7d", grain: "week", stat: "mean", panels: [] } as const;
  for (const id of ["activity.steps", "activity.active_energy", "activity.basal_energy",
    "activity.distance_walking_running", "activity.distance_cycling", "activity.flights_climbed", "activity.exercise_minutes"]) {
    const data = {
      ...series, metric: { ...series.metric, id }, phone_today: "2026-12-26", end: "2026-12-25T22:00:00Z",
      day_totals: {
        "2026-12-20": total(6300), "2026-12-21": total(6010, "all"), "2026-12-24": total(0),
        "2026-12-25": total(8000), "2026-12-26": total(1200),
      },
    };
    const points = exploreLineReadings(data, { ...state, panels: [] }, basis);
    expect(bucketBy(points, "week", "mean", basis)).toEqual([
      { t: "2026-12-14", value: 6300, n: 1 }, { t: "2026-12-21", value: 4670, n: 3 },
    ]);
    const summed = exploreLineReadings(data, { ...state, panels: [], stat: "sum", from: "2026-12-25" }, basis);
    expect(bucketBy(summed, "week", "sum", basis)[0].value).toBe(9200);
  }
  const heart = { ...series, metric: { ...series.metric, id: "vital.heart_rate" } };
  expect(exploreLineReadings(heart, { ...state, panels: [] }, basis)).toEqual(heart.points);
});

test("a saved weekly line draws the same averages as Explore, without a partial week of just today", async () => {
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    if (String(input).includes("/analytical-time")) return Response.json(basis);
    return Response.json({
      metric: series.metric, phone_today: "2026-12-28",
      day_totals: {
        "2026-12-20": total(6300), "2026-12-21": total(6000, "all"),
        "2026-12-25": total(8000), "2026-12-28": total(1200),
      },
    });
  }) as typeof fetch;
  const card = await inRequest("", () => ExplorePanelCard({
    id: "walk", label: "Steps", dict: getDictionary("en"),
    encodedState: "range=30d&grain=week&stat=mean&panels=line:activity.steps",
  }));
  const expected = renderToStaticMarkup(
    <BaselineRibbon values={[6300, 7000]} height={64} hoverLabels={["Dec 14", "Dec 21"]}
      ariaLabel="activity.steps — Steps" />,
  );
  expect(renderToStaticMarkup(card)).toContain(expected);
});

test("missing daily answers and capped raw views never show partial numbers", async () => {
  globalThis.fetch = (async () => Response.json({
    metric: series.metric, points: Array(5000).fill(series.points[0]),
  })) as typeof fetch;
  const state = {
    range: "1y", grain: "day" as const, stat: "sum" as const,
    panels: [
      { chart: "line" as const, metrics: ["activity.steps"] },
      { chart: "heatmap" as const, metrics: ["activity.steps"] },
    ],
  };
  const reads = await inRequest("", () => loadExplore(state, basis));
  expect(reads.get("activity.steps", "line").error).toContain("Daily totals");
  expect(reads.get("activity.steps", "heatmap").error).toContain("5,000");
  expect(reads.all.every((read) => !read.points.length)).toBe(true);
});

test("every small card draws a day's total, never one of its walks", async () => {
  const home: MetricSeries = {
    ...walks,
    points: [before, day].flatMap((date) => ["10", "14"].map((hour) => point(`${date}T${hour}:00:00Z`, 3001))),
    day_totals: { [before]: total(4000), [day]: total(6002) },
  };
  const card = renderToStaticMarkup(<MetricCard series={home} fallbackTitle="Steps" />);
  expect(card).toContain("5,001");
  expect(card).toContain("Higher by 1,001");
  expect(card).not.toContain("3,001");
  const ribbon = (input: MetricSeries) => renderToStaticMarkup(<GoalRibbon seriesById={new Map([["activity.steps", input]])}
    goal={{ title: "Move", direction: "increase", metricIds: ["activity.steps"] }} />);
  const days = { ...home, day_totals: undefined, points: [point(`${before}T00:00:00Z`, 4000), point(`${day}T00:00:00Z`, 6002)] };
  expect(ribbon(home)).toBe(ribbon(days));
  expect(ribbon(home)).toContain("<path");
  globalThis.fetch = (async () => Response.json({ ...home, series: [home] })) as unknown as typeof fetch;
  const readiness = { metrics: [{ metric_id: "activity.steps", observation_count: 4 }] };
  expect(await inRequest("", () => loadReadinessSparklines(readiness as never))).toEqual({ "activity.steps": [4000, 6002] });
});

test("a small card leaves out the walks that an iPhone's day total already holds", () => {
  const iphone = (value: number, date: string) => ({ ...point(`${date}T00:00:00Z`, value, "all"), aggregation_scope: "owner_all_source_day_total" });
  const totals = [iphone(4000, before), iphone(6002, day)];
  const walked = [before, day].flatMap((date) => ["10", "14"].map((hour) => point(`${date}T${hour}:00:00Z`, 2701)));
  const draw = (points: SeriesPoint[]) => renderToStaticMarkup(
    <MetricCard series={{ ...walks, day_totals: undefined, points }} fallbackTitle="Steps" />);
  const mixed = [...totals, ...walked].sort((a, b) => a.t.localeCompare(b.t));
  expect(draw(mixed)).toBe(draw(totals));
  expect(draw(mixed)).toContain("Higher by 1,001");
});
