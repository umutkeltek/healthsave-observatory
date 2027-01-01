import { calendarDays } from "../components/chart/dayScrub";
import { quantile } from "../components/chart/scale";
import { calendarDayKey, UTC_TIME_BASIS, type AnalyticalTimeBasis } from "./analyticalTime";
import type { LabResult, Moment } from "./api";

export type Aim = "observe" | "higher" | "lower";
export type Experience = "better" | "same" | "worse" | null;
export type Anchor = { day: string; title: string | null; end?: string };
export type Track = {
  key: string;
  id: string;
  name: string;
  source: string;
  scope: string;
  rollup: string;
  unit: string;
  boundary: number;
  values: Record<string, number>;
  // A derived session must not hide an unsupported input scope.
  unknownStageScope?: boolean;
};

export const WEEK = 7;
export const MIN_DAYS = 4;

// Date arithmetic on labels, never on elapsed hours in a local time zone.
export function shiftDay(day: string, count: number): string {
  const date = new Date(day + "T00:00:00Z");
  date.setUTCDate(date.getUTCDate() + count);
  return date.toISOString().slice(0, 10);
}

export function replayDates(day: string, end = day): string[] {
  const span = (Date.parse(end) - Date.parse(day)) / 86_400_000;
  return calendarDays(shiftDay(end, WEEK), 2 * WEEK + 1 + span);
}

export function replayAnchors(
  moments: (Pick<Moment, "title" | "start_at"> & Partial<Pick<Moment, "end_at">>)[],
  specimens: Pick<LabResult, "specimen_at" | "date_only">[],
  basis: AnalyticalTimeBasis,
): Anchor[] {
  const anchors: Anchor[] = [];
  for (const moment of moments) {
    const day = calendarDayKey(moment.start_at, basis);
    const end = moment.end_at && calendarDayKey(moment.end_at, basis);
    if (day) anchors.push({ day, title: moment.title, ...(end && end>day ? { end } : {}) });
  }
  const draws = new Set(specimens.map(s => calendarDayKey(s.specimen_at, s.date_only ? UTC_TIME_BASIS : basis)));
  for (const day of draws) if (day) anchors.push({ day, title: null });
  return anchors.sort((a, b) => b.day.localeCompare(a.day));
}

function summarize(values: (number | null)[]) {
  const sorted = values.filter((v): v is number => v !== null && Number.isFinite(v)).sort((a, b) => a - b);
  return { days: sorted.length, median: sorted.length >= MIN_DAYS ? quantile(sorted, 0.5) : null };
}

export function compareWeek(values: (number | null)[]) {
  const before = summarize(values.slice(0, WEEK));
  const after = summarize(values.slice(-WEEK));
  const change = before.median !== null && after.median !== null ? after.median - before.median : null;
  return { before, after, change };
}

const totalScopes = new Set([
  "device_day_total", "provider_account_day_total", "provider_reconciled_day_total",
  "owner_all_source_day_total",
]);
const dailyRollups = new Set(["sum", "mean", "latest", "min", "max", "count"]);

export function dayAssignment(t: Track) {
  if (!Number.isInteger(t.boundary) || t.boundary < 0 || t.boundary > 720) return "unknown";
  if (t.scope === "sleep.stage" && t.id === "sleep.duration" && t.unit === "min" &&
      t.rollup === "longest_session_by_wake_day" && t.boundary === 0) return "wake_date";
  if (t.scope === "interval_component" && dailyRollups.has(t.rollup)) return "reading_start";
  if (t.rollup === "day_total" && totalScopes.has(t.scope) && t.boundary === 0) return "reported_day";
  if (t.rollup === "phone_day_total" && t.boundary === 0 &&
      (t.scope === "interval_component" || totalScopes.has(t.scope))) return "phone_day";
  return "unknown";
}

type Gap = { day: string; left: number; right: number; difference: number };

// Count equal readings as overlap. A zero is a reading, a missing date is not.
function assessPair(track: Track, other: Track, dates: string[]) {
  const assignment = dayAssignment(track);
  const compatible = track.key !== other.key && !!track.id && track.id === other.id &&
    !!track.unit && track.unit === other.unit && track.scope === other.scope &&
    track.rollup === other.rollup && track.boundary === other.boundary &&
    !track.unknownStageScope && !other.unknownStageScope &&
    assignment !== "unknown" && assignment === dayAssignment(other);
  let shared = 0;
  let gap: Gap | null = null;
  if (compatible) {
    for (const day of dates) {
      const left = track.values[day];
      const right = other.values[day];
      if (!Number.isFinite(left) || !Number.isFinite(right)) continue;
      shared++;
      if (left === right) continue;
      const difference = Math.abs(left - right);
      if (!gap || difference > gap.difference) gap = { day, left, right, difference };
    }
  }
  return { other, compatible, shared, gap };
}

