import { expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";

import { inRequest } from "../lib/testRequest";
import DemoToday from "./page";

test("the demo says its numbers are samples before the first number, even with no data on the server", async () => {
  const html = renderToStaticMarkup(await inRequest("", () => DemoToday()));
  const label = html.indexOf("Sample data. These are not your readings.");
  expect(label).toBeGreaterThan(-1);
  expect(label).toBeLessThan(html.indexOf("recovery-score"));
  expect(html).not.toContain("Live data is available.");
});
