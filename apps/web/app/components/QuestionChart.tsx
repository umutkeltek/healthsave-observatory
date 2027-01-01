"use client";

import { useState } from "react";
import { usePageText } from "./I18nProvider";
import type { Rule, Review } from "../lib/questions";
import type { Track } from "../lib/replay";
import { localDate, UTC_TIME_BASIS } from "../lib/analyticalTime";

export function nameFor(track: Track) {
  if (track.id === "vital.hrv_sdnn") return "HRV · SDNN";
  if (track.id === "vital.hrv_rmssd") return "HRV · RMSSD";
  return track.name;
}

function line(values: (number | null)[], rule: Rule, color: string, picked: number) {
  const marks = [rule.min, rule.max].filter((v): v is number => v !== null);
  const all = [...values.filter((v): v is number => v !== null), ...marks];
  const lo = Math.min(...all),
    hi = Math.max(...all);
  const y = (v: number) => (hi === lo ? 43 : 75 - ((v - lo) / (hi - lo)) * 63);
  const x = (i: number) => ((i + 0.5) * 100) / 7;
  const d = values
    .map((v, i) => (v === null ? "" : (values[i - 1] == null ? "M" : "L") + x(i) + " " + y(v)))
    .join(" ");
  return (
    <div className="question-plot" aria-hidden style={{ color }}>
      <svg viewBox="0 0 100 88" preserveAspectRatio="none">
        {marks.map((m, i) => (
          <line
            key={i}
            x1={0}
            x2={100}
            y1={y(m)}
            y2={y(m)}
            vectorEffect="non-scaling-stroke"
            stroke="var(--muted)"
            strokeDasharray="4 5"
          />
        ))}
        <path d={d} stroke="currentColor" strokeWidth="2" fill="none" vectorEffect="non-scaling-stroke" />
      </svg>
      {values.map((v, i) =>
        v === null ? null : (
          <i
            key={i}
            className={i === picked ? "active" : ""}
            style={{ left: x(i) + "%", top: y(v) + "px" }}
          />
        ),
      )}
    </div>
  );
}

export function QuestionChart({
  review,
  rules,
  streams,
}: {
  review: Review;
  rules: Rule[];
  streams: Track[];
}) {
  const tr = usePageText();
  const [picked, setPicked] = useState(0);
  const day = review.rows[picked];
  const date = (d: string) =>
    localDate(d + "T12:00:00Z", UTC_TIME_BASIS, tr, { day: "numeric", month: "short" });
  const describe = (i: number) =>
    review.rows[i].values
      .map(
        (value, j) =>
          tr.label(nameFor(streams[j])) +
          " " +
          (value === null ? tr("No reading") : value.toLocaleString(tr.locale) + " " + rules[j].unit),
      )
      .join(" · ");
  return (
    <div>
      <div className="question-chart">
        <div className="question-columns">
          {review.rows.map((row, i) => (
            <button
              key={row.day}
              type="button"
              aria-pressed={i === picked}
              data-met={row.met}
              aria-label={date(row.day) + " · " + describe(i)}
              onClick={() => setPicked(i)}
            >
              <span>{Number(row.day.slice(-2))}</span>
              <b>{row.met === null ? "?" : row.met ? "✓" : "–"}</b>
            </button>
          ))}
        </div>
        {rules.map((rule, i) => (
          <div key={rule.source} className="question-trace">
            <div className="question-spread">
              <b>{tr.label(nameFor(streams[i]))}</b>
              <span>
                {review.rows.filter((r) => r.pass[i]).length} /{" "}
                {review.rows.filter((r) => r.pass[i] !== null).length}
              </span>
            </div>
            {line(
              review.rows.map((r) => r.values[i]),
              rule,
              i === 0 ? "var(--series-1)" : "var(--series-3)",
              picked,
            )}
          </div>
        ))}
      </div>
      <div className="question-readout" aria-live="polite">
        <b>{date(day.day)}</b> · {describe(picked)}
        {day.values.map((v, i) => {
          if (v === null || day.pass[i]) return null;
          const limit = rules[i];
          const difference = v < (limit.min ?? -Infinity) ? limit.min! - v : v - limit.max!;
          return (
            <div key={i}>
              {tr(
                "{0} outside your target by {1} {2}",
                tr.label(nameFor(streams[i])),
                difference.toLocaleString(tr.locale),
                limit.unit,
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
