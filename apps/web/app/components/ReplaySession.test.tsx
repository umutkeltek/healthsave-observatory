import { expect, test } from "bun:test";
import { Window } from "happy-dom";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { replayDates, type Track } from "../lib/replay";
import { SIGNED_OUT_EVENT } from "../lib/session";
import { planFromFile } from "../lib/questionBook";
import { Replay } from "./Replay";

const trip = { day: "2026-12-01", title: "Trip" };
const second = { day: "2026-12-05", end: "2026-12-07", title: "Another trip" };
const steps: Track = {
  id: "activity.steps",
  name: "Steps",
  unit: "count",
  source: "Watch",
  scope: "device_day_total",
  key: "watch",
  rollup: "day_total",
  boundary: 0,
  values: Object.fromEntries(
    replayDates(trip.day, "2026-12-07").map((day) => [day, day <= "2026-12-03" ? 8000 : 1000]),
  ),
};
const props = { zone: "UTC", today: "2026-12-16", anchors: [trip, second], tracks: [steps] };

async function mountReplay() {
  const window = new Window();
  Object.assign(globalThis, {
    window,
    document: window.document,
    ResizeObserver: window.ResizeObserver,
    IS_REACT_ACT_ENVIRONMENT: true,
  });
  const host = window.document.createElement("div");
  const root = createRoot(host);
  await act(async () => root.render(<Replay {...props} />));
  // React DOM loads before happy-dom. Invoke the controlled input handlers directly.
  async function change(selector: string, value: string) {
    const field = host.querySelector(selector)!;
    const key = Object.keys(field).find((k) => k.startsWith("__reactProps$"))!;
    await act(async () =>
      Reflect.get(field, key).onChange({ target: { value, valueAsNumber: Number(value) } }),
    );
  }
  const close = async () => {
    await act(async () => root.unmount());
    for (const key of ["window", "document", "ResizeObserver", "IS_REACT_ACT_ENVIRONMENT"])
      Reflect.deleteProperty(globalThis, key);
    await window.happyDOM.close();
  };
  return { window, host, root, change, close };
}

test("a saved question and its first review stay out of browser storage and a later sign-in", async () => {
  const { window, host, root, change, close } = await mountReplay();
  try {
    await change(".question-rule input", "8000");
    await change(".questions textarea", "A private note");
    await change(".questions input[maxlength='200']", "Private question");
    const feeling = host.querySelector(".questions textarea")!.closest("details")!.querySelector("select")!;
    await act(async () => {
      feeling.value = "worse";
      feeling.dispatchEvent(new window.Event("change", { bubbles: true }));
    });
    const save = [...host.querySelectorAll(".questions button")].find(
      (b) => b.textContent === "Save question",
    )!;
    await act(async () => save.click());
    expect(host.textContent).toContain("First review");
    expect(host.textContent).toContain("A private note");
    expect(host.querySelector(".question-reflection")!.textContent).toContain("Worse");
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
    await act(async () => window.dispatchEvent(new window.Event(SIGNED_OUT_EVENT)));
    expect(host.textContent).not.toContain("A private note");
    expect(host.textContent).not.toContain("Private question");
    await act(async () => root.render(<Replay key="new" {...props} tracks={[{ ...steps, key: "other" }]} />));
    expect(host.querySelector('[aria-label="Saved questions"]')).toBeNull();
  } finally {
    await close();
  }
});

test("an old browser record is never restored and removal needs explicit confirmation", async () => {
  const { host, root, window, close } = await mountReplay();
  try {
    const key = "healthsave.replay.question.v1.old";
    window.localStorage.setItem(
      key,
      JSON.stringify({
        id: "old",
        checkIn: { day: trip.day, feeling: "worse", note: "Earlier note" },
        question: {
          title: "Earlier title",
          start: "2026-12-02",
          review: "2026-12-09",
          recorded: trip.day,
          reference: null,
          zone: "UTC",
          expected: null,
          rules: [
            { source: steps.key, metric: steps.id, unit: steps.unit, min: 8000, max: null, boundary: 0 },
          ],
        },
      }),
    );
    window.localStorage.setItem("theme", "dark");
    await act(async () => root.render(<Replay key="new" {...props} />));
    expect(host.textContent).not.toContain("Earlier title");
    expect(host.textContent).not.toContain("Earlier note");
    const remove = host.querySelector(".questions [role=alert] button")!;
    window.confirm = () => false;
    await act(async () => remove.click());
    expect(window.localStorage.getItem(key)).not.toBeNull();
    window.confirm = () => true;
    await act(async () => remove.click());
    expect(window.localStorage.getItem(key)).toBeNull();
    expect(window.localStorage.getItem("theme")).toBe("dark");
  } finally {
    await close();
  }
});

test("navigating away drops even an unsaved note and the Replay feeling before Back", async () => {
  const { host, window, change, close } = await mountReplay();
  try {
    await change(".questions textarea", "Private draft");
    const feeling = host.querySelectorAll(".replay-choices select")[2];
    await act(async () => {
      feeling.value = "worse";
      feeling.dispatchEvent(new window.Event("change", { bubbles: true }));
    });
    expect(host.querySelector(".questions textarea")!.value).toBe("Private draft");
    expect(JSON.parse(host.querySelector("pre")!.textContent).experience).toBe("worse");
    await act(async () => window.dispatchEvent(new window.Event("pagehide")));
    expect(host.querySelector(".questions")).toBeNull();
    expect(host.querySelector("pre")).toBeNull();
  } finally {
    await close();
  }
});

