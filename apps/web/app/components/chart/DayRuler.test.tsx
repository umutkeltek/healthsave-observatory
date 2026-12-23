import { expect, test } from "bun:test";
import { Window } from "happy-dom";
import { act } from "react";
import { createRoot } from "react-dom/client";

import { DayRuler, DayScrub, ScrubAnswer } from "./DayRuler";
import { buildScrubSeries, calendarDays } from "./dayScrub";

const days = (today: string, readings: Record<string, number>) =>
  buildScrubSeries({
    dates: calendarDays(today, 3),
    readings: Object.entries(readings).map(([date, value]) => ({ date, value })),
    band: null,
    unit: "ms",
    format: (value) => value.toFixed(0),
  });

test("the ruler follows the newest day until a day is picked, and then keeps that day", async () => {
  const window = new Window();
  Object.assign(globalThis, { window, document: window.document, ResizeObserver: window.ResizeObserver, IS_REACT_ACT_ENVIRONMENT: true });
  const host = window.document.createElement("div");
  const root = createRoot(host as never);
  const show = async (series: ReturnType<typeof days>) => {
    await act(async () => root.render(<DayScrub series={series}><DayRuler label="Day" /><ScrubAnswer /></DayScrub>));
    return host.querySelector(".scrub-answer")?.textContent;
  };
  const readings = { "2026-11-14": 58, "2026-11-15": 60 };
  const newer = { ...readings, "2026-11-16": 64 };
  try {
    expect(await show(days("2026-11-15", readings))).toStartWith("60 ms on Sun, Nov 15");
    expect(await show(days("2026-11-16", readings))).toStartWith("60 ms on Sun, Nov 15");
    expect(await show(days("2026-11-16", newer))).toStartWith("64 ms on Mon, Nov 16");
    const home = new window.KeyboardEvent("keydown", { key: "Home", bubbles: true });
    await act(async () => host.querySelector("[role=slider]")!.dispatchEvent(home));
    expect(await show(days("2026-11-16", newer))).toStartWith("58 ms on Sat, Nov 14");
    expect(await show(days("2026-11-15", readings))).toStartWith("58 ms on Sat, Nov 14");
    expect(await show(days("2026-11-17", newer))).toStartWith("64 ms on Mon, Nov 16");
  } finally {
    await act(async () => root.unmount());
    for (const key of ["window", "document", "ResizeObserver", "IS_REACT_ACT_ENVIRONMENT"]) Reflect.deleteProperty(globalThis, key);
    await window.happyDOM.close();
  }
});
