import { afterEach, beforeEach, expect, test } from "bun:test";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { forgetMessageDestinationAction, saveMessagesAction, sendTestMessageAction } from "./actions";
import type { MessagesView } from "./api";
import { messagesLeave } from "./load";
import { answerText, chosenMessages, deliveredText, problemText, weekdayName } from "./messages";
import { pageText } from "./pageText";
import { DEFAULT_OWNER_ID, PARTICIPANT_COOKIE } from "./participants";
import { inRequest } from "./testRequest";
import { clearSwrCache } from "./ttlCache";
import { resetWebAuthStoreForTests } from "./webAuthStore.server";

const PARTICIPANT = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const LOCALE = "locale=pt-BR";
const pt = pageText("pt-BR");
const settings = {
  weekly_note: true, feed_reminder: true, habit_line: true, include_numbers: false,
  note_weekday: 6, note_hour: 18, dashboard_url: null,
};
const view: MessagesView = {
  can_store_destination: true,
  destination: { kind: "ntfy", hint: "ntfy.sh/••••9xk2", readable: true },
  settings,
  time_zone: "Europe/Istanbul",
  next_note_at: "2026-12-27T15:00:00Z",
  last_delivered: null,
  problem: null,
};

const real = { fetch: globalThis.fetch, warn: console.warn, password: process.env.WEB_PASSWORD, file: process.env.WEB_AUTH_FILE, locales: process.env.HEALTHSAVE_EXPERIMENTAL_LOCALES };
let dir = "";
let asked: { method: string; path: string; body: string }[];
let answers: Record<string, () => Response>;

beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), "hs-messages-"));
  process.env.WEB_AUTH_FILE = join(dir, "web-auth.json");
  delete process.env.WEB_PASSWORD;
  process.env.HEALTHSAVE_EXPERIMENTAL_LOCALES = "1";
  console.warn = () => {};
  clearSwrCache();
  asked = [];
  answers = {
    "GET /api/v2/owners": () =>
      Response.json({ owners: [{ id: DEFAULT_OWNER_ID, is_default: true }, { id: PARTICIPANT, is_default: false }], count: 2 }),
    "GET /api/v2/messages": () => Response.json(view),
    "PUT /api/v2/messages": () => Response.json(view),
    "DELETE /api/v2/messages/destination": () => Response.json({ ...view, destination: null }),
    "POST /api/v2/messages/test": () => Response.json({ delivered: true, answer: null }),
  };
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    const [method, path] = [init?.method ?? "GET", new URL(String(url)).pathname];
    asked.push({ method, path, body: String(init?.body ?? "") });
    return answers[`${method} ${path}`]?.() ?? Response.json({ detail: "not there" }, { status: 404 });
  }) as typeof fetch;
});

afterEach(async () => {
  await resetWebAuthStoreForTests();
  rmSync(dir, { recursive: true, force: true });
  globalThis.fetch = real.fetch;
  console.warn = real.warn;
  clearSwrCache();
  for (const [key, value] of [
    ["WEB_PASSWORD", real.password],
    ["WEB_AUTH_FILE", real.file],
    ["HEALTHSAVE_EXPERIMENTAL_LOCALES", real.locales],
  ] as const) {
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
  }
});

const calls = () => asked.filter(({ path }) => path.includes("/messages")).map(({ method, path }) => `${method} ${path}`);

test("a failed send says the day and what the service answered", () => {
  const problem = { kind: "weekly", due_on: "2026-12-20", answer: "401 Unauthorized", next_try_at: null } as const;
  expect(problemText(problem)).toBe(
    "Your weekly note could not be sent on Sunday, December 20. The service answered: 401 Unauthorized",
  );
  expect(problemText({ ...problem, kind: "gap", answer: "No answer in time." })).toBe(
    "The reminder that your phone stopped sending could not be sent on Sunday, December 20. No answer in time.",
  );
  expect(problemText({ ...problem, kind: "habit", answer: null })).toBe(
    "The line about your habit test could not be sent on Sunday, December 20.",
  );
});

test("the server's own findings are translated, the other service's words are not", () => {
  expect(answerText("No answer in time.", pt)).toBe("Sem resposta a tempo.");
  expect(answerText("Sleep", pt)).toBe("O serviço respondeu: Sleep");
  expect(answerText("No answer in time. The message may have arrived.", pt)).toBe(
    "Sem resposta a tempo. A mensagem pode ter chegado.",
  );
  expect(answerText("404 Not Found. The message may have arrived.")).toBe(
    "The service answered: 404 Not Found. The message may have arrived.",
  );
});

