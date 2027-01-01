import { expect, test } from "bun:test";
import { UTC_TIME_BASIS } from "./analyticalTime";
import { replayTracks, stageTracks } from "./replaySources";
import type { DailyBucket, MetricDaily, SeriesPoint } from "./api";
import { compareWeek, replayDates, replayFile, replayAnchors, largestGap, preferredTracks } from "./replay";

const dates = replayDates("2026-11-01");
const metric = { id: "vital.resting_heart_rate", display_name: "Resting Heart Rate" };
const basis = { time_zone: "America/New_York", day_boundary_minutes: 240 };
function reading(day: string, value: number | null, changes: Partial<DailyBucket> = {}) {
  return { day, source_id: "private-source", stream_id: "private-stream", aggregation_scope: "interval_component",
    rollup: "latest", unit: "bpm", value, ...changes } as DailyBucket;
}
function daily(buckets: DailyBucket[], id = metric.id) {
  return { metric: { ...metric, id }, buckets, time_zone: basis.time_zone } as MetricDaily;
}

test("dates span DST, the anchor is excluded, a zero counts and gaps stay gaps", () => {
  expect([dates[0], dates[7], dates[14]]).toEqual(["2026-10-25", "2026-11-01", "2026-11-08"]);
  const week = compareWeek([0, 2, null, 4, 1, 4, 9, 900, 2, 3, 4, null, null, 1, null]);
  expect(week.before).toEqual({ days: 6, median: 3 });
  expect(week.after).toEqual({ days: 4, median: 2.5 });
  expect(week.change).toBe(-0.5);
});

test("a sparse week has no comparison, even with a reading on the event day", () => {
  const week = compareWeek([3, 3, 3, 3, 3, 3, 3, 42, 7, 7, 7, null, null, null, null]);
  expect(week.after).toEqual({ days: 3, median: null });
  expect(week.change).toBeNull();
});

test("same-day duplicate is ambiguous, and different sources, streams, units, rollups and scopes never blend", () => {
  const tracks = replayTracks([daily([
    reading(dates[0], 0), reading(dates[1], 12), reading(dates[1], 15), reading(dates[1], 15),
    reading(dates[2], NaN), reading(dates[3], null), reading(dates[4], 59),
    reading(dates[0], 40, { source_id: "second" }), reading(dates[0], 41, { stream_id: "second" }),
    reading(dates[0], 42, { unit: "count/min" }), reading(dates[0], 43, { rollup: "mean" }),
    reading(dates[0], 44, { aggregation_scope: "device_day_total" }),
  ])], [], basis, "2026-11-09");
  expect(tracks.length).toBe(6);
  expect(tracks.map(t => t.values[dates[0]]).sort((a,b)=>a-b)).toEqual([0,40,41,42,43,44]);
  expect(tracks[0].values).toEqual({ [dates[0]]: 0, [dates[4]]: 59 });
});

test("SDNN and RMSSD stay separate, without today's partial values or a mismatched zone", () => {
  const points = [reading(dates[0], 15, { unit: "ms" }), reading(dates[14], 21)];
  const tracks = replayTracks([daily(points, "vital.hrv_sdnn"), daily(points, "vital.hrv_rmssd"),
    { ...daily(points), time_zone: "UTC" }], [], basis, dates[14]);
  expect(tracks.map(t => t.id)).toEqual(["vital.hrv_sdnn", "vital.hrv_rmssd"]);
  expect(tracks.every(t => t.values[dates[14]] === undefined)).toBe(true);
});

test("moments use local dates while date-only specimens keep the printed date", () => {
  const at = "2026-11-01T00:00:00Z";
  const anchors = replayAnchors([{ title: "Flight", start_at: at }], [
    { specimen_at: at, date_only: true }, { specimen_at: at, date_only: true },
    { specimen_at: at, date_only: false },
  ], basis);
  expect(anchors).toContainEqual({ day: "2026-10-31", title: "Flight" });
  expect(anchors.filter(a => a.title === null).map(a => a.day).sort()).toEqual(["2026-10-31","2026-11-01"]);
});

