// Replay on the Timeline page for each person: real loaders and api client
// against a stubbed backend fetch.
import { afterEach, beforeEach, expect, setSystemTime, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";

import type { DailyBucket, MetricDaily } from "../lib/api";
import { inRequest } from "../lib/testRequest";
import { clearSwrCache } from "../lib/ttlCache";
import { ReplaySection } from "./ReplaySection";

const PERSON = "11111111-2222-4333-8444-555555555555";
const DAY_MS = 86_400_000;
const NOON = new Date("2026-12-20T12:00:00Z");
const daysAgo = (days: number) => new Date(NOON.getTime() - days * DAY_MS).toISOString().slice(0, 10);
const realFetch = globalThis.fetch;

type Day = { time_zone: string | null; day_boundary_minutes?: number | null };
// What the backend says for the selected person. Steps always start at midnight.
let own: Day | null;
let steps: boolean;

function daily(id: string, day: Day): MetricDaily {
  const buckets = Array.from({ length: 30 }, (_, i) => ({
    day: daysAgo(i + 1), source_id: "phone", stream_id: "watch", aggregation_scope: "interval_component",
    rollup: "mean", unit: id === "activity.steps" ? "count" : "ms", value: 20 + i,
  })) as DailyBucket[];
  return { metric: { id, display_name: id }, buckets, ...day } as MetricDaily;
}

beforeEach(() => {
  clearSwrCache();
  setSystemTime(NOON);
  steps = true;
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    const url = new URL(String(input));
    const metric = url.pathname.match(/metrics\/([^/]+)\/daily$/)?.[1];
    if (url.pathname.endsWith("/owners")) {
      return Response.json({ count: 1, owners: [{ id: PERSON, label: "Kim", is_default: false, active: true, scopes: [] }] });
    }
    if (url.pathname.endsWith("/settings/analytical-time")) {
      return Response.json({ time_zone: "UTC", day_boundary_minutes: 0 });
    }
    if (metric === "activity.steps" && steps) return Response.json(daily(metric, { ...(own ?? { time_zone: "UTC" }), day_boundary_minutes: 0 }));
    if (metric === "vital.hrv_sdnn" && own) return Response.json(daily(metric, own));
    return Response.json({ detail: "not here" }, { status: 404 });
  }) as typeof fetch;
});

afterEach(() => {
  globalThis.fetch = realFetch;
  setSystemTime();
  clearSwrCache();
});

const page = async (cookie = "") =>
  renderToStaticMarkup(await inRequest(cookie, () => ReplaySection({ moments: Promise.resolve([]) })));
const participant = `participant=${PERSON}`;
const withheld = "Replay needs daily readings and a matching time zone.";

test("a participant's readings keep the participant's own start of day", async () => {
  own = { time_zone: "UTC", day_boundary_minutes: 240 };
  const html = await page(participant);
  expect(html).toMatch(/<li>HRV · SDNN[^<]*Day starts at 04:00/);
  expect(html).toMatch(/<li>activity\.steps[^<]*Day starts at 00:00/);
  clearSwrCache();
  steps = false;
  expect(await page(participant)).toContain("&quot;day_start_minutes&quot;: 240");
});

test("the primary person's page does not change", async () => {
  own = { time_zone: "UTC", day_boundary_minutes: 0 };
  expect(await page()).toMatch(/<li>HRV · SDNN[^<]*Day starts at 00:00/);
  clearSwrCache();
  own = null;
  expect(await page()).toMatch(/<li>activity\.steps[^<]*Day starts at 00:00/);
});

test("without the participant's own start of day there is no comparison", async () => {
  for (const day of [
    { time_zone: "UTC" }, { time_zone: null, day_boundary_minutes: null },
    { time_zone: "Asia/Tokyo", day_boundary_minutes: 240 }, null,
  ]) {
    clearSwrCache();
    own = day;
    const html = await page(participant);
    expect(html).toContain(withheld);
    expect(html).not.toContain("Day starts at");
  }
});

test("two hours after midnight the participant's yesterday is still running", async () => {
  own = { time_zone: "UTC", day_boundary_minutes: 240 };
  setSystemTime(new Date("2026-12-20T02:00:00Z"));
  const html = await page(participant);
  expect(html).toContain('max="2026-12-19"');
  expect(html).toContain('value="2026-12-11"');
});
