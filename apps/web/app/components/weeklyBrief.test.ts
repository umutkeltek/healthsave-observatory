import { describe, expect, test } from "bun:test";

import type { InsightsLatest, Narrative } from "../lib/api";
import type { TriggerAnalysisResult } from "../lib/actions";
import { needsDailyFallback } from "./RefreshInsightsButton";
import { pickBrief } from "./WeeklyBriefCard";

const NOW = Date.parse("2026-11-08T12:00:00Z");
const daysAgo = (days: number) => new Date(NOW - days * 86_400_000).toISOString();

function narrative(type: "weekly_summary" | "daily_briefing", createdAt: string | null): Narrative {
  return { insight_type: type, narrative: `${type} text`, created_at: createdAt } as Narrative;
}

function latest(weekly: Narrative | null, daily: Narrative | null): InsightsLatest {
  return { weekly_summary: weekly, daily_briefing: daily, runs: { weekly_summary: null, daily_briefing: null } };
}

describe("which brief the card shows", () => {
  // The bug: weekly ?? daily kept showing a weekly from weeks ago over
  // today's briefing.
  test("a weekly older than its window gives way to a newer daily briefing", () => {
    const daily = narrative("daily_briefing", daysAgo(0.2));
    expect(pickBrief(latest(narrative("weekly_summary", daysAgo(30)), daily), NOW)).toBe(daily);
  });

  test("a current weekly is still preferred over a newer daily", () => {
    const weekly = narrative("weekly_summary", daysAgo(2));
    expect(pickBrief(latest(weekly, narrative("daily_briefing", daysAgo(0.1))), NOW)).toBe(weekly);
  });

  test("with only one brief, that one is shown, however old", () => {
    const weekly = narrative("weekly_summary", daysAgo(30));
    expect(pickBrief(latest(weekly, null), NOW)).toBe(weekly);
    expect(pickBrief(latest(null, null), NOW)).toBeNull();
  });
});

const failed = (error: string): TriggerAnalysisResult => ({ ok: false, error, outcome: "failed" });

test("the daily briefing is tried only when the weekly is switched off", () => {
  expect(needsDailyFallback({ ok: false, error: "weekly_summary is disabled", outcome: "disabled" })).toBe(true);
  expect(needsDailyFallback(failed("weekly is disabled?"))).toBe(false);
  expect(needsDailyFallback({ ok: true, status: "skipped", outcome: "skipped" })).toBe(false);
});
