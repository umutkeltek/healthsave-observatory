import { describe, expect, test } from "bun:test";

import type { Finding } from "./api";
import { findingGroups, warningsFirst } from "./findingGroups";
import { pageText } from "./pageText";

const ISTANBUL = { time_zone: "Europe/Istanbul", day_boundary_minutes: 240 };
const pt = pageText("pt-BR");

const reading = (
  id: number,
  detected_at: string,
  value: number,
  overrides: { metric?: string; mean?: number; sd?: number; created_at?: string } = {},
): Finding => {
  const { metric = "hrv", mean = 46.5, sd = 8.5 } = overrides;
  const magnitude = (value - mean) / sd;
  return {
    id,
    finding_type: "anomaly",
    metric,
    severity: Math.abs(magnitude) >= 3 ? "alert" : "info",
    structured_data: {
      metric,
      magnitude,
      direction: magnitude > 0 ? "up" : "down",
      detected_at,
      context: { value, baseline_mean: mean, baseline_stddev: sd },
    },
    created_at: overrides.created_at ?? "2026-12-23T05:00:00Z",
    card: null,
    schema_version: 1,
  };
};

// Nine low readings over two nights, as one upload leaves them in the database.
const NINE = [
  reading(1, "2026-12-21T22:10:00Z", 28),
  reading(2, "2026-12-22T00:10:00Z", 27),
  reading(3, "2026-12-22T01:40:00Z", 26),
  reading(4, "2026-12-22T03:20:00Z", 28),
  reading(5, "2026-12-22T20:30:00Z", 25),
  reading(6, "2026-12-22T23:10:00Z", 24),
  reading(7, "2026-12-23T00:40:00Z", 21),
  reading(8, "2026-12-23T02:10:00Z", 23),
  reading(9, "2026-12-23T03:50:00Z", 26),
];

