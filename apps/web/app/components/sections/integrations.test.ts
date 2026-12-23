import { afterEach, beforeEach, describe, expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";

import type { SourceView } from "../../lib/api";
import { clearSwrCache } from "../../lib/ttlCache";
import { IntegrationsSection, sourceCard } from "./IntegrationsSections";

const source = (lastSeen: string): SourceView => ({
  id: "s1",
  plugin_id: "apple-healthkit-ios",
  display_name: null,
  first_seen_at: "2026-01-01T00:00:00Z",
  last_seen_at: lastSeen,
});

const hoursAgo = (hours: number) => new Date(Date.now() - hours * 3_600_000).toISOString();

describe("integration source cards", () => {
  // The bug: every source the server had ever seen was "connected", even one
  // last seen months ago.
  test("a source not seen for longer than the stale threshold is not called connected", () => {
    const card = sourceCard(source(hoursAgo(24 * 10)), undefined);
    expect(card.state).toBe("stale");
  });

  test("a source seen recently is connected", () => {
    expect(sourceCard(source(hoursAgo(1)), undefined).state).toBe("connected");
  });

  test("Health Auto Export has its own name and turns stale when it stops", () => {
    const feed = { ...source(hoursAgo(24 * 10)), plugin_id: "health-auto-export", display_name: "health-auto-export" };
    const card = sourceCard(feed, undefined);
    expect(card.name).toBe("Health Auto Export");
    expect(card.state).toBe("stale");
  });
});

// The server cannot tell whether these two run, so the page says how they are
// set up by default and never that they are on.
describe("Grafana and Home Assistant", () => {
  const realFetch = globalThis.fetch;
  beforeEach(() => {
    clearSwrCache();
    globalThis.fetch = (async () => Response.json([])) as unknown as typeof fetch;
  });
  afterEach(() => {
    globalThis.fetch = realFetch;
    clearSwrCache();
  });

  test("name the port of the standard setup and are called optional", async () => {
    const html = renderToStaticMarkup(await IntegrationsSection());
    expect(html).toContain("port 3000");
    expect(html).not.toContain("3300");
    expect(html).not.toContain("configured in compose");
    expect(html).toContain("Off until you start it on the server: ./healthsave up --home-assistant");
    expect(html.match(/>optional</g)).toHaveLength(2);
  });
});
