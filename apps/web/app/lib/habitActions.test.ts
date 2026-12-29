import { afterEach, beforeEach, expect, test } from "bun:test";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { markHabitDayAction, startHabitTestAction, stopHabitTestAction, triggerAnalysisAction } from "./actions";
import { refreshNote } from "./checks";
import { inRequest } from "./testRequest";
import { clearSwrCache } from "./ttlCache";
import { resetWebAuthStoreForTests } from "./webAuthStore.server";

const LOCALE = "locale=pt-BR";
const words = { habit: "tea", label_with: "tea", label_without: "coffee", outcome_metric_id: "sleep.duration" };
const real = {
  fetch: globalThis.fetch,
  password: process.env.WEB_PASSWORD,
  file: process.env.WEB_AUTH_FILE,
  locales: process.env.HEALTHSAVE_EXPERIMENTAL_LOCALES,
};
const restore = (name: string, value: string | undefined) => {
  if (value === undefined) delete process.env[name];
  else process.env[name] = value;
};
let dir = "";
let answer: () => Response;

beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), "hs-habit-"));
  process.env.WEB_AUTH_FILE = join(dir, "web-auth.json");
  delete process.env.WEB_PASSWORD;
  process.env.HEALTHSAVE_EXPERIMENTAL_LOCALES = "1";
  clearSwrCache();
  globalThis.fetch = (async () => answer()) as unknown as typeof fetch;
});
afterEach(() => {
  globalThis.fetch = real.fetch;
  restore("WEB_PASSWORD", real.password);
  restore("WEB_AUTH_FILE", real.file);
  restore("HEALTHSAVE_EXPERIMENTAL_LOCALES", real.locales);
  resetWebAuthStoreForTests();
  rmSync(dir, { recursive: true, force: true });
});

const offline = () => {
  throw new TypeError("fetch failed");
};

test("a server that is off is told in words, never as a path or an error name", async () => {
  answer = offline;
  expect(await inRequest("", () => startHabitTestAction(words))).toEqual({
    ok: false,
    error: "Could not start the test. The server did not answer. Try again in a minute.",
  });
  expect((await inRequest("", () => markHabitDayAction("1", "2026-12-09", true))).error).toBe(
    "Could not save this. The server did not answer. Try again in a minute.",
  );
  expect((await inRequest(LOCALE, () => stopHabitTestAction("1"))).error).toBe(
    "Não foi possível interromper o teste. O servidor não respondeu. Tente de novo em um minuto.",
  );
});

test("a server error without a sentence shows the page's own words, a refusal its reason", async () => {
  answer = () => new Response("", { status: 500 });
  expect((await inRequest("", () => startHabitTestAction(words))).error).toBe("Could not start the test.");
  answer = () => Response.json({ detail: [{ loc: ["body", "habit"], msg: "too long" }] }, { status: 422 });
  expect((await inRequest("", () => startHabitTestAction(words))).error).toBe("Could not start the test.");
  answer = () => Response.json({ detail: "A test is already running." }, { status: 409 });
  expect((await inRequest("", () => startHabitTestAction(words))).error).toBe("A test is already running.");
});

test("a check that got no answer keeps its short line", async () => {
  answer = offline;
  const result = await inRequest("", () => triggerAnalysisAction("recovery_check"));
  expect(result.ok).toBe(false);
  expect(refreshNote({ recovery: result }).text).toBe("Did not finish: recovery score. Try again in a minute.");
});
