import { describe, expect, test } from "bun:test";
import { UTC_TIME_BASIS } from "./analyticalTime";
import type { Finding, MetricSeries, SeriesPoint } from "./api";
import {
  dailyMedians,
  dailyReadings,
  lastReadingLabel,
  trendWindow,
  recoveryRecency,
  todaySelection,
  todaySelectionUrl,
  sleepDurationFromStages,
  todayFindings,
  todayReadings,
  DEFAULT_TODAY_METRICS,
  presentTodayDefs,
} from "./todayPresentation";
import { UTC_TIME_BASIS } from "./analyticalTime";
import { METRIC_NOTES, metricOneLiner } from "./metricNotes";

function point(
  value: number,
  t: string,
  source = "watch",
  extra: Partial<SeriesPoint> = {},
): SeriesPoint {
  return {
    value,
    t,
    source_id: source,
    stream_id: source,
    code: null,
    unit: "ms",
    confidence: null,
    ...extra,
  };
}
function series(points: SeriesPoint[]): MetricSeries {
  return {
    metric: {
      id: "vital.hrv_sdnn",
      display_name: "HRV SDNN",
      category: "vital",
      value_type: "quantity",
      canonical_unit: "ms",
    },
    range: "7d",
    start: "2026-10-01",
    end: "2026-10-08",
    points,
  };
}

test("a day total is named by its day at home, never by the hours since midnight", () => {
  for (const [zone, midnight, now] of [
    ["America/Los_Angeles", "2026-12-22T08:00:00Z", "2026-12-23T06:22:00Z"],
    ["Europe/Istanbul", "2026-12-22T21:00:00Z", "2026-12-23T06:22:00Z"],
    ["Asia/Kolkata", "2026-12-22T18:30:00Z", "2026-12-23T06:22:00Z"],
  ]) {
    const basis = { time_zone: zone, day_boundary_minutes: 240 };
    expect(lastReadingLabel(midnight, true, basis, undefined, now)).toBe("today so far");
    const nextDay = new Date(Date.parse(now) + 86_400_000).toISOString();
    expect(lastReadingLabel(midnight, true, basis, undefined, nextDay)).toBe(zone === "America/Los_Angeles" ? "Dec 22" : "Dec 23");
  }
  const anHourAgo = new Date(Date.now() - 3_600_000).toISOString();
  expect(lastReadingLabel(anHourAgo, false, UTC_TIME_BASIS)).toBe("1h ago");
  expect(lastReadingLabel(null, true, UTC_TIME_BASIS)).toBe(lastReadingLabel(null, false, UTC_TIME_BASIS));
});

