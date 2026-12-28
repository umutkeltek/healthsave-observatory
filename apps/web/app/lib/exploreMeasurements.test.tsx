import { afterEach, expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";
import { BaselineRibbon } from "../components/BaselineRibbon";
import { ExplorePanelCard } from "../components/ExplorePanelCard";
import { getDictionary } from "./i18n";
import { UTC_TIME_BASIS as basis } from "./analyticalTime";
import { SERIES_ROW_LIMIT } from "./api";
import { parseExploreState } from "./explore";
import { exploreLinePoints, exploreWeekdays } from "./exploreReadings";
import { loadExplore } from "./loadExplore";
import { inRequest } from "./testRequest";
import { clearSwrCache } from "./ttlCache";

const metric = { id: "vital.heart_rate", display_name: "Heart rate" };
const state = parseExploreState({ panels: "line:vital.heart_rate;weekday:vital.heart_rate" });
const mon = "2026-12-14";
const tue = "2026-12-15";
const next = "2026-12-21";
const sample = { t: mon + "T17:00:00Z", value: 72 };
const realFetch = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = realFetch;
  clearSwrCache();
});

function serve(buckets: object[] | null, rows = SERIES_ROW_LIMIT) {
  clearSwrCache();
  const requests: string[] = [];
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    const { pathname } = new URL(String(input));
    if (pathname.endsWith("/analytical-time")) return Response.json(basis);
    requests.push(pathname.split("/").at(-1)!);
    if (pathname.endsWith("/daily")) {
      return buckets ? Response.json({ metric, buckets }) : new Response(null, { status: 404 });
    }
    return Response.json({ metric, points: Array(rows).fill(sample) });
  }) as typeof fetch;
  return requests;
}

const buckets = [
  { day: mon, stream_id: "watch", count: 4, numeric_count: 3, sum: 180, mean: 60, min: 50, max: 70 },
  { day: mon, stream_id: "ring", count: 1, numeric_count: 1, sum: 100, mean: 100, min: 100, max: 100 },
  { day: tue, stream_id: "watch", count: 2, numeric_count: 2, sum: 172, mean: 86, min: 84, max: 88 },
  { day: tue, stream_id: "ring", count: 1, numeric_count: 0, sum: null, mean: null, min: null, max: null },
  { day: next, stream_id: "watch", count: 5000, numeric_count: 5000, sum: 400000, mean: 80, min: 80, max: 80 },
];

test("dense lines and weekdays share one daily read and weight each sample across devices", async () => {
  const requests = serve(buckets);
  const reads = await inRequest("", () => loadExplore(state, basis));
  expect(requests).toEqual(["daily"]);
  const line = reads.get(metric.id, "line");
  expect(exploreLinePoints(line, state, basis)).toEqual([
    { t: mon, value: 70, n: 4 }, { t: tue, value: 86, n: 2 }, { t: next, value: 80, n: 5000 },
  ]);
  for (const stat of ["mean", "min", "max", "sum"] as const) {
    const weekly = exploreLinePoints(line, { ...state, grain: "week", stat }, basis);
    expect(weekly[0]).toEqual({ t: mon, value: { mean: 75.333, min: 50, max: 100, sum: 452 }[stat], n: 6 });
  }
  const days = exploreWeekdays(reads.get(metric.id, "weekday"), "mean", basis);
  expect(days[0]).toEqual({ dow: 0, label: "Mon", value: 79.992, n: 5004 });
});

test("a saved weekly heart rate chart draws the weighted weekly means with their dates", async () => {
  serve(buckets);
  const card = await inRequest("", () => ExplorePanelCard({
    id: "heart", label: "Pulse", dict: getDictionary("en"),
    encodedState: "range=30d&grain=week&stat=mean&panels=line:vital.heart_rate",
  }));
  const expected = renderToStaticMarkup(
    <BaselineRibbon values={[75.333, 80]} height={64} hoverLabels={["Dec 14", "Dec 21"]}
      ariaLabel="vital.heart_rate — Pulse" />,
  );
  expect(renderToStaticMarkup(card)).toContain(expected);
});

test("custom dates select the home day even when the full history exceeds the limit", async () => {
  serve(buckets);
  const reads = await inRequest("", () => loadExplore({ ...state, from: tue, to: tue }, basis));
  expect(exploreLinePoints(reads.get(metric.id, "line"), state, basis)).toEqual([{ t: tue, value: 86, n: 2 }]);
});

test("a rolling range that fits keeps its original first hour", async () => {
  serve(buckets.slice(0, 2), 1);
  const reads = await inRequest("", () => loadExplore(state, basis));
  expect(exploreLinePoints(reads.get(metric.id, "line"), state, basis)).toEqual([{ t: mon, value: 72, n: 1 }]);
});

test("a full raw response uses the daily answer even if the first date alone fills the limit", async () => {
  serve(buckets.slice(-1));
  const reads = await inRequest("", () => loadExplore(state, basis));
  expect(exploreLinePoints(reads.get(metric.id, "line"), state, basis)).toEqual([{ t: next, value: 80, n: 5000 }]);
});

test("capped raw charts and missing daily data never show a partial line", async () => {
  serve(null);
  const panels = "line:vital.heart_rate;zones:vital.heart_rate;heatmap:vital.heart_rate";
  for (const grain of ["day", "hour", "raw"]) {
    const reads = await inRequest("", () => loadExplore(parseExploreState({ grain, panels }), basis));
    expect(reads.get(metric.id, "line").error).toContain(grain === "day" ? "full range" : "shorter range");
    expect(reads.get(metric.id, "zones").error).toContain("shorter range");
    expect(reads.get(metric.id, "heatmap").error).toContain("shorter range");
    expect(reads.all.every((read) => !read.points.length)).toBe(true);
  }
});
