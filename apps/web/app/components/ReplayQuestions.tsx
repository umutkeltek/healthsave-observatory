"use client";

import { useEffect, useRef, useState } from "react";
import { measurement, pairValues, sourceLabel, sourceOption } from "../lib/replayLabels";
import { usePageText } from "./I18nProvider";
import { QuestionAnswers } from "./QuestionAnswers";
import { nameFor, QuestionChart } from "./QuestionChart";
import { ReferenceWeeks } from "./ReplayHistory";
import { shiftDay, type Aim, type Anchor, type Experience, type Track } from "../lib/replay";
import {
  evaluate,
  evidence,
  matches,
  parsePhoneFile,
  initialTarget,
  snapshot,
  referenceRange,
  target,
  validQuestion,
  validDay,
  type CheckIn,
  type Entry,
  type Question,
  type Rule,
} from "../lib/questions";
import { planFromFile, previousQuestionKeys } from "../lib/questionBook";

type Props = {
  aim: Aim;
  earliest?: string;
  tracks: Track[];
  selected: Track[];
  lastDay: string;
  first: string;
  zone: string;
  today: string;
  sample: boolean;
  eventDay: string;
  feelings: Record<string, Experience>;
  anchors: Anchor[];
  onPick: (day: string) => void;
};

function suggested(t: Track, eventDay: string, sample: boolean, aim: Aim = "observe") {
  if (!sample) return initialTarget(t, eventDay, aim);
  const example = t.id === "activity.steps" ? 8000 : t.id === "sleep.duration" ? 480 : 60;
  return aim === "lower" ? target(t, null, example) : target(t, example, null);
}

function draft(p: Props): Question {
  const a = p.selected[0],
    b = p.selected.find((t) => t !== a && t.id === "sleep.duration") ?? p.selected[1];
  return {
    title: "",
    recorded: p.today,
    eventDay: p.eventDay,
    start: shiftDay(p.lastDay, 1),
    review: shiftDay(p.lastDay, 8),
    zone: p.zone,
    expected: null,
    reference: null,
    rules: [
      suggested(a, p.eventDay, p.sample, p.aim),
      ...(p.sample && b ? [suggested(b, p.eventDay, true)] : []),
    ],
  };
}

function RuleEditor({
  rule,
  stream,
  tracks,
  edit,
  aim,
}: {
  aim: Aim;
  rule: Rule;
  stream: Track;
  tracks: Track[];
  edit: (rule: Rule) => void;
}) {
  const tr = usePageText();
  const [op, setOp] = useState(
    rule.min === null && rule.max === null && aim === "lower"
      ? "max"
      : rule.max === null
        ? "min"
        : rule.min === null
          ? "max"
          : "range",
  );
  function field(key: "min" | "max") {
    return (
      <input
        type="number"
        aria-label={tr.label(nameFor(stream)) + " " + (key === "min" ? tr("Minimum") : tr("Maximum"))}
        value={Number.isFinite(rule[key]) ? rule[key]! : ""}
        min="0"
        step="any"
        onChange={(e) =>
          edit({
            ...rule,
            [key]: e.target.value === "" ? (op === "range" ? NaN : null) : e.target.valueAsNumber,
          })
        }
      />
    );
  }
  return (
    <div className="question-rule">
      <div>
        <strong>{tr.label(nameFor(stream))}</strong>
        <small>
          {sourceLabel(stream, tracks)} · {stream.unit} · {measurement(stream, tr)}
        </small>
      </div>
      <div>
        <select
          aria-label={tr("Target for {0}", tr.label(nameFor(stream)))}
          value={op}
          onChange={(e) => {
            const next = e.target.value;
            setOp(next);
            const v = rule.min ?? rule.max ?? (next === "range" ? NaN : null);
            edit({ ...rule, min: next === "max" ? null : v, max: next === "min" ? null : (rule.max ?? v) });
          }}
        >
          <option value="min">{tr("At least")}</option>
          <option value="max">{tr("At most")}</option>
          <option value="range">{tr("Between")}</option>
        </select>
        {op !== "max" && field("min")}
        {op === "range" && " – "}
        {op !== "min" && field("max")}
      </div>
    </div>
  );
}

