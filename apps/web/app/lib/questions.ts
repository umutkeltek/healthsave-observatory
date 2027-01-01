import { calendarDays } from "../components/chart/dayScrub";
import { MIN_DAYS, WEEK, largestGap, shiftDay, type Aim, type Experience, type Track } from "./replay";

// A rule belongs to one measurement stream. Two watches with the same name
// are not interchangeable. Only the opaque identity goes into the journal.
export type Rule = {
  source: string;
  metric: string;
  unit: string;
  boundary: number;
  min: number | null;
  max: number | null;
};
export type CheckIn = { day: string; feeling: Experience; note: string };
export type Question = {
  title: string;
  rules: Rule[];
  start: string;
  review: string;
  zone: string;
  expected: number | null;
  recorded: string;
  reference: string | null;
  eventDay?: string;
};
export type FirstReview = {
  date: string;
  hits: string[];
  unknown: string[];
  verdict: "observed" | "matched" | "missed" | "inconclusive";
};
export type Entry = {
  id: string;
  question: Question;
  checkIn: CheckIn | null;
  experience?: Experience;
  firstReview?: FirstReview;
};

export function validDay(day: unknown): day is string {
  return (
    typeof day === "string" &&
    /^[1-9]\d{3}-\d{2}-\d{2}$/.test(day) &&
    Number.isFinite(Date.parse(day)) &&
    shiftDay(day, 0) === day
  );
}

export function readCheckIn(value: unknown): CheckIn | null {
  if (!value || typeof value !== "object") return null;
  const { day, feeling, note } = value as CheckIn;
  if (
    !validDay(day) ||
    ![null, "better", "same", "worse"].includes(feeling) ||
    typeof note !== "string" ||
    note.length > 2000 ||
    (!feeling && !note.trim())
  )
    return null;
  return { day, feeling, note };
}

export function parsePhoneFile(text: string, today: string) {
  const raw = JSON.parse(text);
  const row = readCheckIn(raw);
  if (raw?.schema !== "healthsave.checkin.v1" || !row || row.day > today) throw new Error("Invalid check-in");
  return row;
}

const number = (x: unknown) => typeof x === "number" && Number.isFinite(x);
export function validRule(rule: Rule) {
  return (
    !!rule &&
    typeof rule.source === "string" &&
    typeof rule.metric === "string" &&
    typeof rule.unit === "string" &&
    number(rule.boundary) &&
    (rule.min !== null || rule.max !== null) &&
    [rule.min, rule.max].every((n) => n === null || (number(n) && n >= 0)) &&
    (rule.min === null || rule.max === null || rule.min <= rule.max)
  );
}

export function validQuestion(q: Question): boolean {
  return (
    !!q &&
    validDay(q.start) &&
    validDay(q.review) &&
    validDay(q.recorded) &&
    q.review >= shiftDay(q.start, WEEK) &&
    typeof q.title === "string" &&
    q.title.length <= 200 &&
    typeof q.zone === "string" &&
    (q.eventDay === undefined || validDay(q.eventDay)) &&
    (q.reference === null || validDay(q.reference)) &&
    Array.isArray(q.rules) &&
    q.rules.length >= 1 &&
    q.rules.length <= 2 &&
    q.rules.every(validRule) &&
    new Set(q.rules.map((r) => r.metric)).size === q.rules.length &&
    (q.expected === null ||
      (Number.isInteger(q.expected) && q.expected >= 0 && q.expected <= WEEK && q.start > q.recorded))
  );
}

function validReview(q: Question, review: FirstReview) {
  if (
    !review ||
    !validDay(review.date) ||
    review.date < q.review ||
    !Array.isArray(review.hits) ||
    !Array.isArray(review.unknown)
  )
    return false;
  const days = daysFor(q.start);
  const entries = [...review.hits, ...review.unknown];
  return (
    entries.every((d) => days.includes(d)) &&
    new Set(entries).size === entries.length &&
    ["observed", "matched", "missed", "inconclusive"].includes(review.verdict)
  );
}

export function parseEntry(text: string): Entry {
  const item: Entry = JSON.parse(text);
  if (
    !item ||
    typeof item.id !== "string" ||
    !validQuestion(item.question) ||
    (item.firstReview !== undefined && !validReview(item.question, item.firstReview)) ||
    (item.experience != null && !["better", "same", "worse"].includes(item.experience)) ||
    (item.checkIn !== null && !readCheckIn(item.checkIn))
  )
    throw new Error("Invalid saved question");
  return item;
}

