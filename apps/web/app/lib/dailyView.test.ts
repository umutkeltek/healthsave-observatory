// The Signal chart's daily view: when the raw read is cut at the row limit the
// page draws one value per day for each device stream, says so, and asks the
// daily route for the same window. Stubbed backend, no module mocks.
import { afterEach, beforeEach, describe, expect, test } from "bun:test";

import { type DailyBucket, type MetricDaily, type MetricSeries, SERIES_ROW_LIMIT } from "./api";
import {
  chartViewLabel,
  dailyDateLabel,
  dailyGroupSummaries,
  dailyPoints,
  dailyValueWords,
  isCutAtRowLimit,
  readingLineKeys,
  shortHistoryNote,
  splitDailyGroupKey,
} from "./dailyView";
import { safeChartForRange } from "./load";
import { clearSwrCache } from "./ttlCache";

const METRIC = {
  id: "vital.heart_rate",
  display_name: "Heart Rate",
  category: "vital",
  value_type: "numeric",
  canonical_unit: "bpm",
};
const SOURCE = "11111111-1111-1111-1111-111111111111";
const WATCH = "22222222-2222-2222-2222-222222222222";
const RING = "33333333-3333-3333-3333-333333333333";

function series(range: string, count: number): MetricSeries {
  return {
    metric: METRIC,
    range,
    start: "",
    end: "",
    points: Array.from({ length: count }, (_, i) => ({
      t: new Date(Date.UTC(2026, 10, 1) + i * 60_000).toISOString(),
      value: 60 + (i % 10),
      code: null,
      unit: "bpm",
      source_id: SOURCE,
      stream_id: WATCH,
      confidence: null,
    })),
  };
}

function bucket(over: Partial<DailyBucket>): DailyBucket {
  return {
    day: "2026-03-01",
    t: "2026-03-01T00:00:00+01:00",
    source_id: SOURCE,
    stream_id: WATCH,
    aggregation_scope: "interval_component",
    unit: "bpm",
    rollup: "mean",
    value: 62,
    count: 4,
    numeric_count: 4,
    mean: 62,
    min: 55,
    max: 70,
    sum: 248,
    latest: 60,
    first_at: "2026-03-01T06:00:00Z",
    last_at: "2026-03-01T20:00:00Z",
    ...over,
  };
}

function daily(range: string, buckets: DailyBucket[]): MetricDaily {
  return {
    metric: METRIC,
    range,
    start: "",
    end: "",
    view: "daily",
    time_zone: "Europe/Zurich",
    row_limit: SERIES_ROW_LIMIT,
    reading_count: buckets.reduce((n, b) => n + b.count, 0),
    buckets,
  };
}

