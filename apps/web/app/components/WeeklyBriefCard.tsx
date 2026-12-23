import { english } from "../lib/pageText";
import type { CSSProperties } from "react";

import { type AnalyticalTimeBasis, localDate } from "../lib/analyticalTime";
import type { InsightsLatest, Narrative, NarratorRun, NarrativeHistoryItem } from "../lib/api";
import { BRIEF_NOTE, briefParagraphs, briefRead } from "../lib/textPresentation";
import { RefreshInsightsButton } from "./RefreshInsightsButton";

function formatDate(iso: string | null, basis: AnalyticalTimeBasis, tr = english): string {
  if (!iso) return "";
  return localDate(iso, basis, tr, { month: "short", day: "numeric" });
}

function hoursOld(iso: string | null, now: number = Date.now()): number | null {
  if (!iso) return null;
  return (now - new Date(iso).getTime()) / 3_600_000;
}

// A weekly brief is current for 8 days, a daily briefing for 36 hours.
const WEEKLY_STALE_HOURS = 24 * 8;
const DAILY_STALE_HOURS = 36;

/**
 * The brief the card shows: the weekly rollup while it is current, otherwise
 * whichever brief is newer - a weekly from weeks ago never hides today's
 * briefing. With only one brief, that one (the card marks it stale).
 */
export function pickBrief(latest: InsightsLatest, now: number = Date.now()): Narrative | null {
  const weekly = latest.weekly_summary;
  const daily = latest.daily_briefing;
  if (!weekly || !daily) return weekly ?? daily ?? null;
  const weeklyAge = hoursOld(weekly.created_at, now);
  if (weeklyAge !== null && weeklyAge <= WEEKLY_STALE_HOURS) return weekly;
  const time = (brief: Narrative) => Date.parse(brief.created_at ?? "") || 0;
  return time(daily) > time(weekly) ? daily : weekly;
}

function lastNarratorRun(latest: InsightsLatest): NarratorRun | null {
  const candidates = [latest.runs?.weekly_summary, latest.runs?.daily_briefing].filter(
    (run): run is NarratorRun => Boolean(run),
  );
  if (candidates.length === 0) return null;
  candidates.sort((a, b) => (b.at ?? "").localeCompare(a.at ?? ""));
  return candidates[0];
}

function RunStatusLine({ tr = english, run, basis }: { run: NarratorRun | null; basis: AnalyticalTimeBasis } & { tr?: typeof english }) {
  if (!run) return null;

  if (run.status === "failed") {
    return (
      <p className="brief-run-status brief-run-failed">
        {tr("Refresh did not finish")}{run.at ? ` - ${formatDate(run.at, basis, tr)}` : ""}.{" "}
        <a href="/intelligence">{tr("Check Intelligence settings.")}</a>
      </p>
    );
  }

  if (run.status === "skipped") {
    return (
      <p className="brief-run-status">
        {tr("Brief paused")}{run.at ? ` - ${formatDate(run.at, basis, tr)}` : ""}{tr(". Add a little more history and try again.")}
      </p>
    );
  }

  return null;
}

function briefParts(brief: Narrative, tr = english) {
  const paragraphs = briefParagraphs(brief.narrative);
  const read = briefRead(brief.narrative);
  return {
    lead: read.lead ?? paragraphs[0] ?? tr("Your recent data is ready to review."),
    takeaways: read.takeaways,
    suggestion: read.suggestion,
    paragraphs,
  };
}

