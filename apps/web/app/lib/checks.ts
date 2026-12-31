// What the server's own checks did after a press on Refresh, and when they run
// by themselves. Both in words a person can act on.

import type { TriggerAnalysisResult, TriggerOutcome } from "./actions";
import { english } from "./pageText";

export type ScheduledCheck = { enabled: boolean; cron: string; after_sync: boolean };
export type Checks = Record<
  "anomaly_check" | "recovery_check" | "trend_analysis" | "correlation_analysis" | "daily_briefing" | "weekly_summary",
  ScheduledCheck
>;

// What `healthsave setup` switches on, at the times of config.yaml.example: said
// for a server that is older than its dashboard and does not report its own.
const STANDARD_SETUP: Checks = {
  anomaly_check: { enabled: true, cron: "*/30 * * * *", after_sync: true },
  recovery_check: { enabled: true, cron: "0 6 * * *", after_sync: false },
  trend_analysis: { enabled: true, cron: "0 9 * * 1", after_sync: false },
  correlation_analysis: { enabled: true, cron: "0 10 1 * *", after_sync: false },
  daily_briefing: { enabled: false, cron: "0 7 * * *", after_sync: false },
  weekly_summary: { enabled: false, cron: "0 8 * * 1", after_sync: false },
};

const WEEKDAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];

function weekdayName(field: string, locale: string): string | null {
  const number = /^[0-7]$/.test(field) ? Number(field) % 7 : WEEKDAYS.indexOf(field.toLowerCase());
  if (number < 0) return null;
  // 2026-11-01 is a Sunday.
  return new Date(Date.UTC(2026, 10, 1 + number)).toLocaleDateString(locale, { weekday: "long", timeZone: "UTC" });
}

/** A cron line in words. One that has no short name is not guessed at. */
export function whenItRuns(cron: string, tr = english): string {
  const [minute = "", hour = "", day = "", month = "", weekday = "", ...rest] = cron.trim().split(/\s+/);
  const unnamed = tr("at the times set on the server");
  if (rest.length > 0 || month !== "*") return unnamed;
  const every = /^\*\/([1-9]\d?)$/.exec(minute);
  if (every && hour === "*" && day === "*" && weekday === "*") return tr("every {0} minutes", every[1]);
  if (!/^[0-5]?\d$/.test(minute) || !/^([01]?\d|2[0-3])$/.test(hour)) return unnamed;
  const time = `${hour.padStart(2, "0")}:${minute.padStart(2, "0")}`;
  if (day === "*" && weekday === "*") return tr("every day at {0}", time);
  if (day === "*") {
    const name = weekdayName(weekday, tr.locale);
    return name ? tr("every week, {0} at {1}", name, time) : unnamed;
  }
  if (weekday === "*" && /^([1-9]|[12]\d|3[01])$/.test(day)) return tr("every month, day {0} at {1}", day, time);
  return unnamed;
}

/** One line on which checks run by themselves, from the server's own settings. */
export function checksLine(checks: Checks | undefined, tr = english): string {
  const set = checks ?? STANDARD_SETUP;
  const brief = set.daily_briefing.enabled ? set.daily_briefing : set.weekly_summary;
  const rows: [string, ScheduledCheck][] = [
    [tr("unusual readings"), set.anomaly_check],
    [tr("recovery score"), set.recovery_check],
    [tr("trends"), set.trend_analysis],
    [tr("relationships"), set.correlation_analysis],
    [tr("AI brief"), brief],
  ];
  const on = rows.filter(([, check]) => check.enabled);
  if (on.length === 0) {
    return tr("No check runs by itself: all of them are switched off in this server's settings (config.yaml or .env).");
  }
  const times = on
    .map(([name, check]) => {
      const when = whenItRuns(check.cron, tr);
      return `${name} ${check.after_sync ? tr("{0} and after a sync", when) : when}`;
    })
    .join("; ");
  if (!checks) return tr("In the standard setup these checks run by themselves: {0}.", times);
  const off = rows.filter(([, check]) => !check.enabled).map(([name]) => name);
  const line = tr("These checks run by themselves: {0}.", times);
  return off.length > 0 ? `${line} ${tr("Switched off on this server: {0}.", listed(off, tr))}` : line;
}

function listed(names: string[], tr = english): string {
  return new Intl.ListFormat(tr.locale, { type: "conjunction" }).format(names);
}

export type RefreshedCheck = "recovery" | "relationships" | "brief";
export type RefreshNote = { text: string; briefOff: boolean };

// A result without an outcome came from outside the action (a signed-out
// session, say): a failure if not ok.
export function outcomeOf(result: TriggerAnalysisResult): TriggerOutcome {
  return result.outcome ?? (result.ok ? "completed" : "failed");
}

/** What an error from the trigger request means: 409 = switched off, no answer in time = still at work. */
export function outcomeOfError(error: unknown): TriggerOutcome {
  const { status, timedOut } = (error ?? {}) as { status?: unknown; timedOut?: unknown };
  if (status === 409) return "disabled";
  return timedOut === true ? "running" : "failed";
}

// A server path or the action's own "could not run" adds nothing to "did not finish".
function reasonOf(result: TriggerAnalysisResult, tr = english): string | null {
  const error = result.error;
  return !error || error.startsWith("/") || error.startsWith(tr("Could not run the analysis.")) ? null : error;
}

/** What a refresh did, check by check, decided from each outcome and never from the wording of an error. */
export function refreshNote(results: Partial<Record<RefreshedCheck, TriggerAnalysisResult>>, tr = english): RefreshNote {
  const names: Record<RefreshedCheck, string> = {
    recovery: tr("recovery score"),
    relationships: tr("relationships"),
    brief: tr("AI brief"),
  };
  const asked = (Object.keys(names) as RefreshedCheck[]).flatMap((check) => {
    const result = results[check];
    return result ? [{ check, result, outcome: outcomeOf(result) }] : [];
  });
  const briefOff = asked.some(({ check, outcome }) => check === "brief" && outcome === "disabled");

  const reasons = new Set(asked.map(({ result, outcome }) => (outcome === "failed" ? reasonOf(result, tr) : null)));
  const [reason] = reasons;
  if (asked.length > 1 && reasons.size === 1 && reason) return { text: reason, briefOff };

  const having = (outcome: TriggerOutcome) => asked.filter((item) => item.outcome === outcome);
  const named = (items: typeof asked) => listed(items.map(({ check }) => names[check]), tr);
  const lines: string[] = [];
  if (having("completed").length > 0) lines.push(tr("Updated: {0}.", named(having("completed"))));
  if (having("skipped").length > 0) lines.push(tr("Nothing new: {0}.", named(having("skipped"))));
  if (having("running").length > 0) {
    lines.push(tr("Still running: {0}. Open this page again in a minute to see the result.", named(having("running"))));
  }
  if (having("disabled").length > 0) lines.push(tr("Switched off on this server: {0}.", named(having("disabled"))));
  if (having("failed").length > 0) {
    const failed = having("failed").map(({ check, result }) => {
      const reason = reasonOf(result, tr);
      return reason ? `${names[check]} (${reason})` : names[check];
    });
    lines.push(tr("Did not finish: {0}. Try again in a minute.", listed(failed, tr)));
  }
  return { text: lines.join(" "), briefOff };
}
