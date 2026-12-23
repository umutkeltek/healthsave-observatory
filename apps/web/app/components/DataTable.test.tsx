import { expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";
import type { SeriesPoint } from "../lib/api";

import { DataTable } from "./DataTable";

const ISTANBUL = { time_zone: "Europe/Istanbul", day_boundary_minutes: 0 };

test("renders a friendly source label instead of the canonical source UUID", () => {
  const sourceId = "a9b1e7e0-0000-4000-8000-000000000001";
  const points: SeriesPoint[] = [
    {
      t: "2026-09-11T12:00:00Z",
      value: 42,
      code: null,
      unit: "mL/kg/min",
      source_id: sourceId,
      stream_id: "11111111-1111-4111-8111-111111111111",
      confidence: null,
    },
  ];

  const html = renderToStaticMarkup(
    <DataTable points={points} unit="mL/kg/min" sourceLabels={{ [sourceId]: "Apple Health" }} basis={ISTANBUL} />,
  );

  expect(html).toContain("Apple Health");
  expect(html).not.toContain(sourceId);
});

test("a reading carries the clock at home, a day total only its date", () => {
  const point = (t: string, extra: Partial<SeriesPoint> = {}): SeriesPoint => ({
    t, value: 1, code: null, unit: null, source_id: "a", stream_id: "a", confidence: null, ...extra,
  });
  const html = renderToStaticMarkup(
    <DataTable
      points={[
        point("2026-12-22T21:30:00Z"),
        point("2026-12-21T21:00:00Z", { aggregation_scope: "owner_all_source_day_total" }),
      ]}
      unit={null}
      sourceLabels={{}}
      basis={ISTANBUL}
    />,
  );
  expect(html).toContain("Dec 23, 00:30<");
  expect(html).toContain("Dec 22<");
});
