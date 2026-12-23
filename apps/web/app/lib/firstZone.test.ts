// A server without a saved time zone cut every day at midnight in London until
// somebody found the setting. The first visit now saves the browser's zone.
import { afterEach, beforeEach, expect, test } from "bun:test";

import { saveFirstTimeZoneAction, updateAnalyticalTimeAction } from "./actions";
import { FIRST_ZONE_COOKIE, isHomeZone } from "./firstZone";
import { DEFAULT_OWNER_ID, PARTICIPANT_COOKIE } from "./participants";
import { inAction } from "./testRequest";
import { clearSwrCache } from "./ttlCache";

const PARTICIPANT = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const realFetch = globalThis.fetch;
let writes: { url: string; method?: string; headers: Record<string, string>; body: unknown }[] = [];
let answer: () => Response;

beforeEach(() => {
  clearSwrCache();
  writes = [];
  answer = () => Response.json({ time_zone: "Asia/Kolkata", day_boundary_minutes: 0, revision: 1 });
  globalThis.fetch = (async (url: string, init: RequestInit = {}) => {
    if (String(url).endsWith("/api/v2/owners")) {
      return Response.json({ owners: [{ id: DEFAULT_OWNER_ID, is_default: true }, { id: PARTICIPANT, is_default: false }], count: 2 });
    }
    writes.push({ url: String(url), method: init.method, headers: init.headers as Record<string, string>, body: JSON.parse(String(init.body)) });
    return answer();
  }) as typeof fetch;
});
afterEach(() => {
  globalThis.fetch = realFetch;
  clearSwrCache();
});

test("the browser's zone is saved from midnight, and only while none is saved", async () => {
  const { set, refreshed } = await inAction("", () => saveFirstTimeZoneAction("Asia/Kolkata"));
  expect(writes).toHaveLength(1);
  expect(writes[0].method).toBe("PUT");
  expect(writes[0].headers["If-None-Match"]).toBe("*");
  expect(writes[0].body).toEqual({ time_zone: "Asia/Kolkata", day_boundary_minutes: 0 });
  expect(set).toEqual({ [FIRST_ZONE_COOKIE]: "Asia/Kolkata" });
  expect(refreshed).toEqual(["/layout"]);
});

test("a zone somebody saved before wins, without a note or an error", async () => {
  answer = () => Response.json({ detail: "a time zone is already saved" }, { status: 412 });
  const { set, refreshed } = await inAction("", () => saveFirstTimeZoneAction("Asia/Kolkata"));
  expect(set).toEqual({});
  expect(refreshed).toEqual(["/layout"]);
});

test("a server that refuses the change leaves the page as it is", async () => {
  answer = () => Response.json({ detail: "forbidden" }, { status: 403 });
  expect(await inAction("", () => saveFirstTimeZoneAction("Asia/Kolkata"))).toEqual({ set: {}, refreshed: [] });
});

test("a participant's view saves nothing", async () => {
  const cookie = `${PARTICIPANT_COOKIE}=${PARTICIPANT}`;
  const { set } = await inAction(cookie, () => saveFirstTimeZoneAction("Asia/Kolkata"));
  expect(writes).toEqual([]);
  expect(set[FIRST_ZONE_COOKIE]).toBeUndefined();
});

test("a zone changed in Settings refreshes every page, not four of them", async () => {
  const { refreshed } = await inAction("", () => updateAnalyticalTimeAction({ time_zone: "UTC", day_boundary_minutes: 0 }));
  expect(writes[0].headers["If-None-Match"]).toBeUndefined();
  expect(refreshed).toEqual(["/layout"]);
});

test("a browser that reports UTC names no home", () => {
  for (const zone of ["UTC", "GMT", "Etc/UTC", "Etc/GMT", "Etc/GMT+3", "", undefined]) expect(isHomeZone(zone)).toBe(false);
  for (const zone of ["Europe/Istanbul", "Asia/Calcutta", "America/Los_Angeles", "Europe/London"]) expect(isHomeZone(zone)).toBe(true);
});
