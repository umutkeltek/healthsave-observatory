import { expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";

import type { Experiment } from "../lib/api";
import { ExperimentsCard } from "./ExperimentsCard";

// `lever` is the readable name the server sends, `lever_metric_id` the code.
const experiment = (id: string, leverId: string, lever: string): Experiment => ({
  id,
  lever_metric_id: leverId,
  outcome_metric_id: "heart.resting_heart_rate.apple",
  lever,
  outcome: "resting heart rate",
  design: "AB",
  block_days: 2,
  start_date: "2026-12-01",
  hypothesis: null,
  status: "collecting",
  created_at: "2026-11-30T12:00:00Z",
  calendar: [],
  progress: {
    status: "collecting", day_index: 8, total_days: 32, days_remaining: 24, current_phase: "A", pct: 0.25, is_complete: false,
  } as Experiment["progress"],
  results: {},
});

test("a habit test does not stand a second time among the old experiments", () => {
  const list = [
    experiment("1", "habit.own", "your own habit"),
    experiment("2", "activity.steps.apple", "steps"),
  ];
  const html = renderToStaticMarkup(
    <ExperimentsCard experiments={{ experiments: list, count: 2 }} candidates={{ candidates: [], count: 0 } as never} />,
  );
  expect(html).not.toContain("your own habit");
  expect(html).toContain("steps");
  expect(html.match(/Analyze now/g)).toHaveLength(1);
});
