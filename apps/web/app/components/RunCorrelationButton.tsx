"use client";
import { usePageText } from "./I18nProvider";

import { useState, useTransition } from "react";

import { triggerAnalysisAction } from "../lib/actions";
import { refreshNote } from "../lib/checks";
import { runAction } from "../lib/session";

// "Compute relationships now" on /relationships. Says what the check did in the
// same words as the Refresh button.
export function RunCorrelationButton() {
  const tr = usePageText();
  const [pending, startTransition] = useTransition();
  const [note, setNote] = useState<string | null>(null);

  const run = () =>
    startTransition(async () => {
      setNote(null);
      const relationships = await runAction(() => triggerAnalysisAction("correlation_analysis"));
      setNote(refreshNote({ relationships }, tr).text);
    });

  return (
    <span className="brief-refresh">
      {pending && (
        <span className="brief-narrating mono" aria-live="polite">
          <span className="live-dot" aria-hidden />
          {tr("computing…")}
        </span>
      )}
      {!pending && note && (
        <span className="brief-note" role="status">
          {note}
        </span>
      )}
      <button type="button" className="btn btn-ghost" disabled={pending} onClick={run}>
        {tr("Compute now")}
      </button>
    </span>
  );
}
