import { afterEach, beforeEach, expect, spyOn, test } from "bun:test";
import { Window } from "happy-dom";
import { PathnameContext } from "next/dist/shared/lib/hooks-client-context.shared-runtime";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";

import * as actions from "../lib/actions";
import { FIRST_ZONE_COOKIE } from "../lib/firstZone";
import { DEFAULT_OWNER_ID, PARTICIPANT_COOKIE } from "../lib/participants";
import { inRequest } from "../lib/testRequest";
import { clearSwrCache } from "../lib/ttlCache";
import { FirstTimeZone, FirstTimeZoneNote } from "./FirstTimeZone";
import { SaveBrowserZone } from "./SaveBrowserZone";

const PARTICIPANT = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const realFetch = globalThis.fetch;
let setting: { time_zone: string; day_boundary_minutes: number; revision: number } | null;

beforeEach(() => {
  clearSwrCache();
  setting = { time_zone: "UTC", day_boundary_minutes: 240, revision: 0 };
  globalThis.fetch = (async (url: string) =>
    String(url).endsWith("/api/v2/owners")
      ? Response.json({ owners: [{ id: DEFAULT_OWNER_ID, is_default: true }, { id: PARTICIPANT, is_default: false }], count: 2 })
      : setting
        ? Response.json(setting)
        : new Response("", { status: 500 })) as typeof fetch;
});
afterEach(() => {
  globalThis.fetch = realFetch;
  clearSwrCache();
});

test("the zone is asked for only while none was ever saved", async () => {
  expect((await inRequest("", FirstTimeZone))?.type).toBe(SaveBrowserZone);

  for (const saved of [{ time_zone: "UTC", day_boundary_minutes: 0, revision: 1 }, { time_zone: "Asia/Tokyo", day_boundary_minutes: 240, revision: 3 }, null]) {
    clearSwrCache();
    setting = saved;
    expect(await inRequest("", FirstTimeZone)).toBeNull();
  }
});

test("a participant's view does not save a zone for the house", async () => {
  expect(await inRequest(`${PARTICIPANT_COOKIE}=${PARTICIPANT}`, FirstTimeZone)).toBeNull();
});

test("Today says once which midnight counts, while that is still the setting", async () => {
  const cookie = `${FIRST_ZONE_COOKIE}=${encodeURIComponent("Europe/Istanbul")}`;
  setting = { time_zone: "Europe/Istanbul", day_boundary_minutes: 0, revision: 1 };
  const html = renderToStaticMarkup(await inRequest(cookie, FirstTimeZoneNote));
  expect(html.replace(/<[^>]+>/g, "")).toBe("Days now start at midnight in Europe/Istanbul. Change it in Settings.");
  expect(html).toContain('href="/settings"');
  expect(await inRequest("", FirstTimeZoneNote)).toBeNull();

  for (const changed of [{ time_zone: "Asia/Tokyo", day_boundary_minutes: 0, revision: 2 }, { time_zone: "Europe/Istanbul", day_boundary_minutes: 240, revision: 2 }]) {
    clearSwrCache();
    setting = changed;
    expect(await inRequest(cookie, FirstTimeZoneNote)).toBeNull();
  }
});

async function visit(browserZone: string, paths: string[]): Promise<string[]> {
  const window = new Window();
  Object.assign(globalThis, { window, document: window.document, IS_REACT_ACT_ENVIRONMENT: true });
  const root = createRoot(window.document.createElement("div") as never);
  const save = spyOn(actions, "saveFirstTimeZoneAction").mockResolvedValue(undefined);
  const options = Intl.DateTimeFormat().resolvedOptions();
  const browser = spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions").mockReturnValue({ ...options, timeZone: browserZone });
  try {
    for (const path of paths) {
      await act(async () => root.render(<PathnameContext.Provider value={path}><SaveBrowserZone /></PathnameContext.Provider>));
    }
    return save.mock.calls.map(([zone]) => zone);
  } finally {
    await act(async () => root.unmount());
    save.mockRestore();
    browser.mockRestore();
    for (const key of ["window", "document", "IS_REACT_ACT_ENVIRONMENT"]) Reflect.deleteProperty(globalThis, key);
    await window.happyDOM.close();
  }
}

test("the browser saves its zone once, never from the demo and never UTC", async () => {
  expect(await visit("Asia/Kolkata", ["/", "/sleep", "/"])).toEqual(["Asia/Kolkata"]);
  expect(await visit("Asia/Kolkata", ["/demo"])).toEqual([]);
  expect(await visit("Asia/Kolkata", ["/demo", "/"])).toEqual(["Asia/Kolkata"]);
  expect(await visit("UTC", ["/"])).toEqual([]);
});

test("a browser that still says Calcutta or Kiev saves the name the server knows", async () => {
  expect(await visit("Asia/Calcutta", ["/"])).toEqual(["Asia/Kolkata"]);
  expect(await visit("Europe/Kiev", ["/"])).toEqual(["Europe/Kyiv"]);
});
