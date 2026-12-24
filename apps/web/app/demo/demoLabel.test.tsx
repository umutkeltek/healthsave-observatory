import { afterEach, beforeEach, expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";

import { inRequest } from "../lib/testRequest";
import { clearSwrCache } from "../lib/ttlCache";
import DemoToday from "./page";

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
