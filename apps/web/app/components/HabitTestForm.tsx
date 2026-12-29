"use client";
import { usePageText } from "./I18nProvider";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, useTransition } from "react";

import { startHabitTestAction } from "../lib/actions";
import type { HabitTestChoices } from "../lib/api";
import {
  canMeasure,
  MAX_HABIT_LENGTH,
  MAX_LABEL_LENGTH,
  outcomeName,
  roughAmount,
  sideLabels,
} from "../lib/habitTests";
import { runAction } from "../lib/session";

// The browser stops at the most characters without a word, also in a long paste.
function Full({ text, most }: { text: string; most: number }) {
  const tr = usePageText();
  if (text.length < most) return null;
  return <span className="habit-hint habit-full" role="status">{tr("This field is full: {0} characters at most.", most)}</span>;
}

export function HabitTestForm({ options, preset = null }: { options: HabitTestChoices; preset?: string | null }) {
  const tr = usePageText();
  const router = useRouter();
  const form = useRef<HTMLFormElement>(null);
  const [habit, setHabit] = useState("");
  // null: follows the habit until the person writes other words.
  const [ownWith, setOwnWith] = useState<string | null>(null);
  const [ownWithout, setOwnWithout] = useState<string | null>(null);
  const choices = options.choices.filter((choice) => canMeasure(choice.metric_id));
  const [outcome, setOutcome] = useState<string | null>(
    choices.some((choice) => choice.enough && choice.metric_id === preset) ? preset : null,
  );
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);

  // What was typed or picked before the script ran is in the page but not in
  // the state (same as MomentForm).
  useEffect(() => {
    if (!form.current) return;
    const early = new FormData(form.current);
    const text = (name: string) => String(early.get(name) ?? "");
    if (text("habit")) setHabit(text("habit"));
    if (text("with")) setOwnWith(text("with"));
    if (text("without")) setOwnWithout(text("without"));
    if (text("outcome")) setOutcome(text("outcome"));
  }, []);

  const proposed = sideLabels(habit, tr);
  const labelWith = (ownWith ?? proposed.with).trim();
  const labelWithout = (ownWithout ?? proposed.without).trim();
  const same = labelWith !== "" && labelWith.toLowerCase() === labelWithout.toLowerCase();
  const complete = habit.trim() && labelWith && labelWithout && !same && outcome;
  const missing = complete
    ? null
    : !habit.trim()
      ? outcome ? tr("Write your habit.") : tr("Write your habit and choose one result.")
      : !labelWith || !labelWithout
        ? tr("Write the words for both kinds of days.")
        : same
          ? tr("Use different words for the two kinds of days.")
          : tr("Choose one result.");
  const enough = choices.filter((choice) => choice.enough);
  const notYet = choices.filter((choice) => !choice.enough);

  if (enough.length === 0) {
    return (
      <p className="empty">
        {tr("No measure has enough days for a test yet. A test needs a value on at least {0} of the last {1} days.", options.days_needed, options.days_looked_at)}
      </p>
    );
  }

  return (
    <form
      ref={form}
      className="habit-form"
      onSubmit={(event) => {
        event.preventDefault();
        if (!complete) return;
        startTransition(async () => {
          const result = await runAction(() =>
            startHabitTestAction({
              habit: habit.trim(),
              label_with: labelWith,
              label_without: labelWithout,
              outcome_metric_id: outcome,
            }),
          );
          if (result.ok) router.push("/experiments");
          else setError(result.error ?? tr("Could not start the test."));
        });
      }}
    >
      <label className="habit-field">
        <span>{tr("Your habit, in your own words")}</span>
        <input
          className="field-input"
          name="habit"
          type="text"
          maxLength={MAX_HABIT_LENGTH}
          placeholder={tr("no coffee after 14:00")}
          value={habit}
          onChange={(event) => setHabit(event.target.value)}
        />
        <Full text={habit} most={MAX_HABIT_LENGTH} />
      </label>
      <div className="field-grid">
        <label className="habit-field">
          <span>{tr("On days with the habit, show me")}</span>
          <input
            className="field-input"
            name="with"
            type="text"
            maxLength={MAX_LABEL_LENGTH}
            value={ownWith ?? proposed.with}
            onChange={(event) => setOwnWith(event.target.value)}
          />
          <Full text={ownWith ?? proposed.with} most={MAX_LABEL_LENGTH} />
        </label>
        <label className="habit-field">
          <span>{tr("On the other days, show me")}</span>
          <input
            className="field-input"
            name="without"
            type="text"
            maxLength={MAX_LABEL_LENGTH}
            value={ownWithout ?? proposed.without}
            onChange={(event) => setOwnWithout(event.target.value)}
          />
          <Full text={ownWithout ?? proposed.without} most={MAX_LABEL_LENGTH} />
        </label>
      </div>
      {same && <p className="exp-error">{tr("The two sides need different words.")}</p>}

      <fieldset className="habit-outcomes">
        <legend>{tr("What could it change? Choose one result.")}</legend>
        {enough.map((choice) => (
          <label key={choice.metric_id}>
            <input
              type="radio"
              name="outcome"
              value={choice.metric_id}
              checked={outcome === choice.metric_id}
              onChange={() => setOutcome(choice.metric_id)}
            />
            <span>{outcomeName(choice.metric_id, tr)}</span>
            {choice.could_find !== null && (
              <span className="habit-hint">{tr("finds about {0} or more", roughAmount(choice.metric_id, choice.could_find, tr))}</span>
            )}
          </label>
        ))}
        {notYet.map((choice) => (
          <label key={choice.metric_id} className="not-yet">
            <input type="radio" name="outcome" value={choice.metric_id} disabled />
            <span>{outcomeName(choice.metric_id, tr)}</span>
            <span className="habit-hint">{tr("not yet: {0} of {1} days", choice.days, options.days_needed)}</span>
          </label>
        ))}
        <p className="habit-note">
          {tr("The number comes from your own last weeks: a test finds a difference of that size about 8 times in 10. A smaller one usually stays hidden. You cannot change the result after the start.")}
        </p>
      </fieldset>

      <section className="habit-how" aria-label={tr("How the test works")}>
        <h3>{tr("How the test works")}</h3>
        <ul>
          <li>{tr("It starts tomorrow and takes 32 days: 16 with the habit and 16 without.")}</li>
          <li>{tr("Chance draws the order, 2, 4 or 6 days in a row. Today tells you every day which side it is.")}</li>
          <li>{tr("The first day, and the first day after each change, is not counted: what you did the day before still works in your body.")}</li>
          <li>{tr("You see no numbers before the end. A look halfway could show a difference that is only chance.")}</li>
          <li>{tr("A day goes wrong? Press “I did not manage it today” and go on. The day stays in the count.")}</li>
        </ul>
      </section>
      <p className="note">
        {tr("Do not test medicines, a treatment, or anything a doctor told you to do.")}
      </p>
      <div className="exp-action">
        <button className="btn" type="submit" disabled={pending || !complete} aria-describedby={missing ? "habit-missing" : undefined}>
          {pending ? tr("Starting…") : tr("Start the test")}
        </button>
        {missing && <span id="habit-missing" className="habit-hint">{missing}</span>}
        {error && <span className="exp-error" role="status">{error}</span>}
      </div>
    </form>
  );
}
