// The Settings backup card: the free way comes first and is complete, and the
// one Care line is a plain link that loads nothing until someone clicks it.
import { describe, expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";

import { BackupsSection, CARE_URL } from "./SettingsSections";

const out = renderToStaticMarkup(<BackupsSection />);

describe("Settings backup card", () => {
  test("names the free backup and restore commands before Care", () => {
    const backup = out.indexOf("healthsave backup");
    const restore = out.indexOf("healthsave restore FILE");
    const care = out.indexOf("Observatory Care");
    expect(backup).toBeGreaterThan(-1);
    expect(restore).toBeGreaterThan(-1);
    expect(out).toContain("Both are free.");
    expect(care).toBeGreaterThan(Math.max(backup, restore));
  });

  test("TrueNAS people are not sent to a command their app does not have", () => {
    const truenas = out.indexOf("TrueNAS app does not include these commands");
    expect(truenas).toBeGreaterThan(out.indexOf("Both are free."));
    expect(truenas).toBeLessThan(out.indexOf("Observatory Care"));
    expect(out).toContain("Postgres Data Storage");
    expect(out).toContain("Host Path");
    expect(out).toContain("ixVolume");
    expect(out).toContain('href="https://apps.truenas.com/getting-started/app-storage/"');
  });

  test("Care is one link to the pricing page, tagged with where it came from", () => {
    const links = [...out.matchAll(/<a [^>]*healthsave\.app[^>]*>/g)].map((m) => m[0]);
    expect(links).toHaveLength(1);
    expect(links[0]).toContain(`href="${CARE_URL}"`);
    expect(new URL(CARE_URL).hostname).toBe("healthsave.app");
    expect(new URL(CARE_URL).searchParams.get("utm_source")).toBe("observatory_app");
  });

  test("the link sends no referrer and nothing loads from outside", () => {
    for (const [link] of out.matchAll(/<a [^>]*>/g)) expect(link).toContain('rel="noreferrer"');
    expect(out).not.toMatch(/<(script|img|iframe|link)\b/);
  });
});
