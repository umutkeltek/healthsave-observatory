import { english } from "./pageText";
import type { AnalyticalTimeSettings, SeriesPoint } from "./api";

export type AnalyticalTimeBasis = Pick<AnalyticalTimeSettings, "time_zone" | "day_boundary_minutes">;

export const UTC_TIME_BASIS: AnalyticalTimeBasis = {
  time_zone: "UTC",
  day_boundary_minutes: 0,
};

// One value a day, stamped by a watch at the midnight its day begins with. It
// keeps the calendar date, whatever hour the person's day starts. Same rule as
// CALENDAR_DAY_METRICS in packages/py/contracts/analytical_time.py.
const CALENDAR_DAY_METRICS: ReadonlySet<string> = new Set(["vital.resting_heart_rate", "vital.walking_heart_rate_average"]);

export function metricBasis(metricId: string, basis: AnalyticalTimeBasis): AnalyticalTimeBasis {
  return CALENDAR_DAY_METRICS.has(metricId) ? { ...basis, day_boundary_minutes: 0 } : basis;
}

// The server knows a few zone names that the web cannot read.
export function isReadableZone(timeZone: string): boolean {
  try {
    new Intl.DateTimeFormat("en", { timeZone });
    return true;
  } catch {
    return false;
  }
}

type LocalParts = { year: number; month: number; day: number; hour: number; minute: number };

// Building an Intl formatter costs far more than using one, and a page groups
// thousands of readings. Zones and formats in use are few, so none is dropped.
const formatters = new Map<string, Intl.DateTimeFormat>();

function formatter(locale: string, options: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
  const key = `${locale}|${JSON.stringify(options)}`;
  let found = formatters.get(key);
  if (!found) {
    found = new Intl.DateTimeFormat(locale, options);
    formatters.set(key, found);
  }
  return found;
}

