import { expect, test } from "bun:test";
import { Window } from "happy-dom";
import {
  parsePhoneFile,
  validQuestion,
  initialTarget,
  snapshot,
  referenceRange,
  target,
  daysFor,
  evaluate,
  evidence,
  returnRun,
  type Question,
} from "./questions";
import { eventEnd, replayAnchors, replayDates, replayFile, type Track } from "./replay";
import { keepReview, readBook, removeEntry, saveEntry } from "./questionBook";
import { cite, findTopic } from "./readEvidence";
import { labPoints } from "./replaySources";
import type { LabMarker } from "./api";

const days = daysFor("2026-07-20");
function track(key: string, values: number[]): Track {
  return {
    id: key,
    key,
    source: "secret label",
    name: key,
    unit: "min",
    boundary: 0,
    scope: "test",
    rollup: "sum",
    values: Object.fromEntries(values.map((n, i) => [days[i], n])),
  };
}
const steps = { ...track("steps", [9130, 10120, 7760, 4930, 11550, 9700, 8450]), unit: "count" };
const sleep = track("sleep", [492, 474, 486, 210, 510, 468, 498]);
const q: Question = {
  title: "Private goal",
  start: days[0],
  rules: [target(steps, 8000, null), target(sleep, 480, null)],
  zone: "UTC",
  recorded: "2026-07-19",
  review: "2026-07-27",
  expected: 3,
  reference: null,
};
const review = (tracks = [steps, sleep], question = q) => evaluate(question, tracks, "2026-07-28", "UTC");

test("conjunction, changing targets and date citations all use the same source readings", () => {
  const result = review();
  expect(result.hits).toEqual([days[0], days[4], days[6]]);
  expect(result.verdict).toBe("matched");
  expect(cite(result, "met").map((d) => d.day)).toEqual(result.hits);
  expect(cite(result, "missed").length).toBe(4);
  const revised = review(undefined, { ...q, rules: [q.rules[0], target(sleep, 450, null)] });
  expect(revised.hits.length).toBe(5);
  expect(revised.verdict).toBe("missed");
  expect(returnRun(revised.rows)).toBe(days[0]);
  expect(returnRun(result.rows)).toBeNull();
  expect(referenceRange(steps, days[6])).toEqual(target(steps, 4930, 11550));
  expect(referenceRange(steps, days[2])).toBeNull();
});

test("a prediction is prospective, held until review and never silently rebound", () => {
  expect(validQuestion(q)).toBe(true);
  expect(validQuestion({ ...q, recorded: q.start })).toBe(false);
  expect(validQuestion({ ...q, review: days[6] })).toBe(false);
  expect(validQuestion({ ...q, rules: [target(steps, 50, 10)] })).toBe(false);
  expect(evaluate(q, [steps, sleep], days[4], "UTC").verdict).toBe("pending");
  expect(evaluate(q, [steps, sleep], days[4], "UTC").rows[4].met).toBeNull();
  expect(evaluate(q, [steps, sleep], q.review, "Europe/Istanbul").verdict).toBe("unavailable");
  const other = { ...steps, key: "other", values: { ...steps.values, [days[0]]: 32 } };
  expect(review([other, sleep]).verdict).toBe("unavailable");
  expect(review([steps, other, sleep]).verdict).toBe("inconclusive");
  expect(review([steps, other, sleep]).gaps[0].right).toBe(32);
  const short = review([steps, track("sleep", [490, 490, 490, 490])]);
  expect(short.verdict).toBe("inconclusive");
  expect(short.unknown).toEqual(days.slice(4));
  expect(short.rows[6].met).toBeNull();
});

test("a saved note and a revision survive reload, damaged entries do not suppress them", async () => {
  const win = new Window();
  const store = win.localStorage;
  const item = { question: q, checkIn: { day: days[2], note: "Private", feeling: null }, id: "a" };
  saveEntry(store, item);
  saveEntry(store, { ...item, id: "b", question: { ...q, title: "Revised" } });
  expect(() => saveEntry(store, item)).toThrow();
  store.setItem("healthsave.replay.question.v1.bad", "{");
  store.setItem("other", "stays");
  expect(readBook(store).skipped).toBe(1);
  expect(readBook(store).items[1]).toEqual(item);
  removeEntry(store, item);
  expect(readBook(store).items[0].question.title).toBe("Revised");
  expect(store.getItem("other")).toBe("stays");
  await win.happyDOM.close();
});

test("phone check-in imports one date, private text never enters the evidence file", () => {
  const phone = { schema: "healthsave.checkin.v1", day: days[3], feeling: "worse", note: "Private note" };
  const read = parsePhoneFile(JSON.stringify(phone), days[6]);
  expect(read.feeling).toBe("worse");
  expect(() => parsePhoneFile(JSON.stringify(phone), days[1])).toThrow();
  expect(() => parsePhoneFile(JSON.stringify({ ...phone, day: "2026-02-30" }), days[6])).toThrow();
  expect(() => parsePhoneFile(JSON.stringify({ ...phone, schema: "other" }), days[6])).toThrow();
  expect(evidence(q, review(), null, false).check_in).toBeNull();
  const withheld = evidence(q, review(), read, false, false, "better");
  expect(withheld.check_in_status).toBe("withheld");
  expect(withheld.replay_check_in_status).toBe("withheld");
  expect(JSON.stringify(withheld)).not.toContain("worse");
  expect(JSON.stringify(withheld)).not.toContain("better");
  const file = evidence(q, review(), read, false, true, "better");
  expect(file.replay_experience).toBe("better");
  expect(file.check_in).toEqual({ day: days[3], feeling: "worse" });
  for (const term of ["secret", "Private", "note", "title"]) expect(JSON.stringify(file)).not.toContain(term);
});

