"use client";
import { usePageText } from "./I18nProvider";

import { useState, useTransition } from "react";

import type { ActionResult } from "../lib/actions";
import { markHabitDayAction, stopHabitTestAction } from "../lib/actions";
import { runAction } from "../lib/session";

function useHabitChange() {
  const tr = usePageText();
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const run = (change: () => Promise<ActionResult>) =>
    startTransition(async () => {
      const result = await runAction(change);
      setError(result.ok ? null : (result.error ?? tr("Action failed.")));
    });
  return { tr, pending, error, run };
}

// Marks the day the page shows, not the day of the click: a page left open
// over midnight still speaks of the day it names.
export function MissedToday({ id, day, missed }: { id: string; day: string; missed: boolean }) {
  const { tr, pending, error, run } = useHabitChange();
  return (
    <span className="habit-missed">
      {missed && <span role="status">{tr("Noted: not managed today.")}</span>}
      <button
        type="button"
        className="btn btn-ghost habit-small"
        disabled={pending}
        onClick={() => run(() => markHabitDayAction(id, day, !missed))}
      >
        {missed ? tr("Take it back") : tr("I did not manage it today")}
      </button>
      {error && <span className="exp-error" role="status">{error}</span>}
    </span>
  );
}

export function StopHabitTest({ id }: { id: string }) {
  const { tr, pending, error, run } = useHabitChange();
  const [asking, setAsking] = useState(false);
  if (!asking) {
    return (
      <button type="button" className="btn btn-ghost" onClick={() => setAsking(true)}>
        {tr("Stop the test")}
      </button>
    );
  }
  return (
    <div className="exp-action" role="group" aria-label={tr("Stop the test")}>
      <span className="habit-ask">{tr("A stopped test gives no answer and cannot go on later.")}</span>
      <button type="button" className="btn" disabled={pending} onClick={() => run(() => stopHabitTestAction(id))}>
        {pending ? tr("Working…") : tr("Stop it")}
      </button>
      <button type="button" className="btn btn-ghost" disabled={pending} onClick={() => setAsking(false)}>
        {tr("Go on with the test")}
      </button>
      {error && <span className="exp-error" role="status">{error}</span>}
    </div>
  );
}