describe("Today readings", () => {
  test("recovery ages independently of sync, with explicit missing and future-date states", () => {
    const now = Date.parse("2026-10-17T06:00:00Z");
    expect(recoveryRecency("2026-10-17T05:59:00Z", now)).toBe("current");
    expect(recoveryRecency("2026-10-16T06:00:00Z", now)).toBe("older");
    expect(recoveryRecency(null, now)).toBe("unknown");
    expect(recoveryRecency("not-a-date", now)).toBe("unknown");
    expect(recoveryRecency("2026-10-18T00:00:00Z", now)).toBe("unknown");
  });

  test("exploration links restore known metrics and ranges and safely default unknown ones", () => {
    const ids = ["vital.hrv_sdnn", "activity.steps"];
    const href = todaySelectionUrl(
      "http://localhost:4173/?mode=observatory#today-reading-detail",
      "activity.steps",
      7,
    );
    const url = new URL(href, "http://localhost:4173");
    expect(url.searchParams.get("mode")).toBe("observatory");
    expect(url.hash).toBe("#today-reading-detail");
    expect(todaySelection(url.searchParams, ids, ids[0])).toEqual({
      selectedId: "activity.steps",
      range: 7,
    });
    expect(
      todaySelection(
        new URLSearchParams("metric=missing&range=999d"),
        ids,
        ids[0],
      ),
    ).toEqual({ selectedId: "vital.hrv_sdnn", range: 30 });
  });

  test("daily totals keep the latest snapshot instead of adding or averaging it", () => {
    const readings = todayReadings(
      series([
        point(8000, "2026-10-02T00:00:00Z", "watch", {
          aggregation_scope: "owner_all_source_day_total",
        }),
        point(2000, "2026-10-01T22:00:00Z", "ring", {
          aggregation_scope: "owner_all_source_day_total",
        }),
        point(700, "2026-10-02T13:00:00Z", "phone"),
        point(50, "2026-10-03T00:00:00Z", "watch", {
          aggregation_scope: "owner_all_source_day_total",
        }),
      ]),
    );
    expect(dailyReadings(readings, UTC_TIME_BASIS)).toEqual([
      { date: "2026-10-02", value: 8000 },
      { date: "2026-10-03", value: 50 },
    ]);
  });

  test("seven-day windows include today and the six dates before it, without moving to stale data", () => {
    const days = [
      { date: "2026-10-09", value: 10 },
      { date: "2026-10-10", value: 20 },
      { date: "2026-10-16", value: 30 },
      { date: "2026-10-17", value: 40 },
    ];
    expect(trendWindow(days, 7, "2026-10-16")).toEqual(
      days.slice(1, 3),
    );
    expect(trendWindow(days.slice(0, 1), 7, "2026-10-16")).toEqual(
      [],
    );
    expect(trendWindow(days.slice(0, 1), 30, "2026-10-16")).toEqual(
      days.slice(0, 1),
    );
  });

  test("sorts valid readings and keeps a single source instead of averaging conflicting devices", () => {
    const values = todayReadings(
      series([
        point(60, "2026-10-03T10:00:00Z"),
        point(120, "2026-10-02T10:00:00Z", "ring"),
        point(40, "2026-10-01T10:00:00Z"),
        point(NaN, "2026-10-04T10:00:00Z"),
        point(50, "invalid"),
      ]),
    );
    expect(values.map((p) => p.value)).toEqual([40, 60]);
    expect(todayReadings(null)).toEqual([]);
  });
  test("prefers an explicitly primary stream over the latest competing stream", () => {
    expect(
      todayReadings(
        series([
          point(40, "2026-10-01", "watch", { is_primary: true }),
          point(90, "2026-10-02", "ring"),
        ]),
      ).map((p) => p.value),
    ).toEqual([40]);
  });
  test("uses canonical owner totals without adding their component observations", () => {
    expect(
      todayReadings(
        series([
          point(900, "2026-10-01", "phone"),
          point(300, "2026-10-01", "watch"),
          point(1100, "2026-10-01", "owner", {
            aggregation_scope: "owner_all_source_day_total",
          }),
        ]),
      ).map((p) => p.value),
    ).toEqual([1100]);
  });
  test("daily medians resist an outlier and do not invent missing days", () => {
    const points = todayReadings(
      series([
        point(40, "2026-10-01T01:00:00Z"),
        point(50, "2026-10-01T02:00:00Z"),
        point(900, "2026-10-01T03:00:00Z"),
        point(70, "2026-10-03T01:00:00Z"),
        point(80, "2026-10-03T02:00:00Z"),
      ]),
    );
    expect(dailyMedians(points, UTC_TIME_BASIS)).toEqual([
      { date: "2026-10-01", value: 50 },
      { date: "2026-10-03", value: 75 },
    ]);
  });
  test("sleep uses real reconciled intervals and never multiplies overlapping stages", () => {
    const stages = series([
      point(0, "2026-10-01T22:00:00Z", "watch", {
        value: null,
        code: "core",
        interval_end: "2026-10-02T02:00:00Z",
      }),
      point(0, "2026-10-01T22:00:00Z", "phone", {
        value: null,
        code: "asleep",
        interval_end: "2026-10-02T02:00:00Z",
      }),
    ]);
    expect(sleepDurationFromStages(stages, UTC_TIME_BASIS)?.points.map((p) => p.value)).toEqual(
      [240],
    );
    expect(
      sleepDurationFromStages(
        series([point(0, "2026-10-01", "watch", { code: "core" })]),
        UTC_TIME_BASIS,
      )?.points,
    ).toEqual([]);
  });
});

