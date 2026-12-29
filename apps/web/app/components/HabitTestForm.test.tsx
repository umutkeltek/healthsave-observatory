import { afterEach, beforeEach, expect, spyOn, test } from "bun:test";
import { Window } from "happy-dom";
import { AppRouterContext } from "next/dist/shared/lib/app-router-context.shared-runtime";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";

import * as actions from "../lib/actions";
import type { HabitTestChoices } from "../lib/api";
import { HabitTestForm } from "./HabitTestForm";

const OPTIONS: HabitTestChoices = {
  choices: [
    { metric_id: "vital.resting_heart_rate", days: 31, enough: true, could_find: 2.64 },
    { metric_id: "sleep.duration", days: 29, enough: true, could_find: 41.2 },
    { metric_id: "vital.hrv_sdnn", days: 12, enough: false, could_find: null },
    { metric_id: "vital.not_known_here", days: 32, enough: true, could_find: 1 },
  ],
  days_needed: 21,
  days_looked_at: 32,
};

const kept = { window: globalThis.window, document: globalThis.document, FormData: globalThis.FormData };
let dom: Window;
let host: HTMLElement;
let root: Root;
const visited: string[] = [];
const router = { push: (to: string) => visited.push(to) } as unknown as React.ContextType<typeof AppRouterContext>;

beforeEach(() => {
  dom = new Window({ url: "http://localhost/experiments/new" });
  Object.assign(globalThis, { window: dom, document: dom.document, FormData: dom.FormData, IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  visited.length = 0;
});
afterEach(async () => {
  await act(async () => { root.unmount(); });
  Object.assign(globalThis, { ...kept, IS_REACT_ACT_ENVIRONMENT: undefined });
});

const show = (options = OPTIONS, preset: string | null = null) =>
  act(async () => {
    root.render(<AppRouterContext.Provider value={router}><HabitTestForm options={options} preset={preset} /></AppRouterContext.Provider>);
  });
const field = (name: string) => host.querySelector<HTMLInputElement>(`input[name="${name}"]`)!;
const radio = (id: string) => host.querySelector<HTMLInputElement>(`input[value="${id}"]`)!;
const button = () => host.querySelector<HTMLButtonElement>('button[type="submit"]')!;
// React looked for a browser when it was imported, before this window existed,
// and hears no "input" event here. So this calls what the event would call.
const type = (name: string, value: string) =>
  act(async () => {
    const input = field(name) as unknown as Record<string, { onChange(event: { target: { value: string } }): void }>;
    input[Object.keys(input).find((key) => key.startsWith("__reactProps$"))!].onChange({ target: { value } });
  });
const click = (element: HTMLElement) => act(async () => { element.click(); });

test("the form says before the start how the test works and what it is not for", async () => {
  await show();
  for (const words of [
    "takes 32 days: 16 with the habit and 16 without",
    "Chance draws the order",
    "is not counted",
    "You see no numbers before the end",
    "You cannot change the result after the start",
    "Do not test medicines, a treatment, or anything a doctor told you to do.",
  ]) expect(host.textContent).toContain(words);
});

test("a result is chosen by the person: none is chosen for them, and one without enough days cannot be", async () => {
  await show();
  expect(host.querySelector("input:checked")).toBeNull();
  expect(radio("vital.hrv_sdnn").disabled).toBe(true);
  expect(host.textContent).toContain("not yet: 12 of 21 days");
  expect(host.textContent).toContain("finds about 2.6 bpm or more");
  expect(radio("vital.not_known_here")).toBeNull();
});

test("coming from a found relationship the result is filled in, if it has enough days", async () => {
  await show(OPTIONS, "sleep.duration");
  expect(radio("sleep.duration").checked).toBe(true);
  await act(async () => { root.unmount(); });
  root = createRoot(host);
  await show(OPTIONS, "vital.hrv_sdnn");
  expect(host.querySelector("input:checked")).toBeNull();
});

test("the start sends the person's words and opens the test", async () => {
  const start = spyOn(actions, "startHabitTestAction").mockResolvedValue({ ok: true });
  try {
    await show();
    expect(button().disabled).toBe(true);
    await type("habit", " no coffee after 14:00 ");
    expect(field("with").value).toBe("no coffee after 14:00");
    expect(field("without").value).toBe("coffee after 14:00 as usual");
    expect(button().disabled).toBe(true);
    await type("without", "coffee when I like");
    await click(radio("vital.resting_heart_rate"));
    expect(button().disabled).toBe(false);
    await click(button());
    expect(start).toHaveBeenCalledWith({
      habit: "no coffee after 14:00",
      label_with: "no coffee after 14:00",
      label_without: "coffee when I like",
      outcome_metric_id: "vital.resting_heart_rate",
    });
    expect(visited).toEqual(["/experiments"]);
  } finally {
    start.mockRestore();
  }
});

test("a refusal is shown and the words stay", async () => {
  const start = spyOn(actions, "startHabitTestAction").mockResolvedValue({ ok: false, error: "A test is already running." });
  try {
    await show(OPTIONS, "sleep.duration");
    await type("habit", "walk after dinner");
    await click(button());
    expect(host.querySelector(".exp-error")?.textContent).toBe("A test is already running.");
    expect(field("habit").value).toBe("walk after dinner");
    expect(visited).toEqual([]);
  } finally {
    start.mockRestore();
  }
});

test("while the start is off, the line beside it says what is missing", async () => {
  await show();
  const line = () => host.querySelector("#habit-missing")?.textContent ?? null;
  expect(line()).toBe("Write your habit and choose one result.");
  expect(button().getAttribute("aria-describedby")).toBe("habit-missing");
  await type("habit", "tea");
  expect(line()).toBe("Choose one result.");
  await type("without", " ");
  expect(line()).toBe("Write the words for both kinds of days.");
  await type("without", "TEA");
  expect(line()).toBe("Use different words for the two kinds of days.");
  await type("without", "coffee");
  await click(radio("sleep.duration"));
  expect(line()).toBeNull();
  expect(button().getAttribute("aria-describedby")).toBeNull();
  await type("habit", "");
  await type("with", "tea");
  expect(line()).toBe("Write your habit.");
});

test("a field that is full says so, so a long paste is not cut in silence", async () => {
  await show();
  const full = () => [...host.querySelectorAll(".habit-full")].map((line) => line.textContent);
  await type("habit", "a".repeat(119));
  expect(full()).toEqual([]);
  await type("habit", "a".repeat(120));
  expect(full()).toEqual(["This field is full: 120 characters at most."]);
  await type("without", "b".repeat(160));
  expect(full()).toEqual([
    "This field is full: 120 characters at most.",
    "This field is full: 160 characters at most.",
  ]);
});

test("both sides with the same words cannot start", async () => {
  await show(OPTIONS, "sleep.duration");
  await type("habit", "tea");
  await type("without", "Tea");
  expect(host.textContent).toContain("The two sides need different words.");
  expect(button().disabled).toBe(true);
});

test("without any measure with enough days the form says what is missing", async () => {
  await show({ ...OPTIONS, choices: OPTIONS.choices.filter((choice) => !choice.enough) });
  expect(host.textContent).toContain("A test needs a value on at least 21 of the last 32 days.");
  expect(host.querySelector("form")).toBeNull();
});
