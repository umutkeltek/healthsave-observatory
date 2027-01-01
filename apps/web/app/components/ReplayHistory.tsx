"use client";

import { usePageText } from "./I18nProvider";
import { useState } from "react";
import { eventEnd, shiftDay, type Anchor, type Track } from "../lib/replay";
import { evaluate, referenceRange, returnRun, type Question } from "../lib/questions";
import { nameFor } from "./QuestionChart";
import type { LabPoint } from "../lib/replaySources";

export function LabDays({ points, onPick }: { points: LabPoint[]; onPick: (day: string) => void }) {
  const tr = usePageText();
  if (!points.length) return null;
  return (
    <details className="question-labs">
      <summary>
        {tr("Blood tests in view")} · {points.length}
      </summary>
      <p>{tr("Each result is one sample. Nothing is estimated between draws.")}</p>
      {points.map((p, i) => (
        <div key={i} className="question-lab">
          <button type="button" className="btn btn-ghost" onClick={() => onPick(p.day)}>
            {p.day}
          </button>
          <div>
            <strong>
              {p.name} · {p.comparator}
              {p.value} {p.unit}
            </strong>
            <div>
              {p.lab} · {p.time ?? tr("Date only")} · {tr("Reference interval")} {p.low ?? "–"} –{" "}
              {p.high ?? "–"}
            </div>
            {p.flags.length > 0 && <div>{p.flags.join(", ")}</div>}
          </div>
          <a href={"/labs?marker=" + encodeURIComponent(p.loinc)}>{tr("View marker")}</a>
        </div>
      ))}
    </details>
  );
}

export function ReferenceWeeks({
  q,
  tracks,
  streams,
  anchors,
  selectedDay,
  lastDay,
  today,
  first,
  onUse,
  onPick,
}: {
  q: Question;
  tracks: Track[];
  streams: Track[];
  anchors: Anchor[];
  selectedDay: string;
  lastDay: string;
  today: string;
  first: string;
  onUse: (reference: string) => void;
  onPick: (day: string) => void;
}) {
  const tr = usePageText();
  const [pickedWeek, setWeek] = useState<string | null>(null);
  const week = pickedWeek ?? q.reference ?? (q.eventDay ? shiftDay(q.eventDay, -1) : shiftDay(q.start, -2));
  const [extra, setExtra] = useState("");
  const [filter, setFilter] = useState<string[]>([]);
  const events = anchors.filter((a) => a.day >= first && a.day < today);
  const choices = new Map<string, Anchor>();
  for (const event of events) {
    const prior = choices.get(event.day);
    choices.set(event.day, {
      ...event,
      title: prior?.title ?? event.title,
      end: eventEnd(events, event.day),
    });
  }
  for (const date of filter) if (!choices.has(date)) choices.set(date, { day: date, title: null });
  if (extra && extra >= first && extra < today && !choices.has(extra))
    choices.set(extra, { day: extra, title: null });
  // Only the selected event has a manual end. A draft may be pinned to a
  // different week, so neither the draft nor its start defines this interval.
  if (selectedDay >= first && selectedDay < today) {
    const title = choices.get(selectedDay)?.title ?? null;
    choices.set(selectedDay, { day: selectedDay, title, end: lastDay });
  }
  const ranges = streams.map((t) => referenceRange(t, week));
  const effective = ranges.flatMap((r) => (r ? [r] : []));
  const enough = ranges.length === effective.length && week < today && week >= shiftDay(first, -1);
  const episodes = [...choices.values()].filter((a) => filter.includes(a.day));
  return (
    <details className="question-reference">
      <summary>{tr("When did I get back to my usual range?")}</summary>
      <p>
        {tr(
          "Pick a week you remember feeling good. The range spans the lowest and highest readings from that week. It is personal, not clinical.",
        )}
      </p>
      <label>
        {tr("Reference week ending")}
        <input
          type="date"
          min={shiftDay(first, -1)}
          max={shiftDay(today, -1)}
          value={week}
          onChange={(e) => {
            if (e.target.value) setWeek(e.target.value);
          }}
        />
      </label>
      {streams.map((t, i) => (
        <div key={t.key} className="question-spread">
          <span>{tr.label(nameFor(t))}</span>
          <b>{ranges[i] ? ranges[i]!.min + " – " + ranges[i]!.max + " " + t.unit : tr("Too few readings")}</b>
        </div>
      ))}
      <button type="button" className="btn btn-ghost" disabled={!enough} onClick={() => onUse(week)}>
        {tr("Use these ranges as targets")}
      </button>
      <p>
        {tr(
          "Compare the seven days after each event ends. A return means two consecutive days in range for all selected measurements.",
        )}
      </p>
      <label>
        {tr("Add another date")}
        <input
          type="date"
          value={extra}
          min={first}
          max={shiftDay(today, -1)}
          onChange={(e) => setExtra(e.target.value)}
        />
      </label>
      <div className="question-events">
        {[...choices.values()].map((a) => (
          <label key={a.day}>
            <input
              type="checkbox"
              checked={filter.includes(a.day)}
              onChange={(e) =>
                setFilter(e.target.checked ? [...filter, a.day] : filter.filter((d) => d !== a.day))
              }
            />
            {a.title ?? (events.some((e) => e.day === a.day) ? tr("Blood draw") : tr("Event day"))} · {a.day}
            {a.end && a.end > a.day && " – " + a.end}
          </label>
        ))}
      </div>
      {enough &&
        episodes.map((a) => {
          const start = shiftDay(a.end ?? a.day, 1);
          const result = evaluate({ ...q, start, rules: effective }, tracks, today, q.zone);
          const back = returnRun(result.rows);
          return (
            <div className="question-episode" key={a.day}>
              <button type="button" className="btn btn-ghost" onClick={() => onPick(a.day)}>
                {a.day}
              </button>
              <div className="question-tiles">
                {result.rows.map((row) => (
                  <span
                    key={row.day}
                    data-met={row.met}
                    title={row.day + " · " + row.values.map((v) => v ?? "–").join(" / ")}
                  >
                    {row.met === null ? "?" : row.met ? "✓" : "–"}
                  </span>
                ))}
              </div>
              <span>{back ? tr("In range from {0}", back) : tr("No pair observed")}</span>
              {result.gaps.length > 0 && <b>{tr("Sources disagree")}</b>}
            </div>
          );
        })}
    </details>
  );
}
