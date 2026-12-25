// The pages somebody sees before anything was sent, as the real pages render them
// on an empty server. A phone can be an iPhone or an Android phone, and the two apps
// give away different things, so no page may speak for one of them alone.
import { afterEach, beforeEach, expect, test } from "bun:test";
import type { ReactElement } from "react";
import { renderToReadableStream } from "react-dom/server";

import ActivityPage from "./activity/page";
import { ReadinessCard } from "./components/ReadinessCard";
import { EmptyToday } from "./components/sections/TodaySections";
import type { Readiness } from "./lib/api";
import { pageText } from "./lib/pageText";
import { inRequest } from "./lib/testRequest";
import { clearSwrCache } from "./lib/ttlCache";
import SettingsPage from "./settings/page";
import SleepPage from "./sleep/page";

const EMPTY: Readiness = {
  as_of: "2026-12-25T12:00:00Z", last_observation_at: null, last_ingested_at: null,
  sources: [], metrics: [], summary: { metrics_with_data: 0 },
};

const realFetch = globalThis.fetch;
const realWarn = console.warn;

beforeEach(() => {
  clearSwrCache();
  console.warn = () => {};
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes("/readiness")) return Response.json(EMPTY);
    if (url.includes("/series")) return Response.json({ metric: { id: "x" }, range: "30d", start: "", end: "", points: [] });
    return Response.json({ detail: "not here" }, { status: 404 });
  }) as typeof fetch;
});

afterEach(() => {
  globalThis.fetch = realFetch;
  console.warn = realWarn;
  clearSwrCache();
});

async function words(page: () => Promise<ReactElement> | ReactElement, cookie = ""): Promise<string> {
  return inRequest(cookie, async () => {
    const stream = await renderToReadableStream(await page());
    await stream.allReady;
    return (await new Response(stream).text()).replace(/<!--.*?-->/g, "").replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/\s+/g, " ");
  });
}

const card = (canPair: boolean, locale: "en" | "pt-BR" = "en") => () =>
  <ReadinessCard tr={pageText(locale)} readiness={EMPTY} canPair={canPair} />;

const OFFERS: [string, () => Promise<ReactElement> | ReactElement][] = [
  ["Today", () => EmptyToday({ state: "empty" }) as Promise<ReactElement>],
  ["Sleep", () => SleepPage() as Promise<ReactElement>],
  ["the data card", card(true)],
  ["the data card without web sign-in", card(false)],
];

for (const [name, page] of OFFERS) {
  test(`${name}, empty: both phones, each with what its own app gives for free`, async () => {
    const text = await words(page);
    const android = text.indexOf("Android Setup");
    expect(android).toBeGreaterThan(-1);
    const iphone = text.slice(text.lastIndexOf("iPhone Without Pro", android), android);
    expect(iphone).toContain("last 7 days for free");
    expect(iphone).toContain("automatic sync need Pro");
    const forAndroid = text.slice(android);
    expect(forAndroid).toContain("connection test are free");
    expect(forAndroid).toContain("Sending to a server needs Pro and an https:// address");
    expect(forAndroid).not.toContain("7 days");
  });
}

test("Today, empty: no step sends the reader to pages that have nothing to show yet", async () => {
  const text = await words(OFFERS[0][1]);
  expect(text).toContain("Pair a phone");
  expect(text).not.toContain("Explore your data");
  expect(text.match(/ [1-9] (?=[A-Z])/g)?.map((n) => n.trim())).toEqual(["1", "2", "3"]);
});

test("Activity and Settings, empty: the words fit both phones", async () => {
  const activity = await words(() => ActivityPage() as Promise<ReactElement>);
  expect(activity).toContain("come from your phone");
  expect(activity).not.toContain("Apple Health");
  const settings = await words(() => SettingsPage() as Promise<ReactElement>);
  expect(settings).toContain("Pair a phone with this server");
  expect(settings).not.toContain("iPhone");
});

test("in Portuguese the two phones get the same two answers", async () => {
  const text = await words(card(true, "pt-BR"));
  expect(text).toContain("iPhone Sem o Pro, você pode enviar os últimos 7 dias de graça");
  expect(text).toContain("Android A configuração e o teste de conexão são gratuitos");
});