describe("daily points", () => {
  test("two devices on the same day stay two lines, never averaged", () => {
    const points = dailyPoints(
      daily("all", [bucket({ stream_id: WATCH, value: 62 }), bucket({ stream_id: RING, value: 51 })]),
    );
    expect(points.map((p) => [p.source_id, p.value])).toEqual([
      [`${WATCH}|interval_component`, 62],
      [`${RING}|interval_component`, 51],
    ]);
  });

  test("a phone total explains what the line counts", () => {
    expect(dailyValueWords(daily("30d", [bucket({ rollup: "phone_day_total" })]))).toBe("the day's total on this phone");
  });

  test("a day total stays its own line beside the summed readings", () => {
    const body = daily("1y", [
      bucket({ rollup: "sum", value: 1000, unit: "count" }),
      bucket({
        stream_id: null,
        aggregation_scope: "owner_all_source_day_total",
        rollup: "day_total",
        value: 8000,
        unit: "count",
      }),
    ]);
    const lines = new Map(dailyPoints(body).map((p) => [p.source_id, p.value]));
    expect(lines.get(`${WATCH}|interval_component`)).toBe(1000);
    expect(lines.get(`${SOURCE}|owner_all_source_day_total`)).toBe(8000);
    expect(splitDailyGroupKey(`${SOURCE}|owner_all_source_day_total`)).toEqual({ id: SOURCE, dayTotal: true });
    expect(splitDailyGroupKey(`${WATCH}|interval_component`)).toEqual({ id: WATCH, dayTotal: false });
  });

  test("days come back in order and empty days are left out", () => {
    const points = dailyPoints(
      daily("all", [
        bucket({ day: "2026-03-02", t: "2026-03-02T00:00:00+01:00", value: 64 }),
        bucket({ value: null }),
        bucket({ day: "2026-02-28", t: "2026-02-28T00:00:00+01:00", value: 61 }),
      ]),
    );
    expect(points.map((p) => p.value)).toEqual([61, 64]);
  });

  test("source summaries count every reading, not every day", () => {
    const summaries = dailyGroupSummaries(
      daily("all", [
        bucket({ count: 4000, numeric_count: 4000 }),
        bucket({ day: "2026-03-02", count: 3000, numeric_count: 2990, last_at: "2026-03-02T21:00:00Z" }),
      ]),
    );
    expect(summaries).toEqual([
      { key: `${WATCH}|interval_component`, readings: 7000, numericReadings: 6990, lastAt: "2026-03-02T21:00:00Z" },
    ]);
  });
});

describe("daily dates and lines", () => {
  test("a day is labelled by the owner's calendar date, whatever the server's zone", () => {
    expect(dailyDateLabel("2026-03-01T00:00:00+01:00")).toBe("Mar 1");
    expect(dailyDateLabel("2026-03-01T00:00:00+09:00")).toBe("Mar 1");
    expect(dailyDateLabel("2026-03-01T00:00:00-08:00")).toBe("Mar 1");
  });

  test("a day-total line is not counted as one more source", () => {
    const keys = [`${WATCH}|interval_component`, `${RING}|interval_component`, `${SOURCE}|owner_all_source_day_total`];
    expect(readingLineKeys(keys)).toEqual([`${WATCH}|interval_component`, `${RING}|interval_component`]);
  });
});

describe("chart view label", () => {
  test("the daily view says it is daily, what a day's value is, and how many readings the range holds", () => {
    const label = chartViewLabel(series("all", SERIES_ROW_LIMIT), daily("all", [bucket({ count: 48210 })]), false);
    expect(label?.kind).toBe("daily");
    expect(label?.text).toContain("Daily view: one value per day for each source (the day's average)");
    expect(label?.text).toContain("48,210 readings");
    expect(label?.text).toContain("5,000");
  });

  test("a range under the limit says every reading is drawn", () => {
    const label = chartViewLabel(series("30d", 120), null, false);
    expect(label).toEqual({ kind: "readings", text: "Every reading: 120 readings, each drawn as it arrived." });
  });

  test("a cut read whose daily view failed says only the newest readings are shown", () => {
    const label = chartViewLabel(series("all", SERIES_ROW_LIMIT), null, true);
    expect(label?.kind).toBe("cut");
    expect(label?.text).toContain("only the newest 5,000 readings");
  });

  test("no readings, no label", () => {
    expect(chartViewLabel(null, null, false)).toBeNull();
  });
});