test("a replay file is limited to the selected days and contains no names or source identifiers", () => {
  const [track] = replayTracks([daily([reading("2026-10-01", 99), reading(dates[2], 60)])],
    [{ id: "private-stream", device_label: "Name's Watch" }], basis, "2026-11-12");
  const file = replayFile(dates, [track], "lower", "worse", basis.time_zone, "2026-11-12", false);
  const text = JSON.stringify(file);
  for (const value of ["private", "Name's Watch", "2026-10-01", "Flight"]) expect(text).not.toContain(value);
  expect(file.signals[0].values).toHaveLength(15);
  expect(file.signals[0].values.slice(0, 3)).toEqual([null, null, 60]);
  expect(file.signals[0].day_start_minutes).toBe(0);
  expect(file.experience).toBe("worse");
  expect(file.signals[0].change).toBeNull();
  expect(replayAnchors([], [], UTC_TIME_BASIS)).toEqual([]);
});

test("source codes stay stable across reordering and differ across participants and devices", () => {
  const a = reading(dates[0], 64);
  const b = reading(dates[0], 57, { stream_id: "other-watch" });
  const load = (rows: DailyBucket[], owner = "one") =>
    replayTracks([daily(rows)], [], basis, "2026-11-09", owner);
  const [one, two] = load([a, b]);
  const [ranked] = preferredTracks(load([b, a, { ...b, day: dates[1] }]));
  expect(ranked[0].key).toBe(two.key);
  expect(ranked.find(t => t.key === one.key)?.values[dates[0]]).toBe(64);
  expect(one.key).not.toBe(two.key);
  expect(one.key).not.toBe(load([a], "two")[0].key);
  expect(largestGap(one, two, dates)).toEqual({ day: dates[0], left: 64, right: 57, difference: 7 });
  expect(largestGap(one, { ...two, unit: "ms" }, dates)).toBeNull();
  const file = replayFile(dates, [one, two], "observe", null, basis.time_zone, "2026-11-11", false);
  expect(file.signals.map(row => row.source_key)).toEqual([one.key, two.key]);
});

test("calendar cutoff and last reading differ, and an unfinished week withholds the after median", () => {
  const [track] = replayTracks([daily(dates.slice(0, 12).map(day => reading(day, 12)))], [], basis, "2026-11-12");
  const file = replayFile(dates, [track], null, null, basis.time_zone, dates[14], false);
  expect(file.calendar_cutoff).toBe(dates[13]);
  expect(file.signals[0].last_reading_day).toBe(dates[11]);
  expect(file.signals[0].after).toEqual({ days: 4, median: null });
  expect(file.signals[0].change).toBeNull();
  expect(file.method.complete_days_verified).toBe(false);
});

test("stage sleep follows the wake day, reconciles overlaps, and keeps streams apart", () => {
  const stage = (stream_id: string, start: string, end: string) => ({
    t: start, interval_end: end, source_id: "phone", stream_id, code: "core",
    value: null, unit: null, confidence: null,
  });
  const tracks = stageTracks([
    stage("a", "2026-10-31T23:00Z", "2026-11-01T06:00Z"),
    stage("a", "2026-11-01T01:00Z", "2026-11-01T03:00Z"),
    stage("b", "2026-10-31T23:00Z", "2026-11-01T07:00Z"),
    stage("a", "2026-11-01T23:00Z", "2026-11-02T06:00Z"),
  ], [], UTC_TIME_BASIS, "2026-11-02", null);
  expect(tracks.map(t => t.values)).toEqual([{ "2026-11-01": 420 }, { "2026-11-01": 480 }]);
  expect(tracks[0].key).not.toBe(tracks[1].key);
});

test("a wake before a 4am boundary keeps its own calendar date", () => {
  const points = [1, 2, 3].map(day => ({
    t: "2026-11-0" + day + "T00:00:00Z",
    interval_end: "2026-11-0" + day + (day === 2 ? "T03:30:00Z" : "T06:00:00Z"),
    code: "core", value: null, unit: null, confidence: null, source_id: "phone", stream_id: "a",
  }));
  const [sleep] = stageTracks(points, [], { time_zone: "UTC", day_boundary_minutes: 240 }, "2026-11-04", null);
  expect(sleep.values).toEqual({ "2026-11-01": 360, "2026-11-02": 210, "2026-11-03": 360 });
  expect(sleep.boundary).toBe(0);
});
