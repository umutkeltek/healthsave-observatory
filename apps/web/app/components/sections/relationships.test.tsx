// The table of computed relationships, against a stubbed backend.
import { afterEach, beforeEach, expect, test } from "bun:test";
import type { AppRouterInstance } from "next/dist/shared/lib/app-router-context.shared-runtime";
import { AppRouterContext } from "next/dist/shared/lib/app-router-context.shared-runtime";
import { renderToStaticMarkup } from "react-dom/server";

import { clearSwrCache } from "../../lib/ttlCache";
import { ComputedRelationshipsSection } from "./RelationshipsSections";

const realFetch = globalThis.fetch;
const realWarn = console.warn;
const router = { refresh: () => {} } as unknown as AppRouterInstance;

const row = (metric_a: string, metric_b: string, coefficient: number, created_at: string, period_days = 90) => ({
  metric_a,
  metric_b,
  coefficient,
  method: "pearson",
  period_days,
  p_value: 0.0000004,
  created_at,
});

const ROWS = [
  row("vital.heart_rate", "vital.hrv_sdnn", -0.61, "2026-12-23T06:00:00Z"),
  row("activity.steps", "activity.active_energy", 0.9, "2026-12-23T06:00:00Z"),
  // The same pair the other way round, and the same pair over another period.
  row("vital.hrv_sdnn", "vital.heart_rate", -0.52, "2026-12-22T06:00:00Z"),
  row("vital.heart_rate", "vital.hrv_sdnn", -0.33, "2026-12-21T06:00:00Z", 30),
];

beforeEach(() => {
  clearSwrCache();
  console.warn = () => {};
  globalThis.fetch = (async (url: string) =>
    url.includes("/correlations")
      ? Response.json({ correlations: ROWS, count: ROWS.length })
      : Response.json({ detail: "none" }, { status: 404 })) as unknown as typeof fetch;
});

afterEach(() => {
  globalThis.fetch = realFetch;
  console.warn = realWarn;
  clearSwrCache();
});

test("each pair and period stands once, newest first; earlier results are folded", async () => {
  const html = renderToStaticMarkup(
    <AppRouterContext.Provider value={router}>{await ComputedRelationshipsSection({ range: "90d" })}</AppRouterContext.Provider>,
  );
  const [open, folded] = html.split("<details");
  expect(open.match(/class="rel-pair"/g)).toHaveLength(3);
  expect(open).toContain("-0.61");
  expect(open).toContain("-0.33");
  expect(open).not.toContain("-0.52");
  expect(folded).toContain("Earlier results (1)");
  expect(folded).toContain("-0.52");
});

test("a very small chance is not written as zero", async () => {
  const html = renderToStaticMarkup(
    <AppRouterContext.Provider value={router}>{await ComputedRelationshipsSection({ range: "90d" })}</AppRouterContext.Provider>,
  );
  expect(html).toContain("p &lt; 0.001");
  expect(html).not.toMatch(/p ?= ?0\.000/);
});
