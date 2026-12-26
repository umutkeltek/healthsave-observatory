// A form sent before the page's scripts have loaded is answered by the server
// with the whole page. React then asks the server action for its signature and
// waits for the action's bound values. An action made anew on every render
// makes it wait again each time, so the page never finishes.

import { expect, test } from "bun:test";
import { renderToReadableStream } from "react-dom/server";

import type { HealthAgeSummary } from "../lib/api";
import type { HealthAgeFormState } from "./actions";
import { HealthAgeForm } from "./HealthAgeForm";

type Reference = ((...args: unknown[]) => Promise<HealthAgeFormState>) & {
  $$FORM_ACTION: () => object;
  $$IS_SIGNATURE_EQUAL: () => boolean;
};

let bindings = 0;

// Behaves like a server action in the browser bundle: its bound values are
// known one tick after the first question, and `bind` gives a new action.
function reference(): Reference {
  let known = false;
  const waiting = Promise.resolve().then(() => { known = true; });
  const action = (async () => ({})) as unknown as Reference;
  action.$$FORM_ACTION = () => ({ name: "$ACTION_ID_test", method: "POST", encType: "multipart/form-data", data: new FormData() });
  action.$$IS_SIGNATURE_EQUAL = () => {
    if (!known) throw waiting;
    return true;
  };
  action.bind = (() => {
    bindings += 1;
    if (bindings > 50) throw new Error("the page keeps making new actions");
    return reference();
  }) as never;
  return action;
}

const summary: HealthAgeSummary = {
  health_age: 38.1398,
  future_age: null,
  habits: { resting_heart_rate: 59.5, steps: 9015, sleep_hours: 7.016666666666667, cardio_minutes: 200.20000000000002 },
  days: { resting_heart_rate: 30, steps: 30, sleep_hours: 30, cardio_minutes: 30 },
  parts: {},
  missing: [],
  used_source_names: false,
  writer_backfill_needed: false,
  writer_match_ambiguous: false,
  daily_totals_need_backfill: [],
  cardio_sync_coverage: "included",
  time_zone: "Europe/Istanbul",
};

async function page(sent?: [HealthAgeFormState, string]): Promise<string> {
  const failures: unknown[] = [];
  const stream = await renderToReadableStream(<HealthAgeForm action={reference()} savedZone="Europe/Istanbul" />, {
    formState: (sent ? [...sent, "id", 1] : null) as never,
    onError: (error: unknown) => { failures.push(error); },
  });
  const html = await new Response(stream).text();
  expect(failures).toEqual([]);
  return html;
}

test("a form sent before the scripts have loaded gets the whole page with its answer", async () => {
  bindings = 0;
  const key = (await page()).match(/name="\$ACTION_KEY" value="([^"]+)"/)?.[1] ?? "";
  const html = await page([{ inputs: { age: 40 }, summary }, key]);
  expect(html).toContain("38.1 years");
  expect(html).toContain('placeholder="9015"');
  expect(html).toContain('placeholder="7.02"');
  expect(html).toContain('placeholder="200.2"');
  expect(bindings).toBeLessThan(5);
});