function downloadEvidence(text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = "healthsave-question.json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function CheckInEditor({ check, set, today }: { check: CheckIn; set: (c: CheckIn) => void; today: string }) {
  const tr = usePageText();
  const [failed, fail] = useState(false);
  return (
    <details>
      <summary>
        {tr("How did I feel?")}
        {check.feeling
          ? " · " + tr.label({ better: "Better", same: "The same", worse: "Worse" }[check.feeling])
          : ""}
      </summary>
      <div className="question-fields">
        <label>
          {tr("Check-in date")}
          <input
            type="date"
            max={today}
            value={check.day}
            onChange={(e) => set({ ...check, day: e.target.value })}
          />
        </label>
        <label>
          {tr("My experience")}
          <select
            value={check.feeling ?? ""}
            onChange={(e) => set({ ...check, feeling: (e.target.value || null) as Experience })}
          >
            <option value="">{tr("Unspecified")}</option>
            <option value="better">{tr("Better")}</option>
            <option value="same">{tr("The same")}</option>
            <option value="worse">{tr("Worse")}</option>
          </select>
        </label>
      </div>
      <label>
        {tr("Private note")}
        <textarea
          autoComplete="off"
          rows={2}
          maxLength={2000}
          value={check.note}
          onChange={(e) => set({ ...check, note: e.target.value })}
        />
      </label>
      <p>
        {tr(
          "If your app has Daily check-in, save the day and export its JSON file. Importing replaces the draft check-in below this question.",
        )}
      </p>
      <label>
        {tr("Import a HealthSave check-in")}
        <input
          type="file"
          accept=".json,application/json"
          onChange={async (e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (!file) return;
            try {
              if (file.size > 16384) throw new Error();
              set(parsePhoneFile(await file.text(), today));
              fail(false);
            } catch {
              fail(true);
            }
          }}
        />
      </label>
      {failed && <p role="alert">{tr("Choose a HealthSave check-in dated today or earlier.")}</p>}
    </details>
  );
}

function PreviousQuestions() {
  const tr = usePageText();
  const [found, setFound] = useState(false);
  const [failed, fail] = useState(false);
  useEffect(() => {
    function check() {
      try {
        setFound(previousQuestionKeys(window.localStorage).length > 0);
      } catch {
        // New questions work even when browser storage is disabled.
      }
    }
    check();
    window.addEventListener("storage", check);
    return () => window.removeEventListener("storage", check);
  }, []);
  if (!found) return null;
  function remove() {
    if (
      !window.confirm(
        tr("Permanently remove all earlier Replay questions, notes and reviews from this browser?"),
      )
    )
      return;
    try {
      for (const key of previousQuestionKeys(window.localStorage)) window.localStorage.removeItem(key);
      setFound(false);
    } catch {
      fail(true);
    }
  }
  return (
    <div role="alert">
      <p>
        {tr(
          "An earlier version left questions in this browser. Replay no longer opens them. They remain readable in browser storage even after sign-out.",
        )}
      </p>
      <button type="button" className="btn btn-ghost" onClick={remove}>
        {tr("Remove earlier questions")}
      </button>
      {failed && <p>{tr("Could not remove the earlier questions. Check browser storage.")}</p>}
    </div>
  );
}

