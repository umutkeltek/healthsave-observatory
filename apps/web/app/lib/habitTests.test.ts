import { describe, expect, test } from "bun:test";

import {
  amount,
  answerText,
  answerTitle,
  habitTestHref,
  lackingSides,
  missedText,
  roughAmount,
  sideLabels,
  testDays,
  todayLine,
} from "./habitTests";
import { pageText } from "./pageText";
import { finishedTest, habitTest } from "./testHabit";

const pt = pageText("pt-BR");

describe("the line on Today", () => {
  test("names the side in the person's words and until when", () => {
    expect(todayLine(habitTest())).toBe("Your test: today “no coffee after 14:00”, until Thursday.");
  });

  test("says that tomorrow changes, and which day is the last", () => {
    const until = { side: "without", until: "2026-12-09", changes_today: false, missed: false } as const;
    expect(todayLine(habitTest({ today: until }))).toBe("Your test: today “coffee after 14:00 as usual”. Tomorrow it changes.");
    expect(todayLine(habitTest({ day: "2027-01-01", day_number: 32, today: { ...until, until: "2027-01-01" } }))).toBe(
      "Your test: today “coffee after 14:00 as usual”. This is the last day of the test.",
    );
  });

  test("before the start it does not say which side comes", () => {
    expect(todayLine(habitTest({ day: "2026-11-30", day_number: 0, today: null, sides: [] }))).toBe(
      "Your test starts tomorrow. This line will then say what to do.",
    );
  });

  test("after the last day it says when the answer comes, then that it is there for a week", () => {
    expect(todayLine(habitTest({ day: "2027-01-02", day_number: 33, today: null }))).toContain("The answer comes within 2 days");
    const done = finishedTest({ day: "2027-01-10" });
    expect(todayLine(done)).toBe("Your test is over and has an answer.");
    expect(todayLine({ ...done, day: "2027-01-11" })).toBeNull();
    expect(todayLine(habitTest({ status: "stopped", today: null }))).toBeNull();
  });
});

describe("the answer", () => {
  test("a change: how much, in which direction, and how often chance does that", () => {
    const done = finishedTest();
    expect(answerTitle(done)).toBe("It changed");
    expect(answerText(done)).toEqual([
      "On days with “no coffee after 14:00” your resting heart rate was 2 bpm lower than on days with “coffee after 14:00 as usual”. Chance alone would give a difference this large about 1 time in 35.",
    ]);
  });

  test("sleep is longer or shorter, and a very rare chance has no long number", () => {
    const text = answerText(finishedTest({ outcome_metric_id: "sleep.duration" }, { difference: 24.4, one_in: 1897 }))[0];
    expect(text).toContain("your sleep duration was 24 minutes longer than");
    expect(text).toContain("less than 1 time in 1,000");
  });

  test("the difference is the one a reader gets from the two averages on the page", () => {
    const heart = finishedTest({}, { mean_with: 55.2727, mean_without: 60.7273, difference: -5.4545 });
    expect(answerText(heart)[0]).toContain("was 5.4 bpm lower than");
    const sleep = finishedTest({ outcome_metric_id: "sleep.duration" }, { mean_with: 430.4, mean_without: 409.6, difference: 20.8 });
    expect(answerText(sleep)[0]).toContain("was 20 minutes longer than");
  });

  test("two averages that look the same on the page do not hide the difference", () => {
    const close = finishedTest({}, { mean_with: 56.14, mean_without: 56.06, difference: 0.08 });
    expect(answerText(close)[0]).toContain("was 0.1 bpm higher than");
  });

  test("no clear difference: what the test could have shown", () => {
    const same = finishedTest({ answer: "no_clear_difference" }, { difference: -0.6, one_in: 3, detectable: 2.64 });
    expect(answerTitle(same)).toBe("No clear difference");
    expect(answerText(same)[1]).toBe(
      "The test could have shown a difference of about 2.6 bpm or more. A smaller one can still be there.",
    );
    // A difference that chance gives this easily is not a finding to print.
    expect(answerText(same).join(" ")).not.toContain("0.6");
  });

  test("not enough days: how many, which part of the test, and what to do", () => {
    const few = finishedTest(
      { answer: "not_enough_days" },
      {
        days_with: 4,
        days_without: 12,
        difference: null,
        one_in: null,
        detectable: null,
        stretches: [
          { side: "with", first: "2026-12-01", last: "2026-12-04", with_value: 1, possible: 3 },
          { side: "without", first: "2026-12-05", last: "2026-12-06", with_value: 1, possible: 1 },
        ],
      },
    );
    expect(answerText(few)).toEqual([
      "Too few days had a value for resting heart rate: 4 with the habit and 12 without. A fair answer needs at least 6 on each side.",
      "Start the test again and wear your watch or band every day, also at night.",
    ]);
    expect(answerText({ ...few, outcome_metric_id: "activity.steps" })[1]).not.toContain("at night");
    expect(lackingSides(few).map((part) => part.first)).toEqual(["2026-12-01"]);
  });

  test("days not managed are said to be in the count", () => {
    expect(missedText(0)).toBeNull();
    expect(missedText(1)).toBe("You marked 1 day as not managed. It is counted like the others.");
    expect(missedText(3)).toContain("3 days");
  });

  test("Portuguese keeps the numbers in its own form", () => {
    const done = finishedTest({}, { difference: 1.5 });
    expect(answerText(done, pt)[0]).toBe(
      "Nos dias com “no coffee after 14:00”, sua média de frequência cardíaca em repouso foi 1,5 bpm mais alta do que nos dias com “coffee after 14:00 as usual”. Só o acaso daria uma diferença desse tamanho cerca de 1 vez em 35.",
    );
  });
});

describe("the words of both sides", () => {
  test("a habit of leaving something out has its opposite as usual", () => {
    expect(sideLabels("No coffee after 14:00.")).toEqual({ with: "No coffee after 14:00", without: "coffee after 14:00 as usual" });
    expect(sideLabels("Walk after dinner")).toEqual({ with: "Walk after dinner", without: "without walk after dinner" });
    expect(sideLabels("sem café depois das 14h", pt)).toEqual({ with: "sem café depois das 14h", without: "café depois das 14h como de costume" });
    expect(sideLabels("  ")).toEqual({ with: "", without: "" });
  });
});

test("the days of the test: past sides are known, the order to come is not", () => {
  const days = testDays(habitTest({ missed_days: ["2026-12-02"] }));
  expect(days).toHaveLength(32);
  const known = days.slice(0, 11).map((day) => day.side);
  expect(known).toEqual([...Array(4).fill("with"), "without", "without", ...Array(3).fill("with"), null, null]);
  expect(days.filter((day) => day.missed).map((day) => day.day)).toEqual(["2026-12-02"]);
  expect(days.at(-1)).toEqual({ day: "2027-01-01", side: null, missed: false });
});

test("only a result that a test can measure leads to the form", () => {
  expect(habitTestHref("vital.resting_heart_rate")).toBe("/experiments/new?result=vital.resting_heart_rate");
  for (const id of ["vital.blood_glucose", "body.weight", "toString", "", null, undefined]) expect(habitTestHref(id)).toBeNull();
});

test("amounts: a measured one with its decimals, an estimate with two digits", () => {
  expect(amount("vital.hrv_sdnn", 6.25)).toBe("6.3 ms");
  expect(amount("activity.steps", 1250.4)).toBe("1,250 steps");
  expect(roughAmount("activity.steps", 1873)).toBe("1,900 steps");
  expect(roughAmount("vital.resting_heart_rate", 2.64, pt)).toBe("2,6 bpm");
});
