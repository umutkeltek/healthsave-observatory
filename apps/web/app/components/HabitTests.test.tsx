import { afterEach, beforeEach, expect, spyOn, test } from "bun:test";
import { Window } from "happy-dom";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";

import * as actions from "../lib/actions";
import { finishedTest, habitTest } from "../lib/testHabit";
import { HabitTestsCard, HabitTodayLine } from "./HabitTests";

const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

test("a running test shows the side, the days and the counts, and no result", () => {
  const html = renderToStaticMarkup(<HabitTestsCard tests={[habitTest({ missed_days: ["2026-12-02"] })]} />);
  const page = text(html);
  expect(page).toContain("today “no coffee after 14:00”, until Thursday");
  expect(page).toContain("Day 9 of 32, until January 1. Counted so far: 5 with the habit, 1 without.");
  expect(page).toContain("You see no numbers before the end.");
  expect(page).not.toMatch(/bpm|higher|lower|chance alone/i);
  expect(html.match(/class="habit-day (with|without|to-come)( missed)?( now)?" title/g)).toHaveLength(32);
  expect(html).toContain('aria-label="9 of 32 days of the test"');
  expect(html).not.toContain("/experiments/new");
});

test("without a running test the page offers one", () => {
  const html = renderToStaticMarkup(<HabitTestsCard tests={[]} />);
  expect(html).toContain('href="/experiments/new"');
  expect(text(html)).toContain("get one plain answer");
});

test("the newest answer stands open, a stopped test has none", () => {
  const stopped = habitTest({ id: "2", habit: "early dinner", status: "stopped", today: null });
  const page = text(renderToStaticMarkup(<HabitTestsCard tests={[finishedTest({}, { days_missed: 2 }), stopped]} />));
  expect(page).toContain("It changed");
  expect(page).toContain("This is about you, in these 32 days (");
  expect(page).toContain("You marked 2 days as not managed.");
  expect(page).toContain("56.1 bpm");
  expect(page).toContain("Earlier tests (1)");
  expect(page).toContain("“early dinner”: started on December 1 and stopped, so without an answer.");
  expect(page).toContain("Test another habit");
  expect(page).not.toContain("get one plain answer");
});

test("a test without enough days names the days that lacked a value", () => {
  const few = finishedTest({ answer: "not_enough_days" }, {
    days_with: 4, difference: null, one_in: null, detectable: null, mean_with: null, mean_without: null,
    stretches: [{ side: "with", first: "2026-12-01", last: "2026-12-04", with_value: 1, possible: 3 }],
  });
  const page = text(renderToStaticMarkup(<HabitTestsCard tests={[few]} />));
  expect(page).toContain("Dec 1 – 4, “no coffee after 14:00”: 1 of 3 counted days had a value");
  expect(page).not.toContain("average per day");
});

test("Today says when the side changes and leads to the test", () => {
  const change = habitTest({ today: { side: "without", until: "2026-12-10", changes_today: true, missed: false } });
  const html = renderToStaticMarkup(<HabitTodayLine test={change} />);
  expect(text(html)).toContain("Changes today. Your test: today “coffee after 14:00 as usual”, until Thursday.");
  expect(html).toContain('href="/experiments"');
  expect(renderToStaticMarkup(<HabitTodayLine test={habitTest({ status: "stopped", today: null })} />)).toBe("");
});

test("words that look like code stay words", () => {
  const html = renderToStaticMarkup(<HabitTestsCard tests={[habitTest({ habit: "<b>tea</b>" })]} />);
  expect(html).toContain("&lt;b&gt;tea&lt;/b&gt;");
});

const kept = { window: globalThis.window, document: globalThis.document };
let dom: Window;
beforeEach(() => {
  dom = new Window();
  Object.assign(globalThis, { window: dom, document: dom.document, IS_REACT_ACT_ENVIRONMENT: true });
});
afterEach(() => {
  Object.assign(globalThis, { ...kept, IS_REACT_ACT_ENVIRONMENT: undefined });
});

test("a day not managed can be marked and taken back; stopping asks once", async () => {
  const mark = spyOn(actions, "markHabitDayAction").mockResolvedValue({ ok: true });
  const stop = spyOn(actions, "stopHabitTestAction").mockResolvedValue({ ok: false, error: "Could not stop the test." });
  const host = document.createElement("div");
  const root = createRoot(host);
  const press = async (words: string) => {
    const button = [...host.querySelectorAll("button")].find((b) => b.textContent === words);
    if (!button) throw new Error(`no button "${words}" in ${host.textContent}`);
    await act(async () => { button.click(); });
  };
  try {
    const running = habitTest();
    await act(async () => { root.render(<HabitTestsCard tests={[running]} />); });
    await press("I did not manage it today");
    expect(mark).toHaveBeenLastCalledWith(running.id, "2026-12-09", true);

    const marked = habitTest({ today: { ...running.today!, missed: true } });
    await act(async () => { root.render(<HabitTestsCard tests={[marked]} />); });
    await press("Take it back");
    expect(mark).toHaveBeenLastCalledWith(running.id, "2026-12-09", false);

    await press("Stop the test");
    expect(stop).not.toHaveBeenCalled();
    expect(host.textContent).toContain("A stopped test gives no answer");
    await press("Stop it");
    expect(stop).toHaveBeenCalledWith(running.id);
    expect(host.querySelector(".exp-error")?.textContent).toBe("Could not stop the test.");
  } finally {
    await act(async () => { root.unmount(); });
    mark.mockRestore();
    stop.mockRestore();
  }
});