function partsAt(iso: string, timeZone: string): LocalParts | null {
  const instant = new Date(iso);
  if (!Number.isFinite(instant.getTime())) return null;
  const parts = formatter("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(instant);
  const number = (type: Intl.DateTimeFormatPartTypes) => Number(parts.find((part) => part.type === type)?.value);
  return { year: number("year"), month: number("month"), day: number("day"), hour: number("hour"), minute: number("minute") };
}

export function analyticalDayKey(iso: string, basis: AnalyticalTimeBasis): string | null {
  const local = partsAt(iso, basis.time_zone);
  if (!local) return null;
  const civil = new Date(Date.UTC(local.year, local.month - 1, local.day));
  if (local.hour * 60 + local.minute < basis.day_boundary_minutes) civil.setUTCDate(civil.getUTCDate() - 1);
  return civil.toISOString().slice(0, 10);
}

// The calendar date on the wall at home, whatever hour the person's day starts.
export function calendarDayKey(iso: string, basis: AnalyticalTimeBasis): string | null {
  return analyticalDayKey(iso, { time_zone: basis.time_zone, day_boundary_minutes: 0 });
}

const HALF_DAY_MS = 12 * 3_600_000;

// The date of a whole-day total. The phone stamps it with its own midnight, so
// it is read at noon: that names the right day also when the clocks changed,
// or when the phone was a few zones away. The hour the day starts plays no
// part, because the phone counted from midnight. Same rule as day_total_day
// in packages/py/contracts/analytical_time.py.
export function dayTotalKey(iso: string, basis: AnalyticalTimeBasis): string | null {
  const midnight = Date.parse(iso);
  if (!Number.isFinite(midnight)) return null;
  return calendarDayKey(new Date(midnight + HALF_DAY_MS).toISOString(), basis);
}

type DatedPoint = Pick<SeriesPoint, "t" | "aggregation_scope">;

export function isDayTotal(point: DatedPoint): boolean {
  return Boolean(point.aggregation_scope) && point.aggregation_scope !== "interval_component";
}

// The day a reading belongs to in the person's own count of days.
export function readingDayKey(point: DatedPoint, basis: AnalyticalTimeBasis): string | null {
  return isDayTotal(point) ? dayTotalKey(point.t, basis) : analyticalDayKey(point.t, basis);
}

// The moment a calendar date begins at home.
export function localMidnightMs(day: string, basis: AnalyticalTimeBasis): number {
  const wall = Date.parse(`${day}T00:00:00Z`);
  const offsetAt = (ms: number) => {
    const local = partsAt(new Date(ms).toISOString(), basis.time_zone);
    return local ? Date.UTC(local.year, local.month - 1, local.day, local.hour, local.minute) - ms : 0;
  };
  // Asked twice: the first answer can sit on the other side of a clock change.
  return wall - offsetAt(wall - offsetAt(wall));
}

export function yearAtHome(basis: AnalyticalTimeBasis, now: Date = new Date()): number {
  return Number(analyticalDayKey(now.toISOString(), basis)!.slice(0, 4));
}

export function localHour(iso: string, basis: AnalyticalTimeBasis): number | null {
  return partsAt(iso, basis.time_zone)?.hour ?? null;
}

// Minutes since midnight on the clock at home.
export function localClockMinutes(iso: string, basis: AnalyticalTimeBasis): number | null {
  const local = partsAt(iso, basis.time_zone);
  return local ? local.hour * 60 + local.minute : null;
}

// A moment as the person's own calendar and clock show it. An unreadable
// moment is returned as it came.
function localText(iso: string, basis: AnalyticalTimeBasis, locale: string, options: Intl.DateTimeFormatOptions): string {
  const instant = new Date(iso);
  if (!Number.isFinite(instant.getTime())) return iso;
  return formatter(locale, { ...options, timeZone: basis.time_zone }).format(instant);
}

export function localDate(
  iso: string,
  basis: AnalyticalTimeBasis,
  tr = english,
  options: Intl.DateTimeFormatOptions = { month: "short", day: "numeric", year: "numeric" },
): string {
  return localText(iso, basis, tr.locale, options);
}

// The date a reading carries on a chart: a day total its own day, every other
// reading the date on the wall when it was taken.
export function readingDateLabel(
  point: DatedPoint,
  basis: AnalyticalTimeBasis,
  tr = english,
  options: Intl.DateTimeFormatOptions = { month: "short", day: "numeric" },
): string {
  const day = isDayTotal(point) ? dayTotalKey(point.t, basis) : null;
  return day ? localText(`${day}T00:00:00Z`, UTC_TIME_BASIS, tr.locale, options) : localText(point.t, basis, tr.locale, options);
}

export function localTime(iso: string, basis: AnalyticalTimeBasis, tr = english): string {
  return localText(iso, basis, tr.locale, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
}

export function localDateTime(iso: string, basis: AnalyticalTimeBasis, tr = english): string {
  if (!Number.isFinite(Date.parse(iso))) return iso;
  return `${localDate(iso, basis, tr)}, ${localTime(iso, basis, tr)}`;
}

export function analyticalWeekKey(dayKey: string): string {
  const day = new Date(`${dayKey}T00:00:00Z`);
  const mondayOffset = (day.getUTCDay() + 6) % 7;
  day.setUTCDate(day.getUTCDate() - mondayOffset);
  return day.toISOString().slice(0, 10);
}

export function analyticalDayOfWeek(dayKey: string): number {
  return (new Date(`${dayKey}T00:00:00Z`).getUTCDay() + 6) % 7;
}

export function currentAnalyticalDayOfWeek(
  basis: AnalyticalTimeBasis,
  now: Date = new Date(),
): number | null {
  const day = analyticalDayKey(now.toISOString(), basis);
  return day ? analyticalDayOfWeek(day) : null;
}

export function timeBasisLabel(basis: AnalyticalTimeBasis, tr = english): string {
  const hours = Math.floor(basis.day_boundary_minutes / 60);
  const minutes = basis.day_boundary_minutes % 60;
  return tr("{0} · day starts {1}:{2}", basis.time_zone, String(hours).padStart(2, "0"), String(minutes).padStart(2, "0"));
}
