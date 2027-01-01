import { afterEach, beforeEach, describe, expect, spyOn, test } from "bun:test";
import { Window } from "happy-dom";
import { AppRouterContext } from "next/dist/shared/lib/app-router-context.shared-runtime";
import { act, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";

import * as actions from "../lib/actions";
import type { MessagesView, Privacy } from "../lib/api";
import { postureChip } from "../lib/load";
import { DEFAULT_OWNER_ID, PARTICIPANT_COOKIE } from "../lib/participants";
import { inRequest } from "../lib/testRequest";
import { clearSwrCache } from "../lib/ttlCache";
import { I18nProvider } from "./I18nProvider";
import { MessageProblemNote } from "./MessageProblemNote";
import { MessagesSettingsForm } from "./MessagesSettings";
import { PrivacySection } from "./sections/PrivacySections";
import { MessagesSection } from "./sections/MessagesSection";
import { vaultReceipt } from "./sections/TodaySections";

const PARTICIPANT = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const NOT_SET_UP: MessagesView = {
  can_store_destination: true,
  destination: null,
  settings: {
    weekly_note: true, feed_reminder: true, habit_line: true, include_numbers: false,
    note_weekday: 6, note_hour: 18, dashboard_url: null,
  },
  time_zone: "Europe/Istanbul",
  next_note_at: null,
  last_delivered: null,
  problem: null,
};
const SET_UP: MessagesView = {
  ...NOT_SET_UP,
  destination: { kind: "telegram", hint: "••••7Qx2", readable: true },
  next_note_at: "2026-12-27T15:00:00Z",
  last_delivered: { kind: "weekly", delivered_at: "2026-12-20T15:00:05Z" },
};
const FAILED: MessagesView = {
  ...SET_UP,
  problem: { kind: "weekly", due_on: "2026-12-20", answer: "Bad Request: chat not found", next_try_at: null },
};
const LOCAL = { provider: "ollama", is_local: true, cloud_active: false, egress: [] } as unknown as Privacy;
const router = { refresh() {}, push() {}, replace() {}, back() {}, forward() {}, prefetch() {} } as never;

const real = { fetch: globalThis.fetch, warn: console.warn, locales: process.env.HEALTHSAVE_EXPERIMENTAL_LOCALES };
let view: MessagesView | null;

beforeEach(() => {
  clearSwrCache();
  console.warn = () => {};
  view = NOT_SET_UP;
  // Portuguese needs no setting.
  delete process.env.HEALTHSAVE_EXPERIMENTAL_LOCALES;
  globalThis.fetch = (async (url: string) => {
    const at = new URL(String(url));
    if (at.pathname === "/api/v2/owners")
      return Response.json({ owners: [{ id: DEFAULT_OWNER_ID, is_default: true }, { id: PARTICIPANT, is_default: false }], count: 2 });
    if (at.pathname === "/api/v2/privacy") return Response.json(LOCAL);
    if (at.pathname === "/api/v2/messages/preview")
      return Response.json({
        title: "Your week",
        lines: [at.searchParams.get("include_numbers") === "true" ? "Resting heart rate: 61 bpm" : "Resting heart rate was higher than usual."],
      });
    if (at.pathname === "/api/v2/messages" && view) return Response.json(view);
    return new Response("", { status: 500 });
  }) as typeof fetch;
});
afterEach(() => {
  globalThis.fetch = real.fetch;
  console.warn = real.warn;
  if (real.locales !== undefined) process.env.HEALTHSAVE_EXPERIMENTAL_LOCALES = real.locales;
  clearSwrCache();
});

const html = (node: ReactNode, locale: "en" | "pt-BR" = "en") =>
  renderToStaticMarkup(
    <AppRouterContext.Provider value={router}>
      <I18nProvider locale={locale} availableLocales={["en", "pt-BR"]}>{node}</I18nProvider>
    </AppRouterContext.Provider>,
  ).replaceAll("&#x27;", "'");
const words = (node: ReactNode, locale?: "en" | "pt-BR") => html(node, locale).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
const card = async (cookie = "") => words(await inRequest(cookie, MessagesSection));

describe("the card in Settings", () => {
  test("before anything is set up it shows the note and the six places it can go", async () => {
    const text = await card();
    expect(text).toContain("The note as it would go out today Your week Resting heart rate was higher than usual.");
    for (const name of ["ntfy", "Telegram", "E-mail", "Home Assistant", "Discord", "Another address"]) expect(text).toContain(name);
    expect(text).toContain("The clock in Europe/Istanbul.");
    expect(text).toContain("that service can read it");
    expect(text).not.toContain("Next note");
    expect(text).not.toContain("Send a test ");
  });

  test("without a key it says how to make one, and asks for no password", async () => {
    view = { ...NOT_SET_UP, can_store_destination: false };
    const out = html(await inRequest("", MessagesSection));
    expect(out).toContain("HDH_TOKEN_ENC_KEY");
    expect(out).toContain("docker compose exec api python -c");
    expect(out).not.toContain("mode-card");
    expect(out).toContain("The note as it would go out today");
  });

  test("set up, it says where, when the next note goes and when the last one was taken", async () => {
    view = SET_UP;
    const text = await card();
    expect(text).toContain("Telegram ••••7Qx2 Change Remove");
    expect(text).toMatch(/Next note: Sunday, Dec 27(?:, | at )18:00\b/);
    expect(text).toMatch(/The service took the last weekly note on Sunday, Dec 20(?:, | at )18:00\./);
    expect(text).toContain("Send a test");
  });

  test("a failed note is told with the answer, and whether the server tries again", async () => {
    view = FAILED;
    const told = "Your weekly note could not be sent on Sunday, December 20. The service answered: Bad Request: chat not found";
    expect(await card()).toContain(`${told} The server has stopped trying. Send a test to see whether it works again.`);
    view = { ...FAILED, problem: { ...FAILED.problem!, next_try_at: "2026-12-20T16:10:00Z" } };
    const retry = await card();
    expect(retry).toContain(`${told} The server tries again on`);
    expect(retry).toMatch(/The server tries again on Sunday, Dec 20(?:, | at )19:10\./);
  });

  test("a changed key asks for the destination again", async () => {
    view = { ...SET_UP, destination: { ...SET_UP.destination!, readable: false } };
    const text = await card();
    expect(text).toContain("can no longer open the saved destination (Telegram ••••7Qx2)");
    expect(text).toContain("Gotify, Matrix");
  });

  test("an unreadable state is not shown as an empty card, and a participant has none", async () => {
    view = null;
    expect(await card()).toBe("Messages The messages could not be read. Try again in a moment.");
    expect(await inRequest(`${PARTICIPANT_COOKIE}=${PARTICIPANT}`, MessagesSection)).toBeNull();
  });

  test("a Portuguese page says that the messages themselves are in English", async () => {
    view = FAILED;
    const text = words(await inRequest("locale=pt-BR", MessagesSection), "pt-BR");
    expect(text).toContain("A nota como ela sairia hoje");
    expect(text).toContain("Por enquanto, as mensagens são escritas em inglês.");
    expect(text).toContain("Não foi possível enviar sua nota semanal. Dia: domingo, 20 de dezembro. O serviço respondeu: Bad Request: chat not found");
    expect(await card()).not.toContain("written in English");
  });
});

describe("the form", () => {
  async function onPage(node: ReactNode, use: (page: ReturnType<typeof pageOf>) => Promise<void>) {
    const window = new Window();
    const element = window.document.createElement("div");
    Object.assign(globalThis, { window, document: window.document, IS_REACT_ACT_ENVIRONMENT: true });
    const root = createRoot(element as never);
    try {
      await act(async () => root.render(<AppRouterContext.Provider value={router}>{node}</AppRouterContext.Provider>));
      await use(pageOf(window, element as never));
    } finally {
      await act(async () => root.unmount());
      for (const key of ["window", "document", "IS_REACT_ACT_ENVIRONMENT"]) Reflect.deleteProperty(globalThis, key);
      await window.happyDOM.close();
    }
  }
  function pageOf(window: Window, element: HTMLElement) {
    const button = (label: string) => Array.from(element.querySelectorAll("button")).find((item) => item.textContent?.startsWith(label))!;
    const box = (label: string) =>
      Array.from(element.querySelectorAll("label")).find((item) => item.textContent?.startsWith(label))!.querySelector("input")!;
    return {
      element,
      button,
      box,
      click: (target: HTMLElement) => act(async () => target.click()),
      submit: () =>
        act(async () => {
          element.querySelector("form")!.dispatchEvent(new window.Event("submit", { bubbles: true, cancelable: true }) as never);
        }),
    };
  }
  const lines = { next: null, delivered: null, problem: null, retry: null };
  const previews = {
    plain: { title: "Your week", lines: ["Higher than usual."] },
    withNumbers: { title: "Your week", lines: ["61 bpm."] },
  };

  test("the numbers switch changes the example at once", () =>
    onPage(<MessagesSettingsForm view={NOT_SET_UP} lines={lines} previews={previews} />, async ({ element, box, click }) => {
      expect(element.querySelector("figure")!.textContent).toContain("Higher than usual.");
      await click(box("Include numbers"));
      expect(element.querySelector("figure")!.textContent).toContain("61 bpm.");
    }));

  test("ntfy starts with a name nobody can guess, and saving sends a test", async () => {
    const save = spyOn(actions, "saveMessagesAction").mockResolvedValue({
      ok: true, saved: true, test: { delivered: false, answer: "The server refused the connection." },
    });
    try {
      await onPage(<MessagesSettingsForm view={NOT_SET_UP} lines={lines} previews={previews} />, async (page) => {
        expect(page.button("Save and send a test").disabled).toBe(true);
        await page.click(page.button("ntfy"));
        const topic = page.element.querySelector<HTMLInputElement>('input[name="message-topic"]')!.value;
        expect(topic).toMatch(/^observatory-[a-z2-9]{14}$/);
        await page.submit();
        expect(save).toHaveBeenCalledWith({ ...NOT_SET_UP.settings, destination: { kind: "ntfy", fields: { topic } } });
        expect(page.element.textContent).toContain("Saved. The test did not go out. The server refused the connection.");
        expect(page.element.querySelector('input[name="message-topic"]')).toBeNull();
      });
    } finally {
      save.mockRestore();
    }
  });

  test("a refused password keeps what was typed, so that it can be corrected", async () => {
    const save = spyOn(actions, "saveMessagesAction").mockResolvedValue({ ok: false, error: "The chat is a number, or a channel's name with @." });
    try {
      await onPage(<MessagesSettingsForm view={NOT_SET_UP} lines={lines} previews={previews} />, async (page) => {
        await page.click(page.button("Telegram"));
        expect(page.element.querySelector<HTMLInputElement>('input[name="message-token"]')!.type).toBe("password");
        await page.submit();
        expect(page.element.textContent).toContain("The chat is a number, or a channel's name with @.");
        expect(page.element.querySelector('input[name="message-token"]')).not.toBeNull();
      });
    } finally {
      save.mockRestore();
    }
  });

  test("changing a switch later saves without touching the destination or sending anything", async () => {
    const save = spyOn(actions, "saveMessagesAction").mockResolvedValue({ ok: true, saved: true });
    try {
      await onPage(<MessagesSettingsForm view={SET_UP} lines={lines} previews={previews} />, async (page) => {
        await page.click(page.box("A reminder when my phone stops sending"));
        await page.submit();
        expect(save).toHaveBeenCalledWith({ ...SET_UP.settings, feed_reminder: false });
        expect(page.element.textContent).toContain("Saved.");
      });
    } finally {
      save.mockRestore();
    }
  });
});

describe("Today", () => {
  test("says a failed note only once the server has stopped trying", async () => {
    for (const quiet of [NOT_SET_UP, SET_UP, { ...FAILED, problem: { ...FAILED.problem!, next_try_at: "2026-12-20T16:10:00Z" } }, null]) {
      view = quiet;
      expect(await inRequest("", MessageProblemNote)).toBeNull();
    }
    view = FAILED;
    const note = await inRequest("", MessageProblemNote);
    expect(words(note)).toBe(
      "Your weekly note could not be sent on Sunday, December 20. The service answered: Bad Request: chat not found Send a test Messages in Settings",
    );
    expect(html(note)).toContain('href="/settings#messages"');
  });
});

describe("what leaves this server", () => {
  const privacyPage = async (cookie = "") => {
    clearSwrCache();
    return words(await inRequest(cookie, PrivacySection));
  };

  test("the Privacy page names where messages go, how often and what is in them", async () => {
    view = SET_UP;
    const text = await privacyPage();
    expect(text).toContain("Where to Telegram ••••7Qx2");
    expect(text).toContain("How often One note a week: Sunday, 18:00 · One reminder each time your phone stops sending · One line on the day a habit test changes sides");
    expect(text).toContain("How many things left your usual range, but not which ones");
    expect(text).toContain("Only the messages you asked for leave this host.");
    expect(text).not.toContain("No health data leaves this host");
    view = { ...SET_UP, settings: { ...SET_UP.settings, include_numbers: true } };
    expect(await privacyPage()).toContain("and their values, the names of your devices");
  });

  test("both cards of the page say the same, also in the minute after messages were turned on", async () => {
    expect(await privacyPage()).toContain("No health data leaves this host.");
    view = SET_UP;
    const text = words(await inRequest("", PrivacySection));
    expect(text).toContain("Where to Telegram ••••7Qx2");
    expect(text).toContain("Only the messages you asked for leave this host.");
  });

  test("without messages it still says that nothing leaves", async () => {
    const text = await privacyPage();
    expect(text).toContain("This server sends no messages.");
    expect(text).toContain("No health data leaves this host.");
  });

  test("when the messages cannot be read, nothing is promised", async () => {
    view = null;
    const text = await privacyPage();
    expect(text).toContain("The messages could not be read.");
    expect(text).not.toContain("No health data leaves this host");
    expect(await privacyPage(`${PARTICIPANT_COOKIE}=${PARTICIPANT}`)).not.toContain("Messages to you");
  });

  test("the header and Today's receipt do not claim more than is true", () => {
    const quiet = { provider: "disabled", is_local: true, cloud_active: false } as Privacy;
    const chip = (messages: boolean | null) => postureChip(quiet, undefined, messages).text;
    expect([false, true, null].map(chip)).toEqual(["on-host · no egress", "on-host · except your messages", "on-host"]);
    const seal = (messages: boolean | null) => vaultReceipt(LOCAL, null, undefined, messages).seal;
    expect([false, true, null].map(seal)).toEqual(["Stays local", "Only your messages leave", "Only your messages leave"]);
  });
});