test("history counts from the selected end, also after shortening it, and keeps other saved ends", async () => {
  const { host, change, close } = await mountReplay();
  const episodes = () => host.querySelectorAll(".question-episode");
  const firstDate = (i: number) => episodes()[i].querySelector(".question-tiles span")!.getAttribute("title");
  try {
    await change(".question-span input", "2026-12-03");
    for (const box of host.querySelectorAll(".question-events input")) await act(async () => box.click());
    expect(episodes()[0].textContent).toContain("No pair observed");
    expect(firstDate(0)).toStartWith("2026-12-04");
    expect(firstDate(1)).toStartWith("2026-12-08");
    expect(host.querySelector(".question-events")!.textContent).toContain("2026-12-01 – 2026-12-03");
    await act(async () => episodes()[0].querySelector("button")!.click());
    expect(firstDate(0)).toStartWith("2026-12-04");
    await change(".question-span input", trip.day);
    expect(episodes()[0].textContent).toContain("In range from 2026-12-02");
    await change(".question-reference input", "2026-11-30");
    await change('[aria-label="Event day"]', second.day);
    await change(".question-span input", second.day);
    expect(firstDate(1)).toStartWith("2026-12-06");
    await change('[aria-label="Event day"]', "2026-12-02");
    await change(".question-span input", "2026-12-04");
    expect(firstDate(1)).toStartWith("2026-12-08");
    const manual = [...host.querySelectorAll(".question-events label")].find((l) =>
      l.textContent.includes("2026-12-02"),
    )!;
    await act(async () => manual.querySelector("input")!.click());
    expect(firstDate(2)).toStartWith("2026-12-05");
  } finally {
    await close();
  }
});

test("a note entered in the demo also disappears on sign-out and before Back", async () => {
  const { host, root, change, window, close } = await mountReplay();
  try {
    for (const event of [SIGNED_OUT_EVENT, "pagehide"]) {
      await act(async () => root.render(<Replay key={event} {...props} sample />));
      await change(".questions textarea", "A real note on a sample week");
      expect(host.querySelector(".questions textarea")!.value).toBe("A real note on a sample week");
      await act(async () => window.dispatchEvent(new window.Event(event)));
      expect(host.querySelectorAll(".questions textarea").length).toBe(0);
    }
  } finally {
    await close();
  }
});

test("Save explains when changing people, settings or reading history clears a question", async () => {
  const { host, close } = await mountReplay();
  try {
    const editor = host.querySelector(".questions input[maxlength='200']")!.closest("details")!;
    const warning = editor.querySelector("p")!.textContent;
    expect(warning).toContain("Switching people in any tab");
    expect(warning).toContain("day start");
    expect(warning).toContain("time zone");
    expect(warning).toContain("reading history");
    expect(warning).toContain("notes");
    const connectionWarning = "A failed connection to your server can also clear them.";
    expect(host.querySelector(".questions > p")!.textContent).toContain(connectionWarning);
    expect(warning).toContain(connectionWarning);
    const links = [...host.querySelectorAll(".question-range a")];
    expect(links.map((a) => a.textContent)).toEqual(["90 days", "One year", "All history"]);
    expect(links.map((a) => a.getAttribute("href"))).toEqual(
      ["90d", "1y", "all"].map((range) => "/timeline?range=" + range + "#replay"),
    );
  } finally {
    await close();
  }
});

test("only a valid review date can produce evidence, including for a saved past prediction", async () => {
  const { host, root, window, change, close } = await mountReplay();
  try {
    await act(async () => root.render(<Replay {...props} today="2027-01-01" />));
    await change(".question-rule input", "8000");
    const button = (name: string) =>
      [...host.querySelectorAll(".questions button")].find((b) => b.textContent === name);
    await act(async () => button("Start tomorrow")!.click());
    const editor = host.querySelector(".questions input[maxlength='200']")!.closest("details")!;
    const prediction = editor.querySelector("select")!;
    await act(async () => {
      prediction.value = "5";
      prediction.dispatchEvent(new window.Event("change", { bubbles: true }));
    });
    const review = '.questions details:last-child input[type="date"][min="2027-01-09"]';
    for (const day of ["2027-01-03", "", "2027-01-08"]) {
      await change(review, day);
      expect(host.textContent).not.toContain("Review on");
      expect(host.textContent).not.toContain("Prediction missed");
      expect(editor.textContent).toContain("Choose a review date on or after 2027-01-09.");
      expect(button("Save question")!.disabled).toBe(true);
      expect(button("Download question JSON")?.disabled ?? true).toBe(true);
      expect(host.querySelectorAll(".question-proof code").length).toBe(0);
    }
    await change(review, "2027-01-09");
    expect(host.textContent).toContain("Review on 2027-01-09");
    expect(button("Download question JSON")!.disabled).toBe(false);
    const readPlan = () =>
      planFromFile(host.querySelector(".question-proof code")!.textContent, "2027-01-10");
    expect(readPlan()).toMatchObject({
      recorded: "2027-01-01",
      start: "2027-01-02",
      review: "2027-01-09",
      expected: 5,
    });
    await act(async () => button("Save question")!.click());
    await act(async () => root.render(<Replay {...props} today="2027-01-10" />));
    expect(button("Download question JSON")!.disabled).toBe(false);
    expect(readPlan()).toMatchObject({ recorded: "2027-01-01", expected: 5 });
  } finally {
    await close();
  }
});
