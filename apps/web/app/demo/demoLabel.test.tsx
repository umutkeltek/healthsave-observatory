import { afterEach, beforeEach, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";

import { inRequest } from "../lib/testRequest";
import { clearSwrCache } from "../lib/ttlCache";
import DemoToday from "./page";
import { HRV_30D } from "./ReplayDemo";

// The test's own server, which has no data. Without it the page asked the real
// localhost:8000: a stack running there changed the page, and with none the
// failed read stayed in the cache for the next test file.
const realFetch = globalThis.fetch;
beforeEach(() => {
  clearSwrCache();
  globalThis.fetch = (async () => Response.json({ detail: "no data" }, { status: 503 })) as unknown as typeof fetch;
});
afterEach(() => {
  globalThis.fetch = realFetch;
  clearSwrCache();
});

test("the demo says its numbers are samples before the first number, even with no data on the server", async () => {
  const html = renderToStaticMarkup(await inRequest("", () => DemoToday()));
  const label = html.indexOf("Sample data. These are not your readings.");
  expect(label).toBeGreaterThan(-1);
  expect(label).toBeLessThan(html.indexOf("recovery-score"));
  expect(html).not.toContain("Live data is available.");
});

test("the demo Replay shows steps, sleep, resting heart rate and HRV", async () => {
  const html = renderToStaticMarkup(await inRequest("", () => DemoToday()));
  const replay = html.slice(html.indexOf('id="replay"'), html.indexOf("today-grid"));
  for (const name of ["Steps", "Sleep Duration", "Resting Heart Rate", "HRV · SDNN"]) expect(replay).toContain(name);
  expect(replay).toContain("63 → 47");
});

test("the demo's HRV finding and average steps match its charts", async () => {
  const html = renderToStaticMarkup(await inRequest("", () => DemoToday()));
  expect(html).toContain("46 ms. Your usual range is 55 to 71 ms.");
  expect(html).toContain("63 → 47");
  const before = HRV_30D.slice(0, -1);
  const usual = before.reduce((a, b) => a + b) / before.length;
  const change = Math.round((HRV_30D[HRV_30D.length - 1] / usual - 1) * 100);
  expect(html).toContain(`<span class="contrib-val down">−${-change}%</span>`);
  const week = [9130, 10120, 7760, 4930, 11550, 9700, 8450];
  expect(html).toContain(`<strong>${Math.round(week.reduce((a, b) => a + b) / 7).toLocaleString("en-US")}</strong> steps`);
});

test("the demo's score bars have a width and its sleep card keeps one column", () => {
  const css = readFileSync(new URL("../globals.css", import.meta.url), "utf8");
  expect(css).toMatch(/\.contrib-fill \{\s*display: block;/);
  expect(css).toMatch(/\.card\.col-7 > \.sleep-hero-main \{\s*grid-template-columns: minmax\(0, 1fr\);/);
});
