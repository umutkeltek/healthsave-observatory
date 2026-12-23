import { describe, expect, test } from "bun:test";

import {
  analyticalDayKey,
  analyticalDayOfWeek,
  analyticalWeekKey,
  calendarDayKey,
  currentAnalyticalDayOfWeek,
  dayTotalKey,
  isReadableZone,
  localClockMinutes,
  localDate,
  localDateTime,
  localHour,
  localMidnightMs,
  localTime,
  metricBasis,
  readingDateLabel,
  readingDayKey,
  yearAtHome,
} from "./analyticalTime";

const ISTANBUL = { time_zone: "Europe/Istanbul", day_boundary_minutes: 240 };

describe("person-local analytical time", () => {
  test("keeps readings before 04:00 local on the previous physiological day", () => {
    expect(analyticalDayKey("2026-07-10T00:30:00Z", ISTANBUL)).toBe("2026-07-09");
    expect(analyticalDayKey("2026-07-10T01:30:00Z", ISTANBUL)).toBe("2026-07-10");
  });

  test("keeps a watch's daily value on its date when the day starts at 04:00", () => {
    const midnight = "2026-07-09T21:00:00Z";
    expect(analyticalDayKey(midnight, metricBasis("vital.resting_heart_rate", ISTANBUL))).toBe("2026-07-10");
    expect(analyticalDayKey(midnight, metricBasis("vital.walking_heart_rate_average", ISTANBUL))).toBe("2026-07-10");
    expect(analyticalDayKey(midnight, metricBasis("vital.heart_rate", ISTANBUL))).toBe("2026-07-09");
  });

  test("uses the selected timezone for local hour", () => {
    expect(localHour("2026-07-10T00:30:00Z", ISTANBUL)).toBe(3);
    expect(localHour("2026-07-10T00:30:00Z", { time_zone: "America/New_York", day_boundary_minutes: 240 })).toBe(20);
  });

  test("highlights today using the shifted analytical day", () => {
    // Monday 03:30 in Istanbul is still Sunday's physiological day at a 04:00 boundary.
    expect(currentAnalyticalDayOfWeek(ISTANBUL, new Date("2026-07-13T00:30:00Z"))).toBe(6);
    expect(currentAnalyticalDayOfWeek(ISTANBUL, new Date("2026-07-13T01:30:00Z"))).toBe(0);
  });

  test("derives weekday and week from the shifted analytical day", () => {
    const day = analyticalDayKey("2026-07-13T01:00:00Z", ISTANBUL);
    expect(day).toBe("2026-07-13");
    expect(analyticalDayOfWeek(day!)).toBe(0);
    expect(analyticalWeekKey(day!)).toBe("2026-07-13");
  });
});

