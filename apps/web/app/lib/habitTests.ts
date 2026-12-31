// The words and numbers of a habit test (server/api/v2_habit_tests.py). The
// components only place them. The person's own words are always in quotes, so
// that a sentence reads well whatever they wrote.

import type { HabitSide, HabitTest } from "./api";
import { lowerFirst, metricTitle } from "./findingPresentation";
import { joinUnit } from "./format";
import { english } from "./pageText";
import { durationLabel } from "./sleep";

type Outcome = { unit: string; decimals: number; time?: boolean };

// The results a test can measure (RESULTS in packages/py/analysis/habit_tests.py).
const OUTCOMES: Record<string, Outcome> = {
  "vital.resting_heart_rate": { unit: "bpm", decimals: 1 },
  "vital.hrv_sdnn": { unit: "ms", decimals: 1 },
  "vital.hrv_rmssd": { unit: "ms", decimals: 1 },
  "sleep.duration": { unit: "minutes", decimals: 0, time: true },
  "vital.respiratory_rate": { unit: "breaths/min", decimals: 1 },
  "vital.walking_heart_rate_average": { unit: "bpm", decimals: 1 },
  "activity.steps": { unit: "steps", decimals: 0 },
  "activity.active_energy": { unit: "kcal", decimals: 0 },
  "activity.exercise_minutes": { unit: "minutes", decimals: 0, time: true },
};

export const OWN_HABIT = "habit.own"; // the lever_metric_id of a habit test in the list of experiments
export const FEWEST_DAYS_PER_SIDE = 6; // the rule in packages/py/analysis/statistical/habit_test.py
export const MAX_HABIT_LENGTH = 120;
export const MAX_LABEL_LENGTH = 160;
const DAYS_ON_TODAY_AFTER_ANSWER = 7;
const DAY_MS = 86_400_000;

export function canMeasure(metricId: string | null | undefined): metricId is string {
  return Boolean(metricId) && Object.hasOwn(OUTCOMES, metricId!);
}

// The form with the result filled in, or null when a test cannot measure it.
export function habitTestHref(outcome: string | null | undefined): string | null {
  return canMeasure(outcome) ? `/experiments/new?result=${encodeURIComponent(outcome)}` : null;
}

export function outcomeName(metricId: string, tr = english): string {
  return tr.label(metricTitle(metricId));
}

function inSentence(metricId: string, tr: typeof english): string {
  return lowerFirst(outcomeName(metricId, tr));
}

/** "2 bpm", "1,250 steps". */
export function amount(metricId: string, value: number, tr = english): string {
  const { unit, decimals } = OUTCOMES[metricId] ?? { unit: "", decimals: 1 };
  return joinUnit(value.toLocaleString(tr.locale, { maximumFractionDigits: decimals }), unit, tr);
}

/** "3.2 bpm", "1,900 steps": two digits, because it is an estimate. */
export function roughAmount(metricId: string, value: number, tr = english): string {
  return joinUnit(value.toLocaleString(tr.locale, { maximumSignificantDigits: 2 }), OUTCOMES[metricId]?.unit, tr);
}

export function averageLabel(metricId: string, value: number, tr = english): string {
  return metricId === "sleep.duration" ? durationLabel(value, tr) : amount(metricId, value, tr);
}

// ── Dates (calendar days as the server names them) ──

function civil(day: string): Date {
  return new Date(`${day}T00:00:00Z`);
}

function daysBetween(from: string, to: string): number {
  return Math.round((civil(to).getTime() - civil(from).getTime()) / DAY_MS);
}

export function weekday(day: string, tr = english): string {
  return new Intl.DateTimeFormat(tr.locale, { weekday: "long", timeZone: "UTC" }).format(civil(day));
}

export function dayName(day: string, tr = english): string {
  return new Intl.DateTimeFormat(tr.locale, { day: "numeric", month: "long", timeZone: "UTC" }).format(civil(day));
}

export function daysName(first: string, last: string, tr = english): string {
  return new Intl.DateTimeFormat(tr.locale, { day: "numeric", month: "short", timeZone: "UTC" }).formatRange(
    civil(first),
    civil(last),
  );
}

// ── The two sides ──

/** A first proposal for the words of both sides; the person can change them. */
export function sideLabels(habit: string, tr = english): { with: string; without: string } {
  const words = habit.trim().replace(/[.\s]+$/, "");
  if (!words) return { with: "", without: "" };
  const left = (tr.pt ? /^(?:sem|nada de)\s+(.+)$/i : /^(?:no|without)\s+(.+)$/i).exec(words);
  return { with: words, without: left ? tr("{0} as usual", left[1]) : tr("without {0}", lowerFirst(words)) };
}

export function sideLabel(test: HabitTest, side: HabitSide): string {
  return side === "with" ? test.label_with : test.label_without;
}

export type TestDay = { day: string; side: HabitSide | null; missed: boolean };

