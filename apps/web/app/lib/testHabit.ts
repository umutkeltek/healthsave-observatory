import type { HabitTest, HabitTestResult } from "./api";

// A made-up test for the unit tests: 1 December 2026 to 1 January 2027, on its ninth day.
export function habitTest(fields: Partial<HabitTest> = {}): HabitTest {
  return {
    id: "11111111-1111-4111-8111-111111111111",
    habit: "no coffee after 14:00",
    label_with: "no coffee after 14:00",
    label_without: "coffee after 14:00 as usual",
    outcome_metric_id: "vital.resting_heart_rate",
    status: "running",
    start_date: "2026-12-01",
    last_day: "2027-01-01",
    total_days: 32,
    could_find: 2.6,
    day: "2026-12-09",
    day_number: 9,
    today: { side: "with", until: "2026-12-10", changes_today: false, missed: false },
    sides: [
      { side: "with", first: "2026-12-01", last: "2026-12-04" },
      { side: "without", first: "2026-12-05", last: "2026-12-06" },
      { side: "with", first: "2026-12-07", last: "2026-12-10" },
    ],
    counted_with: 5,
    counted_without: 1,
    missed_days: [],
    finished_on: null,
    answer: null,
    result: null,
    ...fields,
  };
}

export function finishedTest(fields: Partial<HabitTest> = {}, result: Partial<HabitTestResult> = {}): HabitTest {
  return habitTest({
    status: "finished",
    day: "2027-01-03",
    day_number: 33,
    today: null,
    finished_on: "2027-01-03",
    answer: "changed",
    result: {
      days_with: 12,
      days_without: 12,
      mean_with: 56.1,
      mean_without: 58.1,
      difference: -2.04,
      one_in: 35,
      detectable: 1.9,
      days_missed: 0,
      stretches: [],
      ...result,
    },
    ...fields,
  });
}
