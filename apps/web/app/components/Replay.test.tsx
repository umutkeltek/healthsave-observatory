import { expect, test } from "bun:test";
import { Window } from "happy-dom";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";

import { Replay } from "./Replay";
import { replayDates, type Track } from "../lib/replay";

const dates = replayDates("2026-11-01");
const track: Track = {
  id: "activity.steps", name: "Steps", unit: "count", source: "First watch", scope: "device_day_total",
  key: "first", rollup: "day_total", boundary: 0,
  values: Object.fromEntries(dates.map((d, i) => [d, i < 7 ? 200 : 400])),
};
const props = {
  zone: "UTC", today: "2026-11-09", anchors: [],
  tracks: [track, { ...track, source: "Second watch", key: "second",
    values: Object.fromEntries(dates.map((d, i) => [d, i < 7 ? 500 : 300])) }],
};

test("disagreement appears beside the result without opening a menu", () => {
  const html = renderToStaticMarkup(<Replay {...props} />);
  expect(html).toContain("Differences between comparable readings");
  expect(html).toContain("First watch recorded 200 steps, Second watch recorded 500 steps");
  expect(html).toContain("200 more steps per day");
  expect(html).toContain("My aim");
  expect(html).toContain("I felt");
  expect(html).toContain("time zone");
  expect(html).not.toContain("&quot;source_key&quot;: &quot;second&quot;");
  expect(html).toContain("&quot;other_source_key&quot;: &quot;second&quot;");
  expect(html).toContain("&quot;other_value&quot;: 500");
});

test("a participant view has neither first-person fields nor an inferred aim", () => {
  const html = renderToStaticMarkup(<Replay {...props} participant />);
  expect(html).not.toContain("My aim");
  expect(html).not.toContain("I felt");
  expect(html).toContain("&quot;aim&quot;: null");
  expect(html).toContain("&quot;experience&quot;: null");
});

test("a live update with a new day, more readings and a new metric preserves the selected watch and aim", async () => {
  const window = new Window();
  Object.assign(globalThis, { window, document: window.document, ResizeObserver: window.ResizeObserver, IS_REACT_ACT_ENVIRONMENT: true });
  const host = window.document.createElement("div");
  const root = createRoot(host);
  try {
    await act(async () => root.render(<Replay {...props} />));
    const pick = async (select: HTMLSelectElement, value: string) => act(async () => {
      select.value = value;
      select.dispatchEvent(new window.Event("change", { bubbles: true }));
    });
    await pick(host.querySelector(".replay-name select")!, "second");
    await pick(host.querySelectorAll(".replay-choices select")[1], "higher");
    const updated = [
      { ...track, id: "sleep.duration", key: "third", name: "Sleep", unit: "min" },
      track,
      { ...props.tracks[1], values: { ...props.tracks[1].values, "2026-11-09": 460 } },
    ];
    await act(async () => root.render(<Replay {...props} tracks={updated} today="2026-11-10" />));
    const saved = JSON.parse(host.querySelector("pre")!.textContent);
    expect(saved.aim).toBe("higher");
    expect(saved.signals[0].source_key).toBe("second");
    expect(saved.signals[0].change).toBe(-200);
    expect(saved.signals[0].disagreements[0].other_source_key).toBe("first");
    // Now the other watch overtakes the selected one. Resetting to the
    // best-covered stream or keeping an array position would both fail.
    const first = { ...track, values: { ...track.values, "2026-11-09": 10, "2026-11-10": 20 } };
    await act(async () => root.render(<Replay {...props} tracks={[first, updated[2]]} today="2026-11-11" />));
    const continued = JSON.parse(host.querySelector("pre")!.textContent);
    expect(continued.signals[0].source_key).toBe("second");
    expect(continued.aim).toBe("higher");
  } finally {
    await act(async () => root.unmount());
    for (const key of ["window", "document", "ResizeObserver", "IS_REACT_ACT_ENVIRONMENT"]) Reflect.deleteProperty(globalThis, key);
    await window.happyDOM.close();
  }
});

test("a draft keeps its pre-trip baseline and feeling while exploring other dates or correcting a week", async () => {
  const window = new Window();
  Object.assign(globalThis, { window, document: window.document, ResizeObserver: window.ResizeObserver, IS_REACT_ACT_ENVIRONMENT: true });
  const host = window.document.createElement("div");
  const root = createRoot(host);
  const trip = { day: "2026-12-01", end: "2026-12-12", title: "Trip" };
  const values = Object.fromEntries(replayDates(trip.day, trip.end).map(day =>
    [day, day >= trip.day && day <= trip.end ? 1000 : 9000]));
  const change = async (element: HTMLInputElement | HTMLSelectElement, value: string) => act(async () => {
    // React DOM is loaded before happy-dom in this suite. Like HabitTestForm,
    // invoke React's input handler directly for text and date fields.
    if (element.tagName === "INPUT") {
      const key = Object.keys(element).find(name => name.startsWith("__reactProps$"))!;
      Reflect.get(element, key).onChange({ target: { value, valueAsNumber: Number(value) } });
    } else {
      element.value = value;
      element.dispatchEvent(new window.Event("change", { bubbles: true }));
    }
  });
  try {
    await act(async () => root.render(<Replay {...props} today="2026-12-21" anchors={[trip]} tracks={[{...track, values}]} />));
    const selection = host.querySelectorAll(".replay-choices select");
    await change(selection[1], "higher");
    await change(selection[2], "better");
    expect(host.querySelector(".question-rule input")!.value).toBe("9000");
    expect(host.querySelector(".question-reference input")!.value).toBe("2026-11-30");
    await change(host.querySelector(".question-rule input")!, "8500");
    const week = () => host.querySelector('.questions details:last-child input[type="date"]')!;
    expect(week().value).toBe("2026-12-13");
    await change(week(), "2026-01-02");
    expect(host.textContent).toContain("outside the loaded dates");
    expect(week().value).toBe("2026-01-02");
    expect(host.querySelector(".question-rule input")!.value).toBe("8500");
    await change(week(), "2026-12-13");
    const event = host.querySelector('[aria-label="Event day"]')!;
    await change(event, "2026-12-04");
    expect(host.querySelector(".question-reflection")!.textContent).toContain("Better");
    await change(event, trip.day);
    expect(host.querySelectorAll(".replay-choices select")[2].value).toBe("better");
    const save = Array.from(host.querySelectorAll(".questions button")).find(b => b.textContent === "Save question")!;
    await act(async () => save.click());
    expect(host.querySelector(".question-reflection")!.textContent).toContain("Better");
    expect(host.querySelector(".questions")!.textContent).toContain("≥ 8500");
    expect(window.localStorage.length).toBe(0);
  } finally {
    await act(async () => root.unmount());
    for (const key of ["window", "document", "ResizeObserver", "IS_REACT_ACT_ENVIRONMENT"]) Reflect.deleteProperty(globalThis, key);
    await window.happyDOM.close();
  }
});
