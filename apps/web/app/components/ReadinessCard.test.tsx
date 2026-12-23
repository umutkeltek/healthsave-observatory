import { afterEach, beforeEach, describe, expect, setSystemTime, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";

import type { Readiness } from "../lib/api";
import { pageText } from "../lib/pageText";
import { ReadinessCard } from "./ReadinessCard";

const NOW = Date.parse("2026-10-10T12:00:00Z");
const HOUR = 3_600_000;

beforeEach(() => {
  setSystemTime(new Date(NOW));
});
afterEach(() => {
  setSystemTime();
});

function readiness(ageMs: number | null, sources = ["apple-healthkit-ios"]): Readiness {
  const at = ageMs === null ? null : new Date(NOW - ageMs).toISOString();
  return {
    as_of: new Date(NOW).toISOString(),
    last_observation_at: at,
    last_ingested_at: at,
    sources: sources.map((id) => ({ source_plugin_id: id, observation_count: 12, last_ingested_at: at })),
    metrics: at === null
      ? []
      : [{
          metric_id: "heart.rate",
          display_name: "Heart rate",
          category: "heart",
          observation_count: 12,
          days_with_data: 3,
          first_observation_at: at,
          last_observation_at: at,
          analyzable: {},
        }],
    summary: { metrics_with_data: at === null ? 0 : 1 },
  };
}

function render(value: Readiness, { canPair = true, compact = true, tr = pageText("en") } = {}) {
  return renderToStaticMarkup(<ReadinessCard tr={tr} readiness={value} compact={compact} canPair={canPair} />);
}

const OLD = "The newest reading is more than a day old.";

describe("old data on the readiness card", () => {
  for (const compact of [true, false]) {
    test(`three days old: the free way comes first, then Pro (compact ${compact})`, () => {
      const html = render(readiness(72 * HOUR), { compact });
      expect(html).toContain(OLD);
      expect(html).toContain("last reading 3d ago");
      expect(html).toContain("Sync Latest Changes");
      expect(html).toMatch(/last 7 days, free/);
      expect(html.indexOf("Without Pro")).toBeGreaterThan(-1);
      expect(html.indexOf("With Pro")).toBeGreaterThan(html.indexOf("Without Pro"));
      expect(html).toContain('href="/settings/pair"');
    });
  }

  test("it no longer promises that opening the app is enough for everybody", () => {
    const html = render(readiness(72 * HOUR));
    expect(html).not.toContain("Open HealthSave to catch up");
    const free = html.slice(html.indexOf("Without Pro"), html.indexOf("With Pro"));
    expect(free).not.toMatch(/open (the app|HealthSave) to/i);
  });

  test("somebody with Pro is told the phone sends by itself, not to send by hand", () => {
    const html = render(readiness(72 * HOUR));
    const pro = html.slice(html.indexOf("With Pro"));
    expect(pro).toContain("by itself");
    expect(pro).toContain("automatic sync is on");
    expect(pro).not.toContain("Sync Latest Changes");
  });

  test("exactly 24 hours is not old yet, one second more is", () => {
    expect(render(readiness(24 * HOUR))).not.toContain(OLD);
    expect(render(readiness(24 * HOUR + 1000))).toContain(OLD);
    expect(render(readiness(25 * HOUR))).toContain(OLD);
    expect(render(readiness(HOUR))).not.toContain(OLD);
  });

  test("sign-in off: no link to a pairing page that cannot answer", () => {
    const html = render(readiness(72 * HOUR), { canPair: false });
    expect(html).not.toContain('href="/settings/pair"');
    expect(html).toContain('href="/settings"');
    expect(html).toContain("web sign-in");
    expect(html).toContain("healthsave pair");
    expect(html).toMatch(/last 7 days, free/);
  });

  test("readings that never came from the iPhone app get no iPhone advice", () => {
    const html = render(readiness(72 * HOUR, ["whoop"]));
    expect(html).toContain(OLD);
    expect(html).toContain('href="/sources"');
    expect(html).not.toContain("Without Pro");
    expect(html).not.toContain("healthsave.app");
  });

  test("a stopped Health Auto Export is warned about without HealthSave's instructions", () => {
    const html = render(readiness(72 * HOUR, ["health-auto-export"]));
    expect(html).toContain(OLD);
    expect(html).toContain('href="/sources"');
    expect(html).not.toContain("Sync Latest Changes");
    expect(render(readiness(HOUR, ["health-auto-export"]))).not.toContain(OLD);
  });

  test("one outside link, tagged, that sends no address and loads nothing", () => {
    const html = render(readiness(72 * HOUR));
    const outside = [...html.matchAll(/<a [^>]*href="https?:[^>]*>/g)].map((m) => m[0]);
    expect(outside).toHaveLength(1);
    expect(outside[0]).toContain('href="https://healthsave.app/pricing/?utm_source=observatory_quiet"');
    expect(outside[0]).toContain('rel="noreferrer"');
    expect(outside[0]).toContain('target="_blank"');
    expect(html).not.toMatch(/<(script|img|iframe|link)\b/);
    expect(html).not.toMatch(/\$\d/);
  });

  test("no data ever: the same free way, and nothing is called old", () => {
    const html = render(readiness(null), { compact: false });
    expect(html).toContain("No data yet.");
    expect(html).not.toContain(OLD);
    expect(html).toMatch(/last 7 days.*free/);
    expect(html).toContain('href="/settings/pair"');
    expect(render(readiness(null), { compact: false, canPair: false })).not.toContain('href="/settings/pair"');
  });

  test("Portuguese uses the button names of the iPhone app", () => {
    const html = render(readiness(72 * HOUR), { tr: pageText("pt-BR") });
    expect(html).toContain("Sincronizar alterações recentes");
    expect(html).toContain("Sem o Pro");
    expect(html).toContain("Com o Pro");
    expect(html).not.toContain(OLD);
  });
});

test("each source is shown under its own name", () => {
  const html = render(readiness(HOUR, ["apple-healthkit-ios", "health-auto-export"]));
  expect(html).toContain("Apple Health · 12");
  expect(html).toContain("Health Auto Export · 12");
  expect(html).not.toContain("health-auto-export");
});
