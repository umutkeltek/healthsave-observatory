import { afterEach, beforeEach, expect, setSystemTime, test } from "bun:test";

import { sourceCard } from "../components/sections/IntegrationsSections";
import { isOldReading } from "./dataAge";
import { coverageVerdict } from "./healthOpinion";
import { freshness } from "./provenance";

const NOW = Date.parse("2026-10-10T12:00:00Z");
const DAY = 86_400_000;
const at = (age: number) => new Date(NOW - age).toISOString();

beforeEach(() => {
  setSystemTime(new Date(NOW));
});
afterEach(() => {
  setSystemTime();
});

test("every place turns old at the same moment: after 24 hours, not at 24 hours", () => {
  const card = (age: number) =>
    sourceCard({ id: "s", plugin_id: "whoop", display_name: null, first_seen_at: at(age), last_seen_at: at(age) }, undefined);
  for (const [age, old] of [[DAY - 1000, false], [DAY, false], [DAY + 1000, true], [3 * DAY, true]] as const) {
    expect(isOldReading(at(age))).toBe(old);
    expect(freshness(at(age)).stale).toBe(old);
    expect(card(age).state).toBe(old ? "stale" : "connected");
  }
  expect(isOldReading(null)).toBe(true);
  expect(isOldReading("not a date")).toBe(true);
});

test("one device old and one fresh: the verdict names the old one and asks nobody to reconnect", () => {
  const verdict = coverageVerdict([
    { id: "a", label: "Apple Watch", pct: 18, tone: "warn" },
    { id: "b", label: "iPhone", pct: 98, tone: "ok" },
  ]);
  expect(verdict.line).toContain("Apple Watch has sent nothing for more than a day.");
  expect(verdict.line).not.toContain("Reconnect");
});
