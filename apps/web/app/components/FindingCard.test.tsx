import { describe, expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";

import { UTC_TIME_BASIS } from "../lib/analyticalTime";
import type { Finding, FindingCard as Card, MetricSeries } from "../lib/api";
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

describe("what stands under the claim", () => {
  const series: MetricSeries = {
    metric: { id: "vital.hrv_sdnn", canonical_unit: "ms" } as MetricSeries["metric"],
    points: [45, 47, 24, 21].map((value, i) => ({ t: `2026-12-${20 + i}T12:00:00Z`, value }) as MetricSeries["points"][number]),
  } as MetricSeries;

  test("the chart names the dates it covers", () => {
    const [group] = findingGroups(ROWS, UTC_TIME_BASIS);
    const html = visible(renderToStaticMarkup(<FindingCard group={group} basis={UTC_TIME_BASIS} series={series} />));
    expect(html).toContain("<span>Dec 20</span><span>Dec 23</span>");
    expect(html).not.toMatch(/baseline|detection window/);
  });

  test("a missing chart is said in plain words", () => {
    const [group] = findingGroups(ROWS, UTC_TIME_BASIS);
    const html = renderToStaticMarkup(<FindingCard group={group} basis={UTC_TIME_BASIS} series={null} />);
    expect(html).toContain("The chart for these days could not be drawn.");
    expect(html).not.toContain("Proof series");
  });

  test("a recovery score has no chart, so none is missing", () => {
    const row = stored(7, 1, 24);
    const recovery: Finding = {
      ...row,
      finding_type: "recovery_score",
      metric: "recovery",
      structured_data: { score: 60, formula_version: 2, input_count: 3, input_total: 5, evidence_level: "partial" },
      card: { ...row.card!, metric: "recovery", finding_type: "recovery_score", claim: "Recovery score 60" },
    };
    const [group] = findingGroups([recovery], UTC_TIME_BASIS);
    const html = renderToStaticMarkup(<FindingCard group={group} basis={UTC_TIME_BASIS} series={null} />);
    expect(html).toContain("Recovery score 60");
    expect(html).not.toContain("could not be drawn");
  });
});

test("Today and the timeline date an event by its newest reading", () => {
  const hoursAgo = (hours: number) => new Date(Date.now() - hours * 3_600_000).toISOString();
  const rows = [
    { ...stored(1, 1, 21), created_at: hoursAgo(22) },
    { ...stored(2, 2, 24), created_at: hoursAgo(1) },
  ];
  for (const html of [
    renderToStaticMarkup(<TodayFindings findings={rows} basis={UTC_TIME_BASIS} />),
    renderToStaticMarkup(<TimelineView moments={[]} findings={rows} basis={UTC_TIME_BASIS} />),
  ]) {
    expect(html).toContain("1h ago");
    expect(html).not.toContain("22h ago");
  }
});

test("a found relationship asks a question and leads to a test of a habit with its result filled in", () => {
  const pair = {
    metric_a: "activity.steps", metric_b: "vital.resting_heart_rate", verdict: "testable",
    lever: "activity.steps", outcome: "vital.resting_heart_rate", required_days: 28,
    suggested_protocol: "Alternate ~7 days of higher steps with ~7 days at your usual level (ABAB, 4 blocks), measuring resting heart rate.",
  };
  const [row] = ROWS;
  const relationship = (outcome: string): Finding => ({
    ...row,
    finding_type: "correlation",
    metric: "activity.steps~vital.resting_heart_rate",
    card: {
      ...row.card!,
      claim: "Steps and resting heart rate moved in opposite directions",
      metric: "activity.steps~vital.resting_heart_rate",
      finding_type: "correlation",
      next_question: { prose: `Worth an experiment — ${pair.suggested_protocol}`, experiment_candidate: { ...pair, outcome } },
    },
  });
  const html = (outcome: string) => {
    const [group] = findingGroups([relationship(outcome)], UTC_TIME_BASIS);
    return renderToStaticMarkup(<FindingCard group={group} basis={UTC_TIME_BASIS} series={null} />);
  };
  expect(html(pair.outcome)).toContain("Does your resting heart rate change when you change your steps?");
  expect(html(pair.outcome)).toContain('href="/experiments/new?result=vital.resting_heart_rate"');
  expect(html(pair.outcome)).not.toContain("ABAB");
  expect(html("vital.blood_glucose")).not.toContain("/experiments/new");
});
