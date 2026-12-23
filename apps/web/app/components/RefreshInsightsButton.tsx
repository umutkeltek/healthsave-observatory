"use client";
import { usePageText } from "./I18nProvider";

import { useState, useTransition } from "react";

import { type TriggerAnalysisResult, triggerAnalysisAction } from "../lib/actions";
import { outcomeOf, type RefreshNote, refreshNote } from "../lib/checks";
import { runAction } from "../lib/session";

/** Today's briefing stands in only when the weekly brief is switched off. */
export function needsDailyFallback(weekly: TriggerAnalysisResult): boolean {
  return outcomeOf(weekly) === "disabled";
}

// Refresh the visible brief plus its supporting checks. The UI calls this the
// brief, not narration, because users do not need to know internal job names.
// With briefs off (`briefsOff`, which the card around it says) only the checks run.
export function RefreshInsightsButton({ briefsOff = false }: { briefsOff?: boolean } = {}) {
  const tr = usePageText();
  const [pending, startTransition] = useTransition();
  const [note, setNote] = useState<RefreshNote | null>(null);

  const trigger = (type: Parameters<typeof triggerAnalysisAction>[0]) =>
    runAction(() => triggerAnalysisAction(type));

  // Prefer the weekly brief, then fall back to today's briefing when weekly is disabled.
  const runBriefing = async () => {
    const weekly = await trigger("weekly_summary");
    return needsDailyFallback(weekly) ? trigger("daily_briefing") : weekly;
  };

  const run = () =>
    startTransition(async () => {
      setNote(null);
      const [recovery, relationships, brief] = await Promise.all([
        trigger("recovery_check"),
        trigger("correlation_analysis"),
        briefsOff ? undefined : runBriefing(),
      ]);
      setNote(refreshNote({ recovery, relationships, brief }, tr));
    });

  return (
    <span className="brief-refresh">
      {pending && (
        <span className="brief-narrating mono" aria-live="polite">
          <span className="live-dot" aria-hidden />
          {tr("analyzing...")}
        </span>
      )}
      {!pending && note && (
        <span className="brief-note" role="status">
          {note.text}
          {note.briefOff && (
            <>
              {" "}
              <a href="/intelligence">{tr("How to turn briefs on")}</a>
            </>
          )}
        </span>
      )}
      <button type="button" className="btn btn-ghost" disabled={pending} onClick={run}>
        {tr("Refresh")}
      </button>
    </span>
  );
}
