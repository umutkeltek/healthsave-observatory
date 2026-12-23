import { describe, expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";

import { UTC_TIME_BASIS } from "../lib/analyticalTime";
import type { Finding, FindingCard as Card } from "../lib/api";
import { findingGroups } from "../lib/findingGroups";
import { EvidenceCard } from "./EvidenceCard";
import { FindingCard } from "./FindingCard";
import { TimelineView } from "./TimelineView";
import { TodayFindings } from "./TodayFindings";

// A warning as version 1.6.14 stored it: symbols in the claim, one row per reading.
const stored = (id: number, hour: number, value: number, withCard = true): Finding => {
  const magnitude = (value - 46.5) / 8.5;
  const card: Card = {
    schema_version: 1,
    claim: `Heart rate variability (SDNN) was ${Math.abs(magnitude).toFixed(1)}σ below your personal baseline`,
    metric: "hrv",
    finding_type: "anomaly",
    current_window: { label: "detection window", start: null, end: null, n: null },
    baseline_window: { label: "preceding personal baseline", start: null, end: null, n: null },
    delta: null,
    effect_size: { value: magnitude, kind: "z_score", label: "large", p_value: null },
    coverage: null,
    sources: [],
    confidence: null,
    limitations: [],
    confounders: [],
    next_question: {
      prose:
        "Does heart rate variability (SDNN) return toward baseline over the next few days, or is this the start of a new regime?",
      experiment_candidate: null,
    },
  };
  return {
    id,
    finding_type: "anomaly",
    metric: "hrv",
    severity: "alert",
    structured_data: {
      metric: "hrv",
      magnitude,
      direction: "down",
      detected_at: `2026-12-23T0${hour}:00:00Z`,
      context: { value, baseline_mean: 46.5, baseline_stddev: 8.5 },
    },
    created_at: "2026-12-23T08:00:00Z",
    card: withCard ? card : null,
    schema_version: withCard ? 1 : 0,
  };
};

const ROWS = [stored(1, 1, 24), stored(2, 2, 21), stored(3, 3, 23)];
const SENTENCE = "Heart rate variability was 21 ms on the night to Dec 23. Your usual range is 38 to 55 ms.";
const visible = (html: string) => html.replace(/<details[\s\S]*?<\/details>/g, "");

describe("warnings already stored read as one plain card", () => {
  test("the card says the reading and the usual range; z waits in the numbers", () => {
    const [group] = findingGroups(ROWS, UTC_TIME_BASIS);
    const html = renderToStaticMarkup(<FindingCard group={group} basis={UTC_TIME_BASIS} series={null} />);
    expect(visible(html)).toContain(SENTENCE);
    expect(visible(html)).not.toMatch(/σ|\bz\b|regime|baseline/);
    expect(visible(html)).toContain("return to your usual range over the next few days?");
    expect(html).toContain("The numbers behind this");
    expect(html).toContain("z = -3");
    expect(html).toContain("All 3 readings");
    for (const id of [1, 2, 3]) expect(html).toContain(`/findings?finding=${id}#selected-finding`);
  });

  test("Today shows the event once and opens its strongest reading", () => {
    const html = renderToStaticMarkup(<TodayFindings findings={ROWS} basis={UTC_TIME_BASIS} />);
    expect(html.match(/today-finding-link/g)).toHaveLength(1);
    expect(html).toContain(SENTENCE);
    expect(html).toContain("/findings?finding=2#selected-finding");
  });

  test("the timeline names the event once", () => {
    const html = renderToStaticMarkup(<TimelineView moments={[]} findings={ROWS} basis={UTC_TIME_BASIS} />);
    expect(html.match(/timeline-finding/g)).toHaveLength(1);
    expect(html).toContain(SENTENCE);
    expect(html).not.toContain("σ");
  });

  test("rows from before evidence cards are grouped too", () => {
    const old = [stored(1, 1, 24, false), stored(2, 2, 21, false)];
    const html = renderToStaticMarkup(<EvidenceCard findings={old} basis={UTC_TIME_BASIS} />);
    expect(html.match(/<li class="evidence-item/g)).toHaveLength(1);
    expect(html).toContain(SENTENCE);
    expect(html).not.toContain("[object Object]");
  });
});

// The first weeks: nothing is wrong, the checks have no past to compare with yet.
test("with no findings the page says how much data the checks need", () => {
  const html = renderToStaticMarkup(<EvidenceCard findings={[]} />);
  expect(html).toContain("one to three weeks of data");
  expect(html).not.toMatch(/anomal|baseline/i);
});