describe("one warning per event", () => {
  test("nine low readings on two nights are one card in plain words", () => {
    const groups = findingGroups([...NINE].reverse(), ISTANBUL);
    expect(groups).toHaveLength(1);
    expect(groups[0].finding.id).toBe(7);
    expect(groups[0].claim).toBe(
      "Heart rate variability went as low as 21 ms on the nights to Dec 22 and 23. Your usual range is 38 to 55 ms.",
    );
    expect(groups[0].others.map((finding) => finding.id)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
  });

  test("one night says the reading, the range and the night it belongs to", () => {
    expect(findingGroups(NINE.slice(4), ISTANBUL)[0].claim).toBe(
      "Heart rate variability was 21 ms on the night to Dec 23. Your usual range is 38 to 55 ms.",
    );
  });

  test("the day is the person's own: the same instant is another day elsewhere", () => {
    const claims = ["Europe/Istanbul", "America/Los_Angeles"].map(
      (time_zone) =>
        findingGroups([reading(1, "2026-12-23T09:30:00Z", 21)], { time_zone, day_boundary_minutes: 0 })[0].claim,
    );
    expect(claims[0]).toStartWith("Heart rate variability was 21 ms on Dec 23.");
    expect(claims[1]).toStartWith("Heart rate variability was 21 ms on the night to Dec 23.");
  });

  test("a reading stored by the check and again by the daily brief counts once", () => {
    const twice = { ...reading(1, "2026-12-23T00:40:00Z", 21), id: 9, created_at: "2026-12-23T07:00:00Z" };
    const [group] = findingGroups([twice, reading(1, "2026-12-23T00:40:00+00:00", 21)], ISTANBUL);
    expect(group.others).toEqual([]);
    expect(group.finding.id).toBe(9);
  });

  test("three days in a row are one card, a gap starts a new one", () => {
    const at = (day: string) => `2026-12-${day}T10:00:00Z`;
    const groups = findingGroups(
      [reading(4, at("16"), 24), reading(3, at("12"), 25), reading(2, at("11"), 22), reading(1, at("10"), 26)],
      ISTANBUL,
    );
    expect(groups.map((group) => group.claim)).toEqual([
      "Heart rate variability was 24 ms on Dec 16. Your usual range is 38 to 55 ms.",
      "Heart rate variability went as low as 22 ms between Dec 10 and 12. Your usual range is 38 to 55 ms.",
    ]);
  });

  test("two events stored by the same upload show the later one first", () => {
    const groups = findingGroups(
      [reading(1, "2026-12-01T10:00:00Z", 24), reading(2, "2026-12-20T10:00:00Z", 24)],
      ISTANBUL,
    );
    expect(groups.map((group) => group.finding.id)).toEqual([2, 1]);
  });

  test("neighbouring days join over the end of a month", () => {
    const groups = findingGroups(
      [reading(2, "2027-01-01T10:00:00Z", 24), reading(1, "2026-12-31T10:00:00Z", 22)],
      ISTANBUL,
    );
    expect(groups[0].claim).toStartWith("Heart rate variability went as low as 22 ms on Dec 31 and Jan 1.");
  });

  test("a high day and a low day beside it stay two cards, and so do two signals", () => {
    const groups = findingGroups(
      [
        reading(3, "2026-12-23T10:00:00Z", 75, { metric: "vital.resting_heart_rate", mean: 58, sd: 2 }),
        reading(2, "2026-12-23T10:00:00Z", 72),
        reading(1, "2026-12-22T10:00:00Z", 22),
      ],
      ISTANBUL,
    );
    expect(groups.map((group) => group.claim)).toEqual([
      "Resting heart rate was 75 bpm on Dec 23. Your usual range is 56 to 60 bpm.",
      "Heart rate variability was 72 ms on Dec 23. Your usual range is 38 to 55 ms.",
      "Heart rate variability was 22 ms on Dec 22. Your usual range is 38 to 55 ms.",
    ]);
  });

  test("a resting heart rate stored at night belongs to its date, not to a night", () => {
    const [group] = findingGroups(
      [reading(1, "2026-12-22T21:30:00Z", 75, { metric: "vital.resting_heart_rate", mean: 58, sd: 2 })],
      ISTANBUL,
    );
    expect(group.claim).toStartWith("Resting heart rate was 75 bpm on Dec 23.");
  });

  test("a range narrower than one unit keeps a decimal", () => {
    const [group] = findingGroups(
      [reading(1, "2026-12-23T10:00:00Z", 60, { metric: "vital.resting_heart_rate", mean: 58, sd: 0.4 })],
      ISTANBUL,
    );
    expect(group.claim).toEndWith("Your usual range is 57.6 to 58.4 bpm.");
  });

  test("a stored row without its numbers still gets a plain sentence and never a z", () => {
    const thin: Finding = {
      ...reading(1, "2026-12-23T10:00:00Z", 21),
      structured_data: { magnitude: -2.2, direction: "down" },
    };
    const [group] = findingGroups([thin], ISTANBUL);
    expect(group.claim).toBe("Heart rate variability was below your usual range.");
  });

  test("Portuguese says the same", () => {
    expect(findingGroups(NINE, ISTANBUL, pt)[0].claim).toBe(
      "Variabilidade da frequência cardíaca: chegou ao mínimo de 21 ms nas noites para 22 e 23 de dez. Sua faixa habitual é de 38 a 55 ms.",
    );
    expect(findingGroups(NINE.slice(4), ISTANBUL, pt)[0].claim).toBe(
      "Variabilidade da frequência cardíaca: 21 ms na noite para 23 de dez. Sua faixa habitual é de 38 a 55 ms.",
    );
  });
});

const result = (id: number, created_at: string, overrides: Partial<Finding>): Finding => ({
  id,
  finding_type: "correlation",
  metric: "activity.steps~activity.active_energy",
  severity: "info",
  structured_data: { period_days: 90 },
  created_at,
  card: null,
  schema_version: 1,
  ...overrides,
});

describe("one card per result, however often it was refreshed", () => {
  const recovery = (id: number, created_at: string, score: number) =>
    result(id, created_at, { finding_type: "recovery_score", metric: "recovery", structured_data: { score } });

  test("the newest recovery score is shown, earlier ones stay reachable", () => {
    const groups = findingGroups(
      [recovery(1, "2026-12-22T06:00:00Z", 64), recovery(3, "2026-12-23T09:00:00Z", 80), recovery(2, "2026-12-23T08:00:00Z", 80)],
      ISTANBUL,
    );
    expect(groups).toHaveLength(1);
    expect(groups[0].finding.id).toBe(3);
    expect(groups[0].others.map((finding) => finding.id)).toEqual([2, 1]);
  });

  test("a pair counts once per period, in either order", () => {
    const groups = findingGroups(
      [
        result(1, "2026-12-01T10:00:00Z", {}),
        result(2, "2026-12-23T10:00:00Z", { metric: "activity.active_energy~activity.steps" }),
        result(3, "2026-12-23T10:00:00Z", { structured_data: { period_days: 30 } }),
        result(4, "2026-12-23T10:00:00Z", { metric: "vital.heart_rate~vital.hrv_sdnn" }),
      ],
      ISTANBUL,
    );
    expect(groups.map((group) => [group.finding.id, group.others.length])).toEqual([
      [2, 1],
      [3, 0],
      [4, 0],
    ]);
  });
});

describe("a claim counts the days that hold data", () => {
  const claim = (overrides: Partial<Finding>, tr = pt) =>
    [undefined, tr].map((text) => findingGroups([result(1, "2026-12-23T10:00:00Z", overrides)], ISTANBUL, text)[0].claim);

  test("a relationship says how it moved and on how many days", () => {
    expect(claim({ structured_data: { coefficient: 0.88, period_days: 90, days_with_data: 61 } })).toEqual([
      "They moved together, on 61 days with data in the last 90.",
      "Variaram no mesmo sentido, em 61 dias com dados nos últimos 90.",
    ]);
    expect(claim({ structured_data: { coefficient: -0.7, period_days: 90, days_with_data: 61 } })).toEqual([
      "They moved in opposite directions, on 61 days with data in the last 90.",
      "Variaram em sentidos opostos, em 61 dias com dados nos últimos 90.",
    ]);
  });

  test("a trend says its direction and on how many days", () => {
    expect(
      claim({ finding_type: "trend", metric: "hrv", structured_data: { direction: "down", period_days: 30, days_with_data: 28 } }),
    ).toEqual(["Went down, on 28 days with data in the last 30.", "Em queda, em 28 dias com dados nos últimos 30."]);
  });

  test("a row stored without the count names only the period, in the same words", () => {
    const stored = {
      claim: "Steps and active energy moved together (ρ=0.88) over 90 days",
      metric: "activity.steps~activity.active_energy",
      finding_type: "correlation",
    } as Finding["card"];
    expect(claim({ card: stored, structured_data: { coefficient: 0.88, period_days: 90 } })).toEqual([
      "They moved together over the last 90 days.",
      "Variaram no mesmo sentido nos últimos 90 dias.",
    ]);
  });
});

describe("what a reader sees first", () => {
  const relation = (id: number, created_at: string): Finding => ({
    ...reading(id, created_at, 0),
    finding_type: "correlation",
    metric: "vital.heart_rate~vital.hrv_sdnn",
    structured_data: { coefficient: -0.6, period_days: 90, paired_days: 61 },
    created_at,
  });

  test("a warning of the last week stands above a newer relationship", () => {
    const rows = [relation(20, "2026-12-23T10:00:00Z"), reading(1, "2026-12-23T00:40:00Z", 21)];
    expect(findingGroups(rows, ISTANBUL).map((group) => group.kind)).toEqual(["result", "event"]);
    expect(warningsFirst(findingGroups(rows, ISTANBUL)).map((group) => group.kind)).toEqual(["event", "result"]);
  });

  test("a warning older than a week keeps its place by date", () => {
    const old = reading(1, "2026-12-10T00:40:00Z", 21, { created_at: "2026-12-10T05:00:00Z" });
    const rows = [relation(20, "2026-12-23T10:00:00Z"), old];
    expect(warningsFirst(findingGroups(rows, ISTANBUL)).map((group) => group.kind)).toEqual(["result", "event"]);
  });

  test("the age of an event is that of its newest reading, not of its strongest", () => {
    const rows = [
      reading(1, "2026-12-22T00:10:00Z", 21, { created_at: "2026-12-22T05:00:00Z" }),
      reading(2, "2026-12-23T00:10:00Z", 24, { created_at: "2026-12-23T05:00:00Z" }),
    ];
    const [group] = findingGroups(rows, ISTANBUL);
    expect(group.finding.id).toBe(1);
    expect(group.storedAt).toBe("2026-12-23T05:00:00Z");
  });
});