// Every expected date below was worked out from the zone's published offset.
describe("the person's own midnight", () => {
  const zone = (time_zone: string, day_boundary_minutes = 0) => ({ time_zone, day_boundary_minutes });
  const HOME = {
    istanbul: zone("Europe/Istanbul"), // +03:00 all year
    kolkata: zone("Asia/Kolkata"), // +05:30 all year
    losAngeles: zone("America/Los_Angeles"), // -08:00 in winter, -07:00 in summer
  };

  test("half past midnight and half past eleven at night fall on the same local date", () => {
    // 2026-12-23 00:30 and 23:30, local.
    expect(calendarDayKey("2026-12-22T21:30:00Z", HOME.istanbul)).toBe("2026-12-23");
    expect(calendarDayKey("2026-12-23T20:30:00Z", HOME.istanbul)).toBe("2026-12-23");
    expect(calendarDayKey("2026-12-22T19:00:00Z", HOME.kolkata)).toBe("2026-12-23");
    expect(calendarDayKey("2026-12-23T18:00:00Z", HOME.kolkata)).toBe("2026-12-23");
    expect(calendarDayKey("2026-12-23T08:30:00Z", HOME.losAngeles)).toBe("2026-12-23");
    expect(calendarDayKey("2026-12-24T07:30:00Z", HOME.losAngeles)).toBe("2026-12-23");
  });

  test("a day that starts at 04:00 moves readings, never the calendar date", () => {
    const late = zone("Europe/Istanbul", 240);
    expect(analyticalDayKey("2026-12-22T21:30:00Z", late)).toBe("2026-12-22");
    expect(calendarDayKey("2026-12-22T21:30:00Z", late)).toBe("2026-12-23");
  });

  test("the day total a phone stamps at its own midnight keeps the phone's date", () => {
    // Midnight of 2026-12-23 in each zone.
    expect(dayTotalKey("2026-12-22T21:00:00Z", HOME.istanbul)).toBe("2026-12-23");
    expect(dayTotalKey("2026-12-22T18:30:00Z", HOME.kolkata)).toBe("2026-12-23");
    expect(dayTotalKey("2026-12-23T08:00:00Z", HOME.losAngeles)).toBe("2026-12-23");
    expect(dayTotalKey("2026-12-22T21:00:00Z", zone("Europe/Istanbul", 240))).toBe("2026-12-23");
    expect(dayTotalKey("not a date", HOME.istanbul)).toBeNull();
  });

  test("days of 23 and 25 hours keep their own readings and their own total", () => {
    // Los Angeles 2026-03-08 runs 08:00Z to 07:00Z, 2026-11-01 runs 07:00Z to 08:00Z.
    const la = HOME.losAngeles;
    expect(calendarDayKey("2026-03-08T07:59:00Z", la)).toBe("2026-03-07");
    expect(calendarDayKey("2026-03-08T08:00:00Z", la)).toBe("2026-03-08");
    expect(calendarDayKey("2026-03-09T06:59:00Z", la)).toBe("2026-03-08");
    expect(calendarDayKey("2026-03-09T07:00:00Z", la)).toBe("2026-03-09");
    expect(calendarDayKey("2026-11-01T07:00:00Z", la)).toBe("2026-11-01");
    expect(calendarDayKey("2026-11-02T07:59:00Z", la)).toBe("2026-11-01");
    expect(calendarDayKey("2026-11-02T08:00:00Z", la)).toBe("2026-11-02");
    expect(dayTotalKey("2026-03-08T08:00:00Z", la)).toBe("2026-03-08");
    expect(dayTotalKey("2026-11-01T07:00:00Z", la)).toBe("2026-11-01");
  });

  test("clock times and dates are written in the zone, not in the server's own", () => {
    const wake = "2026-12-23T03:57:00Z";
    expect(localTime(wake, HOME.istanbul)).toBe("06:57");
    expect(localTime(wake, HOME.kolkata)).toBe("09:27");
    expect(localTime(wake, HOME.losAngeles)).toBe("19:57");
    expect(localClockMinutes(wake, HOME.kolkata)).toBe(9 * 60 + 27);
    expect(localTime("2026-12-22T21:05:00Z", HOME.istanbul)).toBe("00:05");
    expect(localDate(wake, HOME.istanbul)).toBe("Dec 23, 2026");
    expect(localDate(wake, HOME.losAngeles)).toBe("Dec 22, 2026");
    expect(localDateTime(wake, HOME.losAngeles)).toBe("Dec 22, 2026, 19:57");
    expect(localDate("not a date", HOME.istanbul)).toBe("not a date");
  });

  test("a day total keeps the phone's date; every other reading follows the hour the day starts", () => {
    const early = zone("Europe/Istanbul", 240);
    const midnight = "2026-12-22T21:00:00Z"; // 00:00 on the 23rd at home
    expect(readingDayKey({ t: midnight, aggregation_scope: "owner_all_source_day_total" }, early)).toBe("2026-12-23");
    expect(readingDayKey({ t: midnight, aggregation_scope: "interval_component" }, early)).toBe("2026-12-22");
    expect(readingDayKey({ t: midnight, aggregation_scope: null }, early)).toBe("2026-12-22");
    expect(readingDayKey({ t: midnight }, HOME.istanbul)).toBe("2026-12-23");
    expect(readingDateLabel({ t: midnight, aggregation_scope: "owner_all_source_day_total" }, early)).toBe("Dec 23");
    expect(readingDateLabel({ t: "2026-12-23T06:00:00Z" }, HOME.losAngeles)).toBe("Dec 22");
  });

  test("a calendar date begins at the home midnight, also around a clock change", () => {
    const start = (day: string, home: typeof HOME.istanbul) => new Date(localMidnightMs(day, home)).toISOString();
    expect(start("2026-12-23", HOME.istanbul)).toBe("2026-12-22T21:00:00.000Z");
    expect(start("2026-12-23", HOME.kolkata)).toBe("2026-12-22T18:30:00.000Z");
    expect(start("2026-12-23", HOME.losAngeles)).toBe("2026-12-23T08:00:00.000Z");
    expect(start("2026-03-08", HOME.losAngeles)).toBe("2026-03-08T08:00:00.000Z");
    expect(start("2026-03-09", HOME.losAngeles)).toBe("2026-03-09T07:00:00.000Z");
    expect(start("2026-11-01", HOME.losAngeles)).toBe("2026-11-01T07:00:00.000Z");
    expect(start("2026-11-02", HOME.losAngeles)).toBe("2026-11-02T08:00:00.000Z");
  });

  test("the year turns at the home midnight", () => {
    const now = new Date("2026-12-31T21:30:00Z"); // 00:30 on 1 January in Istanbul
    expect(yearAtHome(HOME.istanbul, now)).toBe(2027);
    expect(yearAtHome(HOME.kolkata, now)).toBe(2027);
    expect(yearAtHome(HOME.losAngeles, now)).toBe(2026);
  });

  test("a zone the web cannot read is recognised", () => {
    expect(isReadableZone("Asia/Kolkata")).toBe(true);
    expect(isReadableZone("Asia/Calcutta")).toBe(true);
    expect(isReadableZone("Mars/Olympus")).toBe(false);
  });
});