test("Today findings show the latest check per metric and kind, with attention first", () => {
  const finding = (
    id: number,
    type: string,
    metric: string,
    created: string,
  ): Finding => ({
    id,
    finding_type: type,
    metric,
    created_at: created,
    severity: null,
    structured_data: {},
    card: null,
    schema_version: 0,
  });
  const selected = todayFindings([
    finding(1, "recovery_score", "recovery", "2026-10-04"),
    finding(2, "trend", "activity.steps", "2026-10-01"),
    finding(3, "trend", "activity.steps", "2026-10-04"),
    finding(4, "anomaly", "vital.resting_heart_rate", "2026-10-03"),
    finding(5, "summary", "sleep.stage", "2026-10-04"),
    finding(6, "summary", "body.weight", "2026-10-04"),
  ], UTC_TIME_BASIS).map((group) => group.finding.id);
  expect(selected[0]).toBe(4);
  expect(selected).not.toContain(1);
  expect(selected).not.toContain(2);
  expect(selected).toHaveLength(3);
});

describe("RMSSD beside SDNN on Today", () => {
  const hrvSeries = (id: string, values: number[]): MetricSeries => ({
    metric: { id, display_name: id, category: "vital", value_type: "quantity", canonical_unit: "ms" },
    range: "30d",
    start: "2026-11-01T00:00:00Z",
    end: "2026-11-24T00:00:00Z",
    points: values.map((v, i) => point(v, `2026-11-2${i}T07:00:00Z`)),
  });

  test("SDNN and RMSSD are two separate default cards, RMSSD right after SDNN", () => {
    const ids = DEFAULT_TODAY_METRICS.map((m) => m.id);
    expect(ids.indexOf("vital.hrv_rmssd")).toBe(ids.indexOf("vital.hrv_sdnn") + 1);
    const titles = Object.fromEntries(DEFAULT_TODAY_METRICS.map((m) => [m.id, m.title]));
    expect(titles["vital.hrv_sdnn"]).toBe("HRV · SDNN");
    expect(titles["vital.hrv_rmssd"]).toBe("HRV · RMSSD");
  });

  test("the RMSSD card shows only when RMSSD has readings", () => {
    const sdnnOnly = new Map([["vital.hrv_sdnn", hrvSeries("vital.hrv_sdnn", [48, 52])]]);
    expect(presentTodayDefs(DEFAULT_TODAY_METRICS, false, sdnnOnly).map((m) => m.id)).not.toContain(
      "vital.hrv_rmssd",
    );
    const both = new Map([
      ["vital.hrv_sdnn", hrvSeries("vital.hrv_sdnn", [48, 52])],
      ["vital.hrv_rmssd", hrvSeries("vital.hrv_rmssd", [61, 66])],
    ]);
    const shown = presentTodayDefs(DEFAULT_TODAY_METRICS, false, both).map((m) => m.id);
    expect(shown).toContain("vital.hrv_sdnn");
    expect(shown).toContain("vital.hrv_rmssd");
    expect(shown).toHaveLength(DEFAULT_TODAY_METRICS.length);
  });

  test("a pinned list is never trimmed", () => {
    const pinned = [{ id: "vital.hrv_rmssd", title: "HRV (RMSSD)" }];
    expect(presentTodayDefs(pinned, true, new Map())).toEqual(pinned);
  });

  test("RMSSD carries the iPhone app's one line; SDNN carries none", () => {
    expect(metricOneLiner("vital.hrv_rmssd")).toBe(
      "A second way to measure HRV. Compare it only with its own past readings.",
    );
    expect(metricOneLiner("vital.hrv_sdnn")).toBeNull();
    expect(METRIC_NOTES["vital.hrv_rmssd"]?.[0]).toBe(metricOneLiner("vital.hrv_rmssd"));
  });
});
