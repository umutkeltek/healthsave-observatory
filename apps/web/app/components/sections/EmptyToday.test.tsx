import { expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";

import { inRequest } from "../../lib/testRequest";
import { EmptyToday } from "./TodaySections";

test("a new dashboard offers pairing and explains the sync limits", async () => {
  const html = renderToStaticMarkup(await inRequest("", () => EmptyToday({ state: "empty" })));
  expect(html.match(/href="\/settings\/pair"/g)).toHaveLength(1);
  expect(html).toContain("Pair a phone");
  expect(html).toMatch(/last 7 days.*free/i);
  expect(html).toMatch(/whole history and automatic sync need Pro/);
  expect(html).not.toContain("Server Sync");
});

test("a connection failure does not ask the user to pair again", async () => {
  const html = renderToStaticMarkup(await EmptyToday({ state: "unreachable" }));
  expect(html).not.toContain("/settings/pair");
});