export function target(track: Track, min: number | null, max: number | null): Rule {
  return { source: track.key, unit: track.unit, metric: track.id, boundary: track.boundary, min, max };
}

export function matches(t: Track, r: Rule) {
  return t.id === r.metric && r.source === t.key && t.unit === r.unit && t.boundary === r.boundary;
}

export function referenceRange(track: Track, end: string) {
  const values = calendarDays(end, WEEK)
    .map((d) => track.values[d])
    .filter(Number.isFinite);
  return values.length >= MIN_DAYS ? target(track, Math.min(...values), Math.max(...values)) : null;
}

export function initialTarget(track: Track, eventDay: string, aim: Aim) {
  const prior = referenceRange(track, shiftDay(eventDay, -1));
  if (!prior || aim === "observe") return target(track, null, null);
  const middle = Math.round((prior.min! + prior.max!) * 50) / 100;
  return aim === "lower" ? target(track, null, middle) : target(track, middle, null);
}

export function daysFor(start: string) {
  return calendarDays(shiftDay(start, WEEK - 1), WEEK);
}

function within(value: number, rule: Rule) {
  return (rule.min === null || value >= rule.min) && (rule.max === null || value <= rule.max);
}

export function evaluate(q: Question, tracks: Track[], today: string, zone: string, earliest?: string) {
  const selected = q.rules.map((rule) => tracks.find((t) => matches(t, rule)));
  const unavailable = zone !== q.zone || selected.some((t) => !t);
  const dates = daysFor(q.start);
  const rows = dates.map((day) => {
    const values = selected.map((t) =>
      !t || day >= today || zone !== q.zone ? null : (t.values[day] ?? null),
    );
    const pass = values.map((v, i) => (v === null ? null : within(v, q.rules[i])));
    return { day, values, pass, met: pass.includes(null) ? null : pass.every(Boolean) };
  });
  const hits = rows.filter((row) => row.met === true).map((row) => row.day);
  const unknown = rows.filter((row) => row.met === null).map((row) => row.day);
  const gaps = selected.flatMap((t, index) =>
    !t || unavailable
      ? []
      : tracks.flatMap((other) => {
          if (other.key === t.key) return [];
          return dates.flatMap((day) => {
            if (day >= today) return [];
            const gap = largestGap(t, other, [day]);
            if (!gap) return [];
            const rule = q.rules[index];
            return [
              {
                index,
                ...gap,
                other_source: other.key,
                changes_target: within(gap.left, rule) !== within(gap.right, rule),
              },
            ];
          });
        }),
  );
  const verdict =
    earliest && q.start < earliest
      ? "outside"
      : unavailable
        ? "unavailable"
        : today < q.review
          ? "pending"
          : unknown.length || gaps.some((gap) => gap.changes_target)
            ? "inconclusive"
            : q.expected === null
              ? "observed"
              : q.expected === hits.length
                ? "matched"
                : "missed";
  return { rows, hits, unknown, gaps, verdict } as const;
}

export type Review = ReturnType<typeof evaluate>;

export function snapshot(result: Review, date: string): FirstReview | undefined {
  const { verdict, hits, unknown } = result;
  if (verdict === "pending" || verdict === "outside" || verdict === "unavailable") return;
  return { date, hits, unknown, verdict };
}

// This file is deliberately separate from the single-signal Replay download.
// Do not serialize the journal, free text, event titles, lab results or hardware labels.
export function evidence(
  q: Question,
  result: Review,
  check: CheckIn | null,
  sample: boolean,
  share = false,
  experience: Experience = null,
) {
  return {
    schema: "healthsave.question.v1",
    sample,
    time_zone: q.zone,
    start: q.start,
    review: q.review,
    recorded: q.recorded,
    expected_days: q.expected,
    targets: q.rules.map(({ metric, unit, source, boundary, min, max }) => ({
      metric,
      unit,
      source,
      boundary,
      min,
      max,
    })),
    check_in_status: !check?.feeling ? "not_recorded" : share ? "included" : "withheld",
    replay_check_in_status: !experience ? "not_recorded" : share ? "included" : "withheld",
    replay_experience: share ? experience : null,
    check_in: share && check?.feeling ? { day: check.day, feeling: check.feeling } : null,
    method: {
      inclusive_bounds: true,
      missing: null,
      require_all: true,
      causal_inference: false,
      complete_days_verified: false,
    },
    ...result,
  };
}

export function returnRun(rows: Review["rows"]) {
  // First consecutive pair, without bridging a missing day.
  return rows.find((row, i) => row.met && rows[i + 1]?.met)?.day ?? null;
}
