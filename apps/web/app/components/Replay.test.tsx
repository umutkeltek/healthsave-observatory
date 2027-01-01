import { expect, test } from "bun:test";
import { Window } from "happy-dom";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";

import { Replay } from "./Replay";
import { replayDates, type Track } from "../lib/replay";

const dates = replayDates("2026-11-01");
const track: Track = {
  id: "activity.steps", name: "Steps", unit: "count", source: "First watch", scope: "phone_day_total",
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
  expect(html).toContain("Sources disagree");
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
