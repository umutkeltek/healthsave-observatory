// A form sent before the page's scripts have loaded is answered by the server
// with the whole page. React then asks the server action for its signature and
// waits for the action's bound values. An action made anew on every render
// makes it wait again each time, so the page never finishes.

import { expect, test } from "bun:test";
import { renderToReadableStream } from "react-dom/server";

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
  action.$$FORM_ACTION = () => ({ name: "$ACTION_ID_test", method: "POST", encType: "multipart/form-data", data: null });
  action.$$IS_SIGNATURE_EQUAL = () => {
    if (!known) throw waiting;
    return false;
  };
  action.bind = (() => {
    bindings += 1;
    if (bindings > 50) throw new Error("the page keeps making new actions");
    return reference();
  }) as never;
  return action;
}

test("the server finishes the page after a form sent without scripts", async () => {
  bindings = 0;
  const failures: unknown[] = [];
  const stream = await renderToReadableStream(<HealthAgeForm action={reference()} savedZone="Europe/Istanbul" />, {
    formState: [{}, "key", "id", 1] as never,
    onError: (error: unknown) => { failures.push(error); },
  });
  const html = await new Response(stream).text();
  expect(failures).toEqual([]);
  expect(html).toContain("Your age");
  expect(bindings).toBeLessThan(5);
});