test("days and hours are told in the saved time zone", () => {
  expect([0, 6].map((day) => weekdayName(day))).toEqual(["Monday", "Sunday"]);
  expect(weekdayName(6, pt)).toBe("domingo");
  // English Intl patterns join the date and time with either a comma or "at".
  expect(deliveredText({ kind: "weekly", delivered_at: "2026-12-20T21:30:00Z" }, "Europe/Istanbul")).toMatch(
    /^The service took the last weekly note on Monday, Dec 21(?:, | at )00:30\.$/,
  );
  expect(chosenMessages({ ...settings, feed_reminder: false })).toEqual([
    "One note a week: Sunday, 18:00",
    "One line on the day a habit test changes sides",
  ]);
});

test("a new destination is saved and tested in one step, changed switches are only saved", async () => {
  const destination = { kind: "ntfy", fields: { topic: "observatory-secret", token: "tk_very_secret" } };
  const result = await inRequest("", () => saveMessagesAction({ ...settings, destination }));
  expect(result).toEqual({ ok: true, saved: true, test: { delivered: true, answer: null } });
  expect(JSON.parse(asked.find(({ method }) => method === "PUT")!.body).destination).toEqual(destination);
  expect(calls()).toEqual(["PUT /api/v2/messages", "POST /api/v2/messages/test"]);

  asked = [];
  expect(await inRequest("", () => saveMessagesAction(settings))).toEqual({ ok: true, saved: true });
  expect(calls()).toEqual(["PUT /api/v2/messages"]);
});

test("a saved destination stays saved when its test cannot run", async () => {
  answers["POST /api/v2/messages/test"] = () =>
    Response.json({ detail: "One test in 10 seconds. Wait a moment and send it again." }, { status: 429 });
  const destination = { kind: "ntfy", fields: { topic: "observatory-secret" } };
  expect(await inRequest("", () => saveMessagesAction({ ...settings, destination }))).toEqual({
    ok: false,
    saved: true,
    error: "One test in 10 seconds. Wait a moment and send it again.",
  });
});

test("a refusal is a sentence in the person's language, never a list for programs", async () => {
  const refuse = (detail: unknown) => {
    answers["PUT /api/v2/messages"] = () => Response.json({ detail }, { status: 422 });
  };
  refuse("A password is only sent over an encrypted connection.");
  expect(await inRequest(LOCALE, () => saveMessagesAction(settings))).toEqual({
    ok: false,
    error: "Uma senha só é enviada por uma conexão criptografada.",
  });
  expect((await inRequest("", () => saveMessagesAction(settings))).error).toBe(
    "A password is only sent over an encrypted connection.",
  );
  refuse([{ loc: ["body", "note_hour"], msg: "Input should be less than or equal to 23" }]);
  expect((await inRequest("", () => saveMessagesAction(settings))).error).toBe("Could not save.");
  expect((await inRequest(LOCALE, () => saveMessagesAction(settings))).error).toBe("Não foi possível salvar.");
});

test("a server that does not answer is told in words", async () => {
  answers["POST /api/v2/messages/test"] = () => {
    throw new TypeError("fetch failed");
  };
  answers["DELETE /api/v2/messages/destination"] = () => new Response("", { status: 500 });
  const sent = await inRequest("", sendTestMessageAction);
  expect(sent).toEqual({ ok: false, error: "The server did not finish the test." });
  expect(await inRequest("", forgetMessageDestinationAction)).toEqual({ ok: false, error: "Could not remove it." });
});

test("whether messages leave: only with a destination and one kind switched on", async () => {
  const leaves = (cookie = "") => {
    clearSwrCache();
    return inRequest(cookie, messagesLeave);
  };
  const answer = (part: Partial<MessagesView>) => {
    answers["GET /api/v2/messages"] = () => Response.json({ ...view, ...part });
  };
  expect(await leaves()).toBe(true);
  answer({ destination: null });
  expect(await leaves()).toBe(false);
  answer({ settings: { ...settings, weekly_note: false, feed_reminder: false, habit_line: false } });
  expect(await leaves()).toBe(false);

  answers["GET /api/v2/messages"] = () => new Response("", { status: 500 });
  expect(await leaves()).toBeNull();
  delete answers["GET /api/v2/messages"];
  expect(await leaves()).toBe(false);
  expect(await leaves(`${PARTICIPANT_COOKIE}=${PARTICIPANT}`)).toBe(false);
});