export function WeeklyBriefCard({ tr = english,
  latest,
  narratorOff = false,
  history = [],
  evidenceHref,
  basis,
}: {
  latest: InsightsLatest | null;
  narratorOff?: boolean;
  history?: NarrativeHistoryItem[];
  // When set (the findings page), the brief links its claim to the evidence
  // cards rendered below it on the same page.
  evidenceHref?: string;
  basis: AnalyticalTimeBasis;
} & { tr?: typeof english }) {
  if (!latest) {
    return (
      <article className="card brief brief-clean">
        <h2>{tr("Weekly Brief")}</h2>
        <p className="empty">{tr("Could not load your brief. Check the sync app and refresh.")}</p>
      </article>
    );
  }

  // Prefer the weekly rollup while it is current; otherwise the newer brief.
  const brief: Narrative | null = pickBrief(latest);
  const lastRun = lastNarratorRun(latest);

  if (!brief) {
    return (
      <article className="card brief brief-clean">
        <div className="brief-head">
          <div>
            <h2>{tr("Weekly Brief")}</h2>
            {!narratorOff && (
              <p className="brief-kicker">{tr("A short read appears here once enough data is synced.")}</p>
            )}
          </div>
          <RefreshInsightsButton briefsOff={narratorOff} />
        </div>

        <p className="empty">
          {narratorOff ? (
            <>
              {tr("Briefs are off. Findings work without them.")}{" "}
              <a href="/intelligence">{tr("How to turn briefs on")}</a>.
            </>
          ) : lastRun?.status === "failed" ? (
            tr("The last refresh did not finish.")
          ) : (
            tr("No brief yet. Sync a few days of data, then refresh.")
          )}
        </p>

        {!narratorOff && <RunStatusLine tr={tr} run={lastRun} basis={basis} />}
      </article>
    );
  }

  const scope = brief.insight_type === "weekly_summary" ? tr("This week") : tr("Today");
  const when = brief.created_at ? ` - ${formatDate(brief.created_at, basis, tr)}` : "";
  const age = hoursOld(brief.created_at);
  const staleAfter = brief.insight_type === "weekly_summary" ? WEEKLY_STALE_HOURS : DAILY_STALE_HOURS;
  const stale = age !== null && age > staleAfter;
  const { lead, takeaways, suggestion, paragraphs } = briefParts(brief, tr);
  const previous = history.filter((item) => item.narrative !== brief.narrative).slice(0, 5);

  return (
    <article className="card brief brief-clean">
      <div className="brief-head">
        <div>
          <h2>{tr("Weekly Brief")}</h2>
          <p className="brief-kicker">
            {scope}
            {when} {tr("- saved locally")}
            {stale && <span className="brief-stale">{tr("Refresh suggested")}</span>}
          </p>
        </div>
        <RefreshInsightsButton briefsOff={narratorOff} />
      </div>

      {lastRun?.status === "failed" && brief.created_at !== null && (lastRun.at ?? "") > brief.created_at && (
        <RunStatusLine tr={tr} run={lastRun} basis={basis} />
      )}

      <section className="brief-main-read" aria-label={tr("Main read")}>
        <span className="brief-label">{tr("Main read")}</span>
        <p className="anim-rise" style={{ "--i": 0 } as CSSProperties}>
          {lead}
        </p>
      </section>

      {takeaways.length > 0 && (
        <ul className="brief-takeaways" aria-label={tr("Supporting points")}>
          {takeaways.map((takeaway) => (
            <li key={takeaway}>
              <span className="brief-dot" aria-hidden />
              <span>{takeaway}</span>
            </li>
          ))}
        </ul>
      )}

      {suggestion && (
        <section className="brief-suggestion" aria-label={tr("Try this")}>
          <span className="brief-label">{tr("Try this")}</span>
          <p>{suggestion}</p>
        </section>
      )}

      <p className="brief-disclaimer">{tr.label(BRIEF_NOTE)}</p>

      {evidenceHref && (
        <a className="brief-evidence-link" href={evidenceHref}>
          {tr("See the evidence ↓")}
        </a>
      )}

      {paragraphs.length > 0 && (
        <details className="brief-history brief-more">
          <summary>{tr("Read full brief")}</summary>
          <div className="brief-body">
            {paragraphs.map((paragraph, index) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: stable split of one narrative string.
              <p key={index}>{paragraph}</p>
            ))}
          </div>
        </details>
      )}

      {previous.length > 0 && (
        <details className="brief-history">
          <summary>{tr("Earlier briefs")}</summary>
          <ul>
            {previous.map((item) => (
              <li key={`${item.insight_type}-${item.created_at}`}>
                <span className="brief-history-meta mono">
                  {item.insight_type === "weekly_summary" ? tr("weekly") : tr("daily")} - {formatDate(item.created_at, basis, tr)}
                </span>
                <p>{briefParagraphs(item.narrative).join("\n\n")}</p>
              </li>
            ))}
          </ul>
        </details>
      )}
    </article>
  );
}
