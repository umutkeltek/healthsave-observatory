import { afterEach, beforeEach, expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";

import { ExperimentsListSection, HabitTestFormSection } from "../components/sections/ExperimentsSections";
import { FindingsEvidenceSection } from "../components/sections/FindingsSections";
import LabsPage from "../labs/page";
import { DEFAULT_OWNER_ID, PARTICIPANT_COOKIE } from "./participants";
import { inRequest } from "./testRequest";
import { clearSwrCache } from "./ttlCache";

const realFetch = globalThis.fetch;
const PARTICIPANT = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const OUTAGE = /unreachable|did not answer/i;
const PAGES = [
  () => ExperimentsListSection(),
  () => HabitTestFormSection({ preset: null }),
  () => FindingsEvidenceSection({}),
  () => LabsPage({ searchParams: Promise.resolve({}) }),
];

beforeEach(clearSwrCache);
afterEach(() => {
  globalThis.fetch = realFetch;
  clearSwrCache();
});

const html = async (cookie: string, page: () => Promise<React.ReactNode>) => renderToStaticMarkup(await inRequest(cookie, page));

test("with a participant selected these pages name the reason and do not call the server broken", async () => {
  globalThis.fetch = (async () => Response.json({ owners: [
    { id: DEFAULT_OWNER_ID, is_default: true },
    { id: PARTICIPANT, is_default: false },
  ], count: 2 })) as unknown as typeof fetch;
  for (const page of PAGES) {
    const shown = await html(`${PARTICIPANT_COOKIE}=${PARTICIPANT}`, page);
    expect(shown).toContain("Switch to the primary person");
    expect(shown).not.toMatch(OUTAGE);
  }
});

test("a server that is really off is still named for the primary person", async () => {
  globalThis.fetch = (async () => { throw new TypeError("fetch failed"); }) as unknown as typeof fetch;
  for (const page of PAGES) {
    const shown = await html("", page);
    expect(shown).toMatch(OUTAGE);
    expect(shown).not.toContain("Switch to the primary person");
  }
});
