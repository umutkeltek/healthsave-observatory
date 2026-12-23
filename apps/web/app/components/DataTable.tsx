"use client";
import { english } from "../lib/pageText";
import { usePageText } from "./I18nProvider";

import { useState } from "react";

import { type AnalyticalTimeBasis, isDayTotal, localTime, readingDateLabel } from "../lib/analyticalTime";
import type { SeriesPoint } from "../lib/api";
import { formatValue } from "../lib/format";

// A sortable recent-readings table (the Grafana log-table capability). Local
// client sort by column - holds no data beyond the props. Capped to keep the
// DOM light. (A workout-specific log needs a v2 workouts endpoint that does not
// exist yet - this is the generic per-metric reading log.)
type Col = "t" | "value" | "source_id";
const CAP = 60;

// The saved time zone, not the browser's: the table then agrees with every
// chart, also on a phone abroad. A day total is a date without a clock time.
function readingTime(point: SeriesPoint, basis: AnalyticalTimeBasis, tr = english): string {
  const date = readingDateLabel(point, basis, tr);
  return isDayTotal(point) || date === point.t ? date : `${date}, ${localTime(point.t, basis, tr)}`;
}

export function DataTable({
  points,
  unit,
  sourceLabels,
  basis,
}: {
  points: SeriesPoint[];
  unit?: string;
  sourceLabels: Record<string, string>;
  basis: AnalyticalTimeBasis;
}) {
  const tr = usePageText();
  const [col, setCol] = useState<Col>("t");
  const [dir, setDir] = useState<"asc" | "desc">("desc");

  function toggle(next: Col) {
    if (next === col) setDir((d) => (d === "asc" ? "desc" : "asc"));
    else {
      setCol(next);
      setDir("desc");
    }
  }

  const rows = [...points]
    .sort((a, b) => {
      let cmp: number;
      if (col === "value") cmp = (a.value ?? Number.NEGATIVE_INFINITY) - (b.value ?? Number.NEGATIVE_INFINITY);
      else if (col === "source_id") {
        const aLabel = sourceLabels[a.source_id] ?? a.source_id;
        const bLabel = sourceLabels[b.source_id] ?? b.source_id;
        cmp = aLabel.localeCompare(bLabel);
      }
      else cmp = a.t < b.t ? -1 : a.t > b.t ? 1 : 0;
      return dir === "asc" ? cmp : -cmp;
    })
    .slice(0, CAP);

  const arrow = (c: Col) => (c === col ? (dir === "asc" ? " ↑" : " ↓") : "");

  return (
    <div className="prov-scroll">
      <table className="prov datatable">
        <thead>
          <tr>
            <th scope="col">
              <button type="button" className="dt-sort" onClick={() => toggle("t")}>
                {tr("Time")}{arrow("t")}
              </button>
            </th>
            <th scope="col">
              <button type="button" className="dt-sort" onClick={() => toggle("value")}>
                {tr("Value")}{arrow("value")}
              </button>
            </th>
            <th scope="col">
              <button type="button" className="dt-sort" onClick={() => toggle("source_id")}>
                {tr("Source")}{arrow("source_id")}
              </button>
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((p, i) => (
            <tr key={`${p.t}-${p.source_id}-${i}`}>
              <td className="prov-sync">{readingTime(p, basis, tr)}</td>
              <td className="dt-val">
                {formatValue(p.value, unit, { nullLabel: "-" }, tr)}
              </td>
              <td className="prov-hw">{sourceLabels[p.source_id] ?? p.source_id}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