describe("short history note", () => {
  const now = new Date("2026-12-09T12:00:00Z");

  test("a long range with a few weeks of phone data names both causes: the first sync and Apple Health's date limit", () => {
    const note = shortHistoryNote({ range: "all", earliest: "2026-11-09T08:00:00Z", fromPhone: true, complete: true, now });
    expect(note).toBe(
      "Only 31 days are on this server so far. " +
        "The HealthSave iPhone app's first sync sends up to the last 30 days; older readings arrive when Backfill Past Data finishes in the app (it runs while the app is open). " +
        "Apple Health may also share only part of your history: since iOS 27 it can let HealthSave read data from a chosen date only, and days before that date are not sent to this server. " +
        "You can see this choice in the iPhone's Health settings, under Data Access & Devices → HealthSave.",
    );
  });

  test("the note informs and never asks the person to share more", () => {
    const note = shortHistoryNote({ range: "1y", earliest: "2026-12-08T08:00:00Z", fromPhone: true, complete: true, now }) ?? "";
    expect(note.startsWith("Only 2 days are on this server so far.")).toBe(true);
    expect(note).not.toMatch(/\b(allow|grant|turn on|enable|give)\b/i);
  });

  test("silent for short ranges, long histories, other sources, or a read that was cut", () => {
    const base = { range: "1y", earliest: "2026-11-09T08:00:00Z", fromPhone: true, complete: true, now };
    expect(shortHistoryNote({ ...base, range: "30d" })).toBeNull();
    expect(shortHistoryNote({ ...base, earliest: "2025-01-01T00:00:00Z" })).toBeNull();
    expect(shortHistoryNote({ ...base, fromPhone: false })).toBeNull();
    expect(shortHistoryNote({ ...base, complete: false })).toBeNull();
    expect(shortHistoryNote({ ...base, earliest: null })).toBeNull();
  });
});

const realFetch = globalThis.fetch;
let answers: Record<string, () => Response> = {};
let requested: string[] = [];

beforeEach(() => {
  clearSwrCache();
  requested = [];
  answers = {};
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    const url = String(input);
    requested.push(url);
    const path = url.replace(/^https?:\/\/[^/]+/, "");
    for (const [suffix, answer] of Object.entries(answers)) {
      if (path.endsWith(suffix)) return answer();
    }
    return Response.json({ detail: "unexpected" }, { status: 500 });
  }) as typeof fetch;
});

afterEach(() => {
  globalThis.fetch = realFetch;
  clearSwrCache();
});

describe("safeChartForRange", () => {
  test("a raw read cut at the row limit reads the daily view of the same range", async () => {
    answers = {
      "/series?range=1y": () => Response.json(series("1y", SERIES_ROW_LIMIT)),
      "/daily?range=1y": () => Response.json(daily("1y", [bucket({ count: 48210 })])),
    };
    const chart = await safeChartForRange(METRIC.id, "1y");
    expect(chart.read.kind).toBe("requested");
    expect(chart.daily?.reading_count).toBe(48210);
    expect(chart.dailyFailed).toBe(false);
  });

  test("a raw read under the limit never asks for the daily view", async () => {
    answers = { "/series?range=30d": () => Response.json(series("30d", 300)) };
    const chart = await safeChartForRange(METRIC.id, "30d");
    expect(chart.daily).toBeNull();
    expect(chart.dailyFailed).toBe(false);
    expect(requested.some((url) => url.includes("/daily"))).toBe(false);
    expect(isCutAtRowLimit(series("30d", 300))).toBe(false);
  });

  test("an all-time fallback that was cut reads the all-time daily view", async () => {
    answers = {
      "/series?range=90d": () => Response.json(series("90d", 0)),
      "/series?range=all": () => Response.json(series("all", SERIES_ROW_LIMIT)),
      "/daily?range=all": () => Response.json(daily("all", [bucket({})])),
    };
    const chart = await safeChartForRange(METRIC.id, "90d");
    expect(chart.read.kind).toBe("fallback");
    expect(chart.daily?.range).toBe("all");
  });

  test("a failed daily read keeps the cut readings and marks the view as cut", async () => {
    answers = {
      "/series?range=all": () => Response.json(series("all", SERIES_ROW_LIMIT)),
      "/daily?range=all": () => Response.json({ detail: "boom" }, { status: 500 }),
    };
    const chart = await safeChartForRange(METRIC.id, "all");
    expect(chart.read.kind).toBe("requested");
    expect(chart.daily).toBeNull();
    expect(chart.dailyFailed).toBe(true);
  });
});