test("on-device model output cannot add a number, a recommendation or new data", async () => {
  let prompt = "",
    closed = false;
  const model = {
    availability: async () => "available",
    create: async () => ({
      destroy() {
        closed = true;
      },
      prompt: async (s: string) => {
        prompt = s;
        return "met";
      },
    }),
  };
  expect(await findTopic(model, "which days?")).toBe("met");
  expect(prompt).not.toContain("9130");
  expect(closed).toBe(true);
  expect(
    await findTopic(
      { ...model, create: async () => ({ destroy() {}, prompt: async () => "Increase by 42" }) },
      "question",
    ),
  ).toBeNull();
  expect(await findTopic({ ...model, availability: async () => "downloadable" }, "question")).toBeNull();
});

test("all event days stay out of comparisons and date-only lab values stay on their printed day", () => {
  const basis = { time_zone: "America/New_York", day_boundary_minutes: 240 };
  const [a] = replayAnchors(
    [{ title: "Trip", start_at: "2026-07-20T12:00Z", end_at: "2026-07-22T12:00Z" }],
    [],
    basis,
  );
  expect(a.end).toBe("2026-07-22");
  const dates = replayDates(a.day, a.end);
  const t = {
    ...steps,
    values: Object.fromEntries(dates.map((d, i) => [d, i < 7 ? 1 : i < 10 ? 10000 : 2])),
  };
  const file = replayFile(dates, [t], null, null, basis.time_zone, "2026-08-01", false);
  expect(dates).toHaveLength(17);
  expect(file.event_end).toBe("2026-07-22");
  expect(file.signals[0].change).toBe(1);
  const result = {
    specimen_at: "2026-07-20T00:00Z",
    date_only: true,
    value: 2,
    comparator: "<",
    lab: "A",
    unit: "mg",
  };
  const points = labPoints(
    [
      { name: "Example", loinc: "example", results: [result, { ...result, lab: "B", date_only: false }] },
    ] as LabMarker[],
    basis,
  );
  expect(points.map((p) => p.day)).toEqual(["2026-07-19", "2026-07-20"]);
  expect(points[1].time).toBeNull();
  expect(points[1].comparator).toBe("<");
});

test("only comparable daily readings that cross a target can change the verdict", () => {
  const other = { ...steps, key: "B", values: { ...steps.values, [days[0]]: 29000 } };
  const same = review([steps, other, sleep]);
  expect(same.verdict).toBe("matched");
  expect(same.gaps).toHaveLength(1);
  other.values[days[4]] = 7999;
  expect(review([steps, other, sleep]).verdict).toBe("inconclusive");
  for (const data of [
    { scope: "interval_component" },
    { boundary: 240 },
    { rollup: "longest_session_by_wake_day" },
  ]) {
    expect(review([steps, { ...other, ...data }, sleep]).gaps).toEqual([]);
  }
});

test("a same-day lab draw never shortens a trip in either ordering", () => {
  const trip = { day: days[0], end: days[4], title: "Trip" };
  const lab = { day: days[0], title: null };
  for (const anchors of [
    [trip, lab],
    [lab, trip],
  ])
    expect(eventEnd(anchors, lab.day)).toBe(days[4]);
});

test("an older review stays intact when its week falls outside the window", async () => {
  const win = new Window();
  const item = { question: q, checkIn: null, id: "old" };
  saveEntry(win.localStorage, item);
  const first = snapshot(review(), q.review)!;
  expect(first.verdict).toBe("matched");
  keepReview(win.localStorage, item, first);
  expect(() => keepReview(win.localStorage, item, { ...first, verdict: "missed" })).toThrow();
  const outside = evaluate(q, [steps, sleep], "2026-12-01", "UTC", "2026-09-01");
  expect(outside.verdict).toBe("outside");
  expect(snapshot(outside, "2026-12-01")).toBeUndefined();
  expect(readBook(win.localStorage).items[0].firstReview).toEqual(first);
  removeEntry(win.localStorage, item);
  expect(() => keepReview(win.localStorage, item, first)).toThrow();
  await win.happyDOM.close();
});

test("the user chooses the direction or leaves the goal unset", () => {
  const date = "2026-07-27";
  expect(initialTarget(sleep, date, "observe")).toEqual(target(sleep, null, null));
  expect(initialTarget(sleep, date, "lower")).toEqual(target(sleep, null, 360));
  expect(initialTarget(sleep, date, "higher")).toEqual(target(sleep, 360, null));
});