export function ReplayQuestions(p: Props) {
  const tr = usePageText();
  const [book, setBook] = useState<Entry[]>([]);
  const nextId = useRef(0);
  const [loaded, load] = useState<Entry | null>(null);
  const [dirty, setDirty] = useState(false);
  const [revision, reset] = useState(0);
  useEffect(() => {
    if (!dirty) return;
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = true;
    }
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  function discard() {
    if (dirty && !window.confirm(tr("Discard unsaved changes to this question?"))) return false;
    setDirty(false);
    reset((n) => n + 1);
    return true;
  }
  const [error, setError] = useState(false);
  const [confirm, ask] = useState<string | null>(null);
  function save(q: Question, checkIn: CheckIn | null, experience: Experience, fromFile = false) {
    const item: Entry = {
      id: String(++nextId.current),
      question: q,
      checkIn,
      experience,
      fromFile,
      firstReview: snapshot(evaluate(q, p.tracks, p.today, p.zone, p.earliest), p.today),
    };
    setError(false);
    setBook((old) => [item, ...old]);
    setDirty(false);
    load(item);
    ask(null);
  }
  function keep(item: Entry) {
    const firstReview = snapshot(evaluate(item.question, p.tracks, p.today, p.zone, p.earliest), p.today);
    if (!firstReview || item.firstReview) return;
    const next = { ...item, firstReview };
    setBook((old) => old.map((i) => (i.id === next.id ? next : i)));
    load(next);
  }
  function clear(item: Entry) {
    if (!discard()) return;
    setBook((old) => old.filter((e) => e.id !== item.id));
    load(null);
    ask(null);
  }
  const key = (loaded?.id ?? "draft") + "/" + revision;
  return (
    <section className="questions" aria-label={tr("My questions")}>
      <div className="question-spread">
        <h3>{tr("My questions")}</h3>
        {book.length > 0 && (
          <select
            aria-label={tr("Saved questions")}
            value={loaded?.id ?? ""}
            onChange={(e) => {
              if (!discard()) return;
              load(book.find((b) => b.id === e.target.value) ?? null);
              ask(null);
            }}
          >
            <option value="">{tr("New question")}</option>
            {book.map((b, i) => (
              <option key={b.id} value={b.id}>
                {book.length - i} · {b.question.title || b.question.start}
                {p.today >= b.question.review ? " · " + tr("Ready to review") : ""}
              </option>
            ))}
          </select>
        )}
      </div>
      {!p.sample && (
        <>
          <PreviousQuestions />
          <p>
            {tr(
              "Questions, notes, feelings and reviews last only on this page. Leaving, reloading, signing out or changing reading history clears them. Switching people in any tab or changing your day start or time zone also clears them. A failed connection to your server can also clear them.",
            )}
          </p>
          <details>
            <summary>{tr("Review a prediction later")}</summary>
            <p>
              {tr(
                "Download question JSON under Show the evidence before you leave. Open it here later to check the targets and prediction against your current readings. Only open your own files.",
              )}
            </p>
            <label>
              {tr("Open question JSON")}
              <input
                type="file"
                accept=".json,application/json"
                onChange={async (e) => {
                  const file = e.target.files?.[0];
                  e.target.value = "";
                  if (!file) return;
                  try {
                    if (file.size > 262144) throw new Error();
                    const q = planFromFile(await file.text(), p.today);
                    if (discard()) save(q, null, null, true);
                  } catch {
                    setError(true);
                  }
                }}
              />
            </label>
            {error && (
              <p role="alert">{tr("Choose a question JSON file from your own Replay, not the demo.")}</p>
            )}
          </details>
        </>
      )}
      {loaded && (
        <div className="question-spread">
          <b>
            {loaded.fromFile ? tr("Plan from file") : loaded.question.title || tr("Saved question")} ·{" "}
            {loaded.question.recorded}
          </b>
          <button type="button" className="btn btn-ghost" onClick={() => discard() && load(null)}>
            {tr("Follow Replay")}
          </button>
          <button
            type="button"
            className="btn btn-ghost"
            onClick={() => (confirm === loaded.id ? clear(loaded) : ask(loaded.id))}
          >
            {confirm === loaded.id ? tr("Confirm removal") : tr("Remove this version")}
          </button>
          {confirm === loaded.id && (
            <button type="button" className="btn btn-ghost" onClick={() => ask(null)}>
              {tr("Cancel")}
            </button>
          )}
        </div>
      )}
      <QuestionView
        key={key}
        {...p}
        entry={loaded}
        save={save}
        keep={keep}
        dirty={dirty}
        mark={() => setDirty(true)}
        reset={() => {
          if (discard()) load(null);
        }}
        onPick={(d) => {
          p.onPick(d);
        }}
      />
    </section>
  );
}

function QuestionView(
  p: Props & {
    entry: Entry | null;
    keep: (item: Entry) => void;
    dirty: boolean;
    mark: () => void;
    reset: () => void;
    save: (q: Question, c: CheckIn | null, experience: Experience) => void;
  },
) {
  const tr = usePageText();
  // Once edited, a draft keeps its original week and measurements even if
  // the person explores another date or device in Replay above it.
  const [working, setWorking] = useState<Question | null>(null);
  const [origin, setOrigin] = useState<{ start: string; aim: Aim } | null>(null);
  const q = working ?? p.entry?.question ?? draft(p);
  function change(next: Question) {
    if (!working) setOrigin({ start: q.start, aim: p.aim });
    setWorking(next);
    p.mark();
  }
  const [check, set] = useState<CheckIn | null>(p.entry?.checkIn ?? null);
  const [editing, edit] = useState(!p.entry);
  const [version, bump] = useState(0);
  const [include, allow] = useState(false);
  const current = check ?? { day: p.today, feeling: null, note: "" };
  const streams = q.rules.flatMap((rule) => p.tracks.filter((t) => matches(t, rule)));
  const result = evaluate(q, p.tracks, p.today, p.zone, p.earliest);
  const human =
    current.feeling && tr.label({ better: "Better", same: "The same", worse: "Worse" }[current.feeling]);
  // A feeling belongs to one interval. Keep it with that draft during
  // exploration, without carrying it into a prediction for another week.
  const experience = p.entry
    ? q.start === p.entry.question.start
      ? (p.entry.experience ?? null)
      : null
    : q.start === (origin?.start ?? shiftDay(p.lastDay, 1))
      ? (p.feelings[q.eventDay + "/" + q.start] ?? null)
      : null;
  const feelings = (
    <>
      {experience && (
        <p className="question-reflection">
          {tr("Replay check-in")} ·{" "}
          {tr.label({ better: "Better", same: "The same", worse: "Worse" }[experience])}
        </p>
      )}
      {human && (
        <p className="question-reflection">
          {tr("My experience")} · {current.day} · <b>{human}</b>
        </p>
      )}
    </>
  );
  const labels = {
    matched: tr("Prediction matched"),
    missed: tr("Prediction missed"),
    observed: tr("Week observed"),
    inconclusive: tr("Inconclusive"),
  };
  const original = !editing && p.entry?.firstReview;
  const history = original && (
    <p>
      {tr("First review")} · {original.date} · {labels[original.verdict]} · {original.hits.length}/7 ·{" "}
      {original.hits.join(", ") || "–"}
      {original.unknown.length > 0 && (
        <>
          {" "}
          · {tr("Unknown days")} · {original.unknown.join(", ")}
        </>
      )}
    </p>
  );
  const reset = p.dirty && (
    <button type="button" className="btn btn-ghost" onClick={p.reset}>
      {tr("Discard draft and follow Replay")}
    </button>
  );
  if (
    result.verdict === "unavailable" ||
    (!editing && result.verdict === "outside") ||
    streams.length !== q.rules.length
  )
    return (
      <>
        <p role="status">
          {q.start} ·{" "}
          {result.verdict === "outside"
            ? tr("This week is outside the loaded dates. Choose a longer reading history.")
            : tr(
                "This question needs its original device, units, time zone and day start. No substitute was used.",
              )}
        </p>
        {q.expected !== null && <p>{tr("Predicted {0} days", q.expected)}</p>}
        {history}
        {feelings}
        {current.note && (
          <p>
            {tr("Private note")} · {current.note}
          </p>
        )}
        {reset}
      </>
    );
  const outside = result.verdict === "outside";
  // Export the plan as recorded. Saving a revision below uses today's date,
  // but an older prediction must retain its original forecast date.
  const ok = !outside && validQuestion(q);
  const earliestReview = shiftDay(q.start, 7);
  const invalidReview = !validDay(q.review) || q.review < earliestReview;
  const start = q.start,
    end = shiftDay(start, 6);
  const verdict =
    result.verdict === "outside"
      ? ""
      : result.verdict === "pending"
        ? tr("Review on {0}", q.review)
        : labels[result.verdict];
  const text = ok
    ? JSON.stringify(evidence(q, result, current, p.sample, include, experience ?? null), null, 2)
    : "";
  const ready =
    !outside &&
    validQuestion({ ...q, recorded: p.today }) &&
    ((!current.feeling && !current.note.trim()) || (!!current.day && current.day <= p.today));
  const available = p.tracks.filter((t) => t.id !== streams[0].id);
  const comparison = tr("{0} of 7 days met all targets", result.hits.length);
  const line = (r: Rule) =>
    [r.min === null ? "" : "≥ " + r.min, r.max === null ? "" : "≤ " + r.max].filter(Boolean).join(" · ");
  return (
    <>
      <div className="question-spread">
        <h4>
          {outside
            ? tr("This week is outside the loaded dates. Choose a longer reading history.")
            : ok
              ? result.unknown.length === 7
                ? tr("No paired readings yet")
                : comparison
              : invalidReview
                ? tr("Check the review date")
                : tr("Set a target to compare these days")}
        </h4>
        <span>
          {start} – {end}
        </span>
      </div>
      {history}
      {feelings}
      {reset}
      {editing ? (
        <>
          <p>
            {p.sample
              ? tr("Example targets. Try changing either one.")
              : tr("Choose your own targets. A missing day stays unknown.")}
          </p>
          {q.rules.map((rule, i) => (
            <RuleEditor
              key={version + rule.source + (origin?.aim ?? p.aim)}
              aim={i === 0 ? p.aim : "observe"}
              stream={streams[i]}
              tracks={p.tracks}
              rule={rule}
              edit={(next) => {
                change({ ...q, reference: null, rules: q.rules.map((r, j) => (i === j ? next : r)) });
              }}
            />
          ))}
          {available.length > 0 && (
            <label className="question-spread">
              {tr("Also protect")}
              <select
                value={q.rules[1]?.source ?? ""}
                onChange={(e) => {
                  const t = available.find((t) => t.key === e.target.value);
                  change({
                    ...q,
                    reference: null,
                    rules: t ? [q.rules[0], suggested(t, q.eventDay ?? p.eventDay, p.sample)] : [q.rules[0]],
                  });
                }}
              >
                <option value="">{tr("One target only")}</option>
                {available.map((t) => (
                  <option key={t.key} value={t.key}>
                    {tr.label(nameFor(t))} · {sourceOption(t, p.tracks, tr)}
                  </option>
                ))}
              </select>
            </label>
          )}
        </>
      ) : (
        <>
          {q.rules.map((r, i) => (
            <div key={r.source} className="question-spread">
              <b>
                {tr.label(nameFor(streams[i]))} · {sourceLabel(streams[i], p.tracks)} · {measurement(streams[i], tr)}
              </b>
              {line(r)} {r.unit}
            </div>
          ))}
          <button
            type="button"
            className="btn btn-ghost"
            onClick={() => {
              edit(true);
              change({ ...q, recorded: p.today, expected: null });
            }}
          >
            {tr("Revise as a new question")}
          </button>
        </>
      )}
      {q.reference && (
        <p>
          {tr("Reference week ending")} · {q.reference}
        </p>
      )}
      {ok && (
        <>
          <QuestionChart streams={streams} review={result} rules={q.rules} />
          <p>{tr("Dashed lines show targets. Tap a date for readings. ? means missing or still ahead.")}</p>
          <div className="question-spread">
            <b>{verdict}</b>
            {q.expected !== null && <span>{tr("Predicted {0} days", q.expected)}</span>}
          </div>
          {!editing && p.entry && !original && result.verdict !== "pending" && (
            <button type="button" className="btn btn-ghost" onClick={() => p.keep(p.entry!)}>
              {tr("Keep this first review on this page")}
            </button>
          )}
          {result.gaps.length > 0 && (
            <p role="status">
              {tr("Differences between comparable readings")} ·{" "}
              {result.gaps.map(g => {
                const selected = streams[g.index];
                const other = p.tracks.find(t => t.key === g.other_source)!;
                const [left, right] = pairValues(g.left, g.right, tr);
                return tr("{0} on {1} · {2} recorded {3}, {4} recorded {5}.",
                  tr.label(nameFor(selected)), g.day, sourceLabel(selected, p.tracks),
                  left + " " + tr.label(selected.unit), sourceLabel(other, p.tracks), right + " " + tr.label(other.unit));
              }).join(" ")}
            </p>
          )}
          <QuestionAnswers result={result} streams={streams} />
          <details className="question-proof">
            <summary>
              {tr("Show the evidence")} · {tr("Export")}
            </summary>
            <p>
              {tr("Days meeting all targets")} · {result.hits.join(", ") || "–"}
            </p>
            <p>
              {tr("Unknown days")} · {result.unknown.join(", ") || "–"}
            </p>
            <p>
              {tr(
                "Partial days, travel and other changes could affect the result. A check-in describes one date. Timing alone cannot show cause.",
              )}
            </p>
            <p>
              {tr(
                "This file includes the seven dates, target readings, device codes, differences between comparable readings, time zone and prediction. Question text and notes stay private. No AI receives it automatically.",
              )}
            </p>
            {(human || experience) && (
              <label>
                <input type="checkbox" checked={include} onChange={(e) => allow(e.target.checked)} />{" "}
                {tr("Include the feelings shown and the check-in date")}
              </label>
            )}
            <details>
              <summary>{tr("Preview JSON")}</summary>
              <code>{text}</code>
            </details>
            <button type="button" className="btn btn-ghost" onClick={() => downloadEvidence(text)}>
              {tr("Download question JSON")}
            </button>
          </details>
        </>
      )}
      {editing ? (
        <>
          <ReferenceWeeks
            q={q}
            tracks={p.tracks}
            streams={streams}
            anchors={p.anchors}
            selectedDay={p.eventDay}
            lastDay={p.lastDay}
            today={p.today}
            first={p.first}
            onPick={p.onPick}
            onUse={(week) => {
              change({ ...q, reference: week, rules: streams.map((t) => referenceRange(t, week)!) });
              bump(version + 1);
            }}
          />
          <CheckInEditor
            check={current}
            set={(c) => {
              change(q);
              set(c);
              allow(false);
            }}
            today={p.today}
          />
          <details>
            <summary>{tr("Save a question or make a prediction")}</summary>
            <label>
              {tr("My question")}
              <input
                autoComplete="off"
                maxLength={200}
                placeholder={tr("Can I walk more and still sleep enough?")}
                value={q.title}
                onChange={(e) => change({ ...q, title: e.target.value })}
              />
            </label>
            <div className="question-fields">
              <label>
                {tr("Week starting")}
                <input
                  type="date"
                  value={q.start}
                  min={p.earliest}
                  onChange={(e) => {
                    if (e.target.value)
                      change({
                        ...q,
                        start: e.target.value,
                        review: shiftDay(e.target.value, 7),
                        expected: null,
                      });
                  }}
                />
              </label>
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() =>
                  change({ ...q, start: shiftDay(p.today, 1), review: shiftDay(p.today, 8), expected: null })
                }
              >
                {tr("Start tomorrow")}
              </button>
              <label>
                {tr("Review date")}
                <input
                  type="date"
                  value={q.review}
                  min={earliestReview}
                  aria-invalid={invalidReview}
                  onChange={(e) => change({ ...q, review: e.target.value })}
                />
              </label>
              {invalidReview && (
                <p role="alert">{tr("Choose a review date on or after {0}.", earliestReview)}</p>
              )}
              {q.start > p.today && (
                <label>
                  {tr("Predicted days meeting all targets")}
                  <select
                    value={q.expected ?? ""}
                    onChange={(e) =>
                      change({ ...q, expected: e.target.value === "" ? null : Number(e.target.value) })
                    }
                  >
                    <option value="">{tr("Unspecified")}</option>
                    {Array.from({ length: 8 }, (_, i) => (
                      <option key={i}>{i}</option>
                    ))}
                  </select>
                </label>
              )}
            </div>
            <p>
              {p.sample
                ? tr("Sample questions last until you leave this page.")
                : tr(
                    "Switching people in any tab or changing your reading history, day start or time zone clears saved questions and notes. A failed connection to your server can also clear them. Download the JSON to review a prediction later. It omits notes and question text.",
                  )}
            </p>
            <button
              type="button"
              className="btn"
              disabled={!ready}
              onClick={() =>
                p.save(
                  { ...q, recorded: p.today },
                  current.feeling || current.note.trim() ? current : null,
                  experience,
                )
              }
            >
              {p.entry ? tr("Save new version") : tr("Save question")}
            </button>
          </details>
        </>
      ) : p.entry?.checkIn?.note ? (
        <p>
          {tr("Private note")} · {p.entry.checkIn.note}
        </p>
      ) : null}
    </>
  );
}