/** All days of the test; `side` is null while the day has not come. */
export function testDays(test: HabitTest): TestDay[] {
  const missed = new Set(test.missed_days);
  return Array.from({ length: test.total_days }, (_, index) => {
    const day = new Date(civil(test.start_date).getTime() + index * DAY_MS).toISOString().slice(0, 10);
    const side = day <= test.day ? test.sides.find((part) => part.first <= day && day <= part.last)?.side : null;
    return { day, side: side ?? null, missed: missed.has(day) };
  });
}

// ── Today ──

/** What the person does today, or null when there is nothing to say. */
export function todayLine(test: HabitTest, tr = english): string | null {
  if (test.status === "finished") {
    const recent = test.finished_on && daysBetween(test.finished_on, test.day) <= DAYS_ON_TODAY_AFTER_ANSWER;
    return recent ? tr("Your test is over and has an answer.") : null;
  }
  if (test.status !== "running") return null;
  if (test.today) {
    const label = sideLabel(test, test.today.side);
    if (test.day === test.last_day) return tr("Your test: today “{0}”. This is the last day of the test.", label);
    return test.today.until === test.day
      ? tr("Your test: today “{0}”. Tomorrow it changes.", label)
      : tr("Your test: today “{0}”, until {1}.", label, weekday(test.today.until, tr));
  }
  if (test.day_number > test.total_days) {
    return tr("The {0} days of your test are over. The answer comes within 2 days, when the data of the last day is here.", test.total_days);
  }
  return daysBetween(test.day, test.start_date) === 1
    ? tr("Your test starts tomorrow. This line will then say what to do.")
    : tr("Your test starts on {0}. This line will then say what to do.", weekday(test.start_date, tr));
}

// ── The answer ──

export function answerTitle(test: HabitTest, tr = english): string {
  if (test.answer === "changed") return tr("It changed");
  return test.answer === "no_clear_difference" ? tr("No clear difference") : tr("Not enough days");
}

function chance(oneIn: number, tr: typeof english): string {
  return oneIn > 1000
    ? tr("Chance alone would give a difference this large less than 1 time in 1,000.")
    : tr("Chance alone would give a difference this large about 1 time in {0}.", oneIn);
}

function changed(test: HabitTest, difference: number, tr: typeof english): string {
  const words = [
    test.label_with,
    inSentence(test.outcome_metric_id, tr),
    amount(test.outcome_metric_id, Math.abs(difference), tr),
    test.label_without,
  ];
  if (OUTCOMES[test.outcome_metric_id]?.time) {
    return difference > 0
      ? tr("On days with “{0}” your {1} was {2} longer than on days with “{3}”.", ...words)
      : tr("On days with “{0}” your {1} was {2} shorter than on days with “{3}”.", ...words);
  }
  return difference > 0
    ? tr("On days with “{0}” your {1} was {2} higher than on days with “{3}”.", ...words)
    : tr("On days with “{0}” your {1} was {2} lower than on days with “{3}”.", ...words);
}

/** The difference of the two averages as the page shows them, so that both agree. */
function shownDifference(test: HabitTest, difference: number): number {
  const { mean_with: on, mean_without: off } = test.result ?? {};
  if (on == null || off == null) return difference;
  const decimals = OUTCOMES[test.outcome_metric_id]?.decimals ?? 0;
  const shown = Number((Number(on.toFixed(decimals)) - Number(off.toFixed(decimals))).toFixed(decimals));
  return Math.sign(shown) === Math.sign(difference) ? shown : difference;
}

/** The answer in sentences, one paragraph each. */
export function answerText(test: HabitTest, tr = english): string[] {
  const { answer, result, outcome_metric_id: metric } = test;
  if (!answer || !result) return [];
  if (answer === "changed" && result.difference !== null) {
    return [`${changed(test, shownDifference(test, result.difference), tr)} ${result.one_in === null ? "" : chance(result.one_in, tr)}`.trim()];
  }
  if (answer === "no_clear_difference") {
    const same = tr("The difference in your {0} between days with “{1}” and days with “{2}” is small enough to be chance.", inSentence(metric, tr), test.label_with, test.label_without);
    if (result.detectable === null) return [same];
    return [
      same,
      tr("The test could have shown a difference of about {0} or more. A smaller one can still be there.", roughAmount(metric, result.detectable, tr)),
    ];
  }
  return [
    tr("Too few days had a value for {0}: {1} with the habit and {2} without. A fair answer needs at least {3} on each side.", inSentence(metric, tr), result.days_with, result.days_without, FEWEST_DAYS_PER_SIDE),
    /^activity\./.test(metric)
      ? tr("Start the test again and wear your watch or band every day.")
      : tr("Start the test again and wear your watch or band every day, also at night."),
  ];
}

/** Days marked as not managed stay in the count; this says so. */
export function missedText(days: number, tr = english): string | null {
  if (days === 0) return null;
  return days === 1
    ? tr("You marked 1 day as not managed. It is counted like the others.")
    : tr("You marked {0} days as not managed. They are counted like the others.", days);
}

/** Sides on which counted days had no value, with "2 of 3 days". */
export function lackingSides(test: HabitTest): NonNullable<HabitTest["result"]>["stretches"] {
  return (test.result?.stretches ?? []).filter((part) => part.with_value < part.possible);
}
