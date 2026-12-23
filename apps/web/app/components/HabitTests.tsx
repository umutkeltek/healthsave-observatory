import Link from "next/link";

import type { HabitTest } from "../lib/api";
import {
  answerText,
  answerTitle,
  averageLabel,
  dayName,
  daysName,
  lackingSides,
  missedText,
  outcomeName,
  sideLabel,
  testDays,
  todayLine,
} from "../lib/habitTests";
import { english } from "../lib/pageText";
import { MissedToday, StopHabitTest } from "./HabitTestActions";

type Text = { tr?: typeof english };

function Days({ tr = english, test }: { test: HabitTest } & Text) {
  const days = testDays(test);
  const come = days.filter((day) => day.side !== null);
  const kinds = [
    { className: "with", text: test.label_with },
    { className: "without", text: test.label_without },
    ...(come.length < days.length ? [{ className: "to-come", text: tr("still to come") }] : []),
    ...(test.missed_days.length > 0 ? [{ className: "missed", text: tr("not managed") }] : []),
  ];
  return (
    <>
      <div className="habit-days" role="img" aria-label={tr("{0} of {1} days of the test", come.length, days.length)}>
        {days.map(({ day, side, missed }) => (
          <span
            key={day}
            className={`habit-day ${side ?? "to-come"}${missed ? " missed" : ""}${day === test.day ? " now" : ""}`}
            title={`${dayName(day, tr)}${side ? ` · ${sideLabel(test, side)}` : ""}`}
          />
        ))}
      </div>
      <ul className="habit-key">
        {kinds.map((kind) => (
          <li key={kind.className}>
            <span className={`habit-day ${kind.className}`} aria-hidden="true" />
            {kind.text}
          </li>
        ))}
      </ul>
    </>
  );
}

// Progress only. A difference shown halfway would tempt anyone to stop at a
// moment that suits them, and chance gives such moments.
function RunningTest({ tr = english, test }: { test: HabitTest } & Text) {
  const over = test.day_number > test.total_days;
  return (
    <div className="habit-running">
      <h3 className="habit-words">“{test.habit}”</h3>
      <p className="habit-line">{todayLine(test, tr)}</p>
      {test.today && <MissedToday id={test.id} day={test.day} missed={test.today.missed} />}
      <Days tr={tr} test={test} />
      <p className="habit-note">
        {test.day_number === 0
          ? tr("{0} days, from {1} to {2}.", test.total_days, dayName(test.start_date, tr), dayName(test.last_day, tr))
          : over
            ? tr("Counted: {0} days with the habit, {1} without.", test.counted_with ?? 0, test.counted_without ?? 0)
            : tr("Day {0} of {1}, until {2}. Counted so far: {3} with the habit, {4} without.", test.day_number, test.total_days, dayName(test.last_day, tr), test.counted_with ?? 0, test.counted_without ?? 0)}{" "}
        {tr("Result: {0}.", outcomeName(test.outcome_metric_id, tr))}
      </p>
      {!over && (
        <p className="habit-note">
          {tr("You see no numbers before the end. A look halfway could show a difference that is only chance.")}
        </p>
      )}
      <StopHabitTest id={test.id} />
    </div>
  );
}

export function HabitAnswer({ tr = english, test }: { test: HabitTest } & Text) {
  const { result, outcome_metric_id: metric } = test;
  const missed = missedText(result?.days_missed ?? 0, tr);
  const lacking = test.answer === "not_enough_days" ? lackingSides(test) : [];
  const averages = result && result.mean_with !== null && result.mean_without !== null
    ? [
        { label: test.label_with, value: result.mean_with, days: result.days_with },
        { label: test.label_without, value: result.mean_without, days: result.days_without },
      ]
    : [];
  return (
    <div className="habit-answer">
      <h3 className="habit-words">“{test.habit}”</h3>
      <p className="habit-verdict">{answerTitle(test, tr)}</p>
      {answerText(test, tr).map((paragraph) => (
        <p className="habit-line" key={paragraph}>{paragraph}</p>
      ))}
      {lacking.length > 0 && (
        <ul className="habit-lacking">
          {lacking.map((part) => (
            <li key={part.first}>
              {tr("{0}, “{1}”: {2} of {3} counted days had a value", daysName(part.first, part.last, tr), sideLabel(test, part.side), part.with_value, part.possible)}
            </li>
          ))}
        </ul>
      )}
      <Days tr={tr} test={test} />
      {averages.length > 0 && (
        <table className="habit-averages">
          <caption>{tr("{0}, average per day", outcomeName(metric, tr))}</caption>
          <tbody>
            {averages.map((side) => (
              <tr key={side.label}>
                <th scope="row">{side.label}</th>
                <td>{averageLabel(metric, side.value, tr)}</td>
                <td>{tr("{0} days counted", side.days)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="habit-note">
        {tr("This is about you, in these {0} days", test.total_days)} ({daysName(test.start_date, test.last_day, tr)}).{missed && ` ${missed}`}
      </p>
    </div>
  );
}

function EarlierTests({ tr = english, tests }: { tests: HabitTest[] } & Text) {
  if (tests.length === 0) return null;
  return (
    <details className="calc">
      <summary>{tr("Earlier tests ({0})", tests.length)}</summary>
      {tests.map((test) =>
        test.status === "stopped" ? (
          <p className="habit-stopped" key={test.id}>
            {tr("“{0}”: started on {1} and stopped, so without an answer.", test.habit, dayName(test.start_date, tr))}
          </p>
        ) : (
          <HabitAnswer tr={tr} key={test.id} test={test} />
        ),
      )}
    </details>
  );
}

export function HabitTestsCard({ tr = english, tests }: { tests: HabitTest[] } & Text) {
  const running = tests.find((test) => test.status === "running");
  const newest = !running && tests[0]?.status === "finished" ? tests[0] : null;
  const earlier = tests.filter((test) => test !== running && test !== newest);
  return (
    <article className="card habit-tests">
      <h2>{running ? tr("Your test") : tr("Test a habit")}</h2>
      {running ? (
        <RunningTest tr={tr} test={running} />
      ) : (
        <>
          {newest ? (
            <HabitAnswer tr={tr} test={newest} />
          ) : (
            <p className="habit-line">
              {tr("Does one habit change something in your body? Live with it on some days and without it on others, for 32 days, and get one plain answer.")}
            </p>
          )}
          <Link className="btn" href="/experiments/new">{newest ? tr("Test another habit") : tr("Test a habit")}</Link>
        </>
      )}
      <EarlierTests tr={tr} tests={earlier} />
    </article>
  );
}

// One line on Today: what to do today, or that the answer is there.
export function HabitTodayLine({ tr = english, test }: { test: HabitTest } & Text) {
  const line = todayLine(test, tr);
  if (!line) return null;
  return (
    <section className="habit-today" aria-label={tr("Your test")}>
      <p>
        {test.today?.changes_today && <strong>{tr("Changes today.")} </strong>}
        {line} <Link href="/experiments">{test.answer ? tr("Read it") : tr("See the test")}</Link>
      </p>
      {test.today && <MissedToday id={test.id} day={test.day} missed={test.today.missed} />}
    </section>
  );
}
