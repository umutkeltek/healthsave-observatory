"use client";
import { usePageText } from "./I18nProvider";

import { useState, useTransition } from "react";

import type { ActionResult } from "../lib/actions";
import { abandonExperimentAction, analyzeExperimentAction } from "../lib/actions";
import { experimentStatus } from "../lib/experimentStatus";
import { runAction } from "../lib/session";

// Analyze / Stop controls for a running experiment. Analyze recomputes the
// controlled ABAB result now (and auto-completes once the window has elapsed);
// Stop abandons a still-collecting experiment.
export function ExperimentActions({ id, status }: { id: string; status: string }) {
  const tr = usePageText();
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);

  const run = (action: () => Promise<ActionResult>) =>
    startTransition(async () => {
      const result = await runAction(action);
      setError(result.ok ? null : (result.error ?? tr("Action failed.")));
    });

  const phase = experimentStatus(status);
  if (phase === "abandoned") return null;

  return (
    <div className="exp-action">
      <button
        type="button"
        className="btn"
        disabled={pending}
        onClick={() => run(() => analyzeExperimentAction(id))}
      >
        {pending ? tr("Working…") : tr("Analyze now")}
      </button>
      {phase === "collecting" && (
        <button
          type="button"
          className="btn btn-ghost"
          disabled={pending}
          onClick={() => run(() => abandonExperimentAction(id))}
        >
          {tr("Stop")}
        </button>
      )}
      {error && <span className="exp-error">{error}</span>}
    </div>
  );
}