// Questions check one day at a time. A smaller difference can cross a target.
export function largestGap(track: Track, other: Track, dates: string[]) {
  return assessPair(track, other, dates).gap;
}

function compareSources(track: Track, alternatives: Track[], past: string[]) {
  const seen = new Set([track.key]);
  return alternatives.flatMap(other => {
    if (other.id !== track.id || seen.has(other.key) ||
        !past.some(day => Number.isFinite(other.values[day]))) return [];
    seen.add(other.key);
    return [assessPair(track, other, past)];
  });
}

// Whitelist the fields. A device name or a moment title can contain a person's
// name. Only the opaque source key is safe to reuse across replays.
export function replayReport(
  dates: string[], tracks: Track[], aim: Aim | null, experience: Experience,
  zone: string, today: string, sample: boolean, alternatives: Track[] = [],
) {
  // Source comparisons include the event span. Only the two medians exclude it.
  const past = dates.filter(day => day < today);
  const pairs = tracks.map(track => compareSources(track, alternatives, past));
  const file = {
    schema: dates.length === WEEK*2+1 ? "healthsave.replay.v1" : "healthsave.replay.v2",
    ...(dates.length > WEEK*2+1 ? { event_end: dates.at(-WEEK-1), exclude_event_span: true } : {}), sample, time_zone: zone, dates,
    event_day: dates[WEEK], calendar_cutoff: dates.at(-1)! < today ? dates.at(-1)! : shiftDay(today, -1),
    focus: tracks[0].id, aim, experience,
    method: { days_per_side: WEEK, exclude_event_day: true, minimum_days_per_side: MIN_DAYS,
      statistic: "median", change: "after_minus_before", missing: null, complete_days_verified: false, causal_inference: false,
      gap_policy: "exact_metric_unit_scope_rollup_day_basis",
      gap_date_window: "displayed_dates_before_today_including_event_span",
    },
    signals: tracks.map((track, index) => {
      const peers = pairs[index];
      const compatible = peers.filter(p => p.compatible);
      const values = dates.map(d => d < today && Number.isFinite(track.values[d]) ? track.values[d] : null);
      const comparison = compareWeek(values);
      const pending = dates.at(-1)! >= today;
      return {
        source_key: track.key, metric: track.id, unit: track.unit, rollup: track.rollup,
        scope: track.scope, day_start_minutes: track.boundary, values,
        day_assignment: dayAssignment(track),
        source_comparison: {
          compatible_alternatives: compatible.length,
          overlapping_alternatives: compatible.filter(p => p.shared > 0).length,
          incompatible_alternatives: peers.length - compatible.length,
        },
        disagreements: compatible.flatMap(({ other, shared, gap }) => gap ? [{
          day: gap.day, selected_value: gap.left, other_value: gap.right, other_source_key: other.key,
          other_scope: other.scope, other_rollup: other.rollup, other_day_start_minutes: other.boundary,
          other_day_assignment: dayAssignment(other), shared_dates: shared,
        }] : []),
        last_reading_day: dates.filter((_, i) => values[i] !== null).at(-1) ?? null,
        before: comparison.before,
        after: pending ? { ...comparison.after, median: null } : comparison.after,
        change: pending ? null : comparison.change,
        status: pending ? "in_progress" : comparison.change === null ? "sparse" : "descriptive",
      };
    }),
  };
  // Only file may be serialized. The pairs retain local source labels for the UI.
  return { file, pairs };
}

export function replayFile(...args: Parameters<typeof replayReport>) {
  return replayReport(...args).file;
}

// Each focus and each stream choice survives reordering on a live refresh.
export function preferredTracks(tracks: Track[]): Track[][] {
  const groups = new Map<string, Track[]>();
  for (const track of tracks) {
    const group = groups.get(track.id) ?? [];
    group.push(track);
    groups.set(track.id, group);
  }
  const total = (t: Track) => Number(t.rollup === "day_total" || t.rollup === "phone_day_total");
  return [...groups.values()].map(group => group.sort((a, b) =>
    total(b) - total(a) || Object.keys(b.values).length - Object.keys(a.values).length || a.key.localeCompare(b.key)));
}

// Flights, appointments and draws can start on the same day. A later
// record can extend the excluded interval, never shorten it.
export function eventEnd(anchors: Anchor[], day: string) {
  return anchors.reduce((end, a) => a.day === day && a.end && a.end > end ? a.end : end, day);
}
