import { analyticalDayKey, localHour, type AnalyticalTimeBasis } from "./analyticalTime";
import type { Finding } from "./api";
import { userFindingSummary, userFindingTitle } from "./findingPresentation";
import { english, type PageText } from "./pageText";

// The server stores one row per unusual reading, and one more per result each
// time a check runs. A person reads one card per event and per subject, so rows
// are grouped here, when shown; nothing stored changes.
export type FindingGroup = {
  key: string;
  kind: "event" | "result";
  // The row the card stands for: the strongest reading of an event, or the
  // newest result for its subject and period.
  finding: Finding;
  claim: string;
  // Every reading of an event, oldest first, or the earlier results, newest
  // first; empty when the card stands for a single row.
  others: Finding[];
  // When the newest row behind the card was stored: the age a reader is told.
  storedAt: string | null;
};

const DAY_MS = 86_400_000;
const NIGHT_STARTS = 21;
const NIGHT_ENDS = 8;

// Names the checks store, mapped to the catalog id that has a chart.
const CATALOG_ID: Record<string, string> = {
  heart_rate: "vital.heart_rate",
  hrv: "vital.hrv_sdnn",
  resting_heart_rate: "vital.resting_heart_rate",
};

const UNIT: Record<string, string> = {
  "vital.heart_rate": "bpm",
  "vital.hrv_sdnn": "ms",
  "vital.hrv_rmssd": "ms",
  "vital.resting_heart_rate": "bpm",
};

export function catalogMetricId(metric: string): string {
  return CATALOG_ID[metric] ?? metric;
}

type Reading = {
  finding: Finding;
  metric: string;
  magnitude: number;
  down: boolean;
  at: string | null;
  // The person's own day; a night belongs to the day it ends on.
  day: string | null;
  night: boolean;
  value: number | null;
  range: [number, number] | null;
};

function finite(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function addDay(day: string): string {
  return new Date(Date.parse(`${day}T00:00:00Z`) + DAY_MS).toISOString().slice(0, 10);
}

function readingOf(finding: Finding, basis: AnalyticalTimeBasis): Reading {
  const data = finding.structured_data ?? {};
  const context = (data.context ?? {}) as Record<string, unknown>;
  const metric = catalogMetricId(finding.metric ?? String(data.metric ?? ""));
  const at = typeof data.detected_at === "string" ? data.detected_at : null;
  const civil = { time_zone: basis.time_zone, day_boundary_minutes: 0 };
  let day = at ? analyticalDayKey(at, civil) : null;
  const hour = at ? localHour(at, civil) : null;
  // A resting heart rate is one value for the whole day, whatever its stored hour.
  const daily = metric === "vital.resting_heart_rate";
  const night = !daily && hour !== null && (hour >= NIGHT_STARTS || hour < NIGHT_ENDS);
  if (day && night && hour! >= NIGHT_STARTS) day = addDay(day);
  const mean = finite(context.baseline_mean);
  const spread = finite(context.baseline_stddev);
  return {
    finding,
    metric,
    magnitude: finite(data.magnitude) ?? 0,
    down: data.direction === "down",
    at,
    day,
    night,
    value: finite(context.value),
    range: mean !== null && spread !== null ? [mean - spread, mean + spread] : null,
  };
}

function strongest(readings: Reading[]): Reading {
  return readings.reduce((best, item) => (Math.abs(item.magnitude) > Math.abs(best.magnitude) ? item : best));
}

type EventDay = { day: string | null; lead: Reading; readings: Reading[] };

function eventsOf(readings: Reading[]): EventDay[][] {
  const days = new Map<string, Reading[]>();
  for (const reading of readings) {
    const key = `${reading.metric}|${reading.day ?? `row-${reading.finding.id}`}`;
    days.set(key, [...(days.get(key) ?? []), reading]);
  }
  const events: EventDay[][] = [];
  const open = new Map<string, EventDay[]>();
  const ordered = [...days.values()]
    .map((items) => ({ day: items[0].day, lead: strongest(items), readings: items }))
    .sort((a, b) => (a.day ?? "").localeCompare(b.day ?? ""));
  for (const item of ordered) {
    const track = `${item.lead.metric}|${item.lead.down}`;
    const event = open.get(track);
    const last = event?.at(-1)?.day;
    if (event && last && item.day === addDay(last)) event.push(item);
    else {
      const next = [item];
      events.push(next);
      open.set(track, next);
    }
  }
  return events;
}

function dayText(day: string, tr: PageText): string {
  // A Portuguese short month ends in a period, which would double at the end of a sentence.
  return new Intl.DateTimeFormat(tr.locale, { timeZone: "UTC", month: "short", day: "numeric" })
    .format(new Date(`${day}T00:00:00Z`))
    .replace(/\.$/, "");
}

// "Dec 22" and "23"; in Portuguese the month closes the pair: "22" and "23 de dez".
function dayPair(first: string, last: string, tr: PageText): [string, string] {
  const short = (day: string) => String(Number(day.slice(8)));
  if (first.slice(0, 7) !== last.slice(0, 7)) return [dayText(first, tr), dayText(last, tr)];
  return tr.pt ? [short(first), dayText(last, tr)] : [dayText(first, tr), short(last)];
}

function amount(value: number, digits: number, tr: PageText): string {
  return tr.decimal(value.toFixed(digits));
}

function withUnit(text: string, metric: string): string {
  return UNIT[metric] ? `${text} ${UNIT[metric]}` : text;
}

function signalName(finding: Finding, tr: PageText): string {
  return userFindingTitle(finding, tr).replace(/ \([^)]*\)$/, "");
}

function eventClaim(event: EventDay[], tr: PageText): string {
  const lead = strongest(event.map((item) => item.lead));
  const name = signalName(lead.finding, tr);
  const night = event.every((item) => item.lead.night);
  if (lead.value === null || lead.range === null) {
    return lead.down ? tr("{0} was below your usual range.", name) : tr("{0} was above your usual range.", name);
  }
  const values = event
    .flatMap((item) => item.readings)
    .filter((item) => item.down === lead.down && item.value !== null)
    .map((item) => item.value!);
  const digits = lead.range[0].toFixed(0) === lead.range[1].toFixed(0) ? 1 : 0;
  const extreme = lead.down ? Math.min(...values) : Math.max(...values);
  const value = withUnit(amount(extreme, digits, tr), lead.metric);
  const usual = tr(
    "Your usual range is {0} to {1}.",
    amount(lead.range[0], digits, tr),
    withUnit(amount(lead.range[1], digits, tr), lead.metric),
  );
  const [first, last] = [event[0].day, event.at(-1)!.day];
  if (!first || !last) return `${tr("{0} was {1}.", name, value)} ${usual}`;
  if (event.length === 1) {
    const day = dayText(first, tr);
    return `${night ? tr("{0} was {1} on the night to {2}.", name, value, day) : tr("{0} was {1} on {2}.", name, value, day)} ${usual}`;
  }
  const reached = lead.down ? tr("as low as {0}", value) : tr("as high as {0}", value);
  const [from, to] = dayPair(first, last, tr);
  const when =
    event.length > 2
      ? tr("{0} went {1} between {2} and {3}.", name, reached, from, to)
      : night
        ? tr("{0} went {1} on the nights to {2} and {3}.", name, reached, from, to)
        : tr("{0} went {1} on {2} and {3}.", name, reached, from, to);
  return `${when} ${usual}`;
}

function resultClaim(finding: Finding, tr: PageText): string {
  const data = finding.structured_data ?? {};
  // The title names the signals already, so these two say only what happened.
  if (finding.finding_type === "trend" && data.direction) return userFindingSummary(finding, tr);
  if (finding.finding_type === "correlation" && data.coefficient != null) return userFindingSummary(finding, tr);
  const stored = finding.card?.claim ?? data.claim;
  return typeof stored === "string" ? tr.report(stored) : userFindingSummary(finding, tr);
}

// What makes two results the same question asked again.
function resultSubject(finding: Finding): string {
  const data = finding.structured_data ?? {};
  const kind = finding.finding_type ?? "";
  if (kind === "recovery_score") return kind;
  const subject = (finding.metric ?? "").split("~").sort().join("~") || `row-${finding.id}`;
  return `${kind}|${subject}|${data.period_days ?? ""}`;
}

function newestFirst(findings: Finding[]): Finding[] {
  return [...findings].sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? ""));
}

export function findingGroups(findings: Finding[], basis: AnalyticalTimeBasis, tr: PageText = english): FindingGroup[] {
  const results = new Map<string, Finding[]>();
  for (const finding of newestFirst(findings.filter((item) => item.finding_type !== "anomaly"))) {
    const subject = resultSubject(finding);
    results.set(subject, [...(results.get(subject) ?? []), finding]);
  }
  const groups: FindingGroup[] = [...results.values()].map(([finding, ...others]) => ({
    key: `finding-${finding.id}`,
    kind: "result",
    finding,
    claim: resultClaim(finding, tr),
    others,
    storedAt: finding.created_at,
  }));
  // The regular check and the daily brief can both store the same reading.
  const seen = new Set<string>();
  const readings = newestFirst(findings.filter((finding) => finding.finding_type === "anomaly"))
    .map((finding) => readingOf(finding, basis))
    .filter(({ metric, at, down }) => {
      if (at === null) return true;
      const key = `${metric}|${Date.parse(at)}|${down}`;
      return !seen.has(key) && Boolean(seen.add(key));
    });
  for (const event of eventsOf(readings)) {
    const all = event
      .flatMap((item) => item.readings)
      .sort((a, b) => (a.at ?? "").localeCompare(b.at ?? ""));
    const finding = strongest(event.map((item) => item.lead)).finding;
    groups.push({
      key: `event-${finding.id}`,
      kind: "event",
      finding,
      claim: eventClaim(event, tr),
      others: all.length > 1 ? all.map((item) => item.finding) : [],
      storedAt: newestStored(all.map((item) => item.finding)),
    });
  }
  // Newest first; warnings stored by one upload share a time, so the later day leads.
  const place = new Map(findings.map((finding, index) => [finding.id, index]));
  return groups.sort(
    (a, b) =>
      (b.storedAt ?? "").localeCompare(a.storedAt ?? "") ||
      lastDay(b, basis).localeCompare(lastDay(a, basis)) ||
      place.get(a.finding.id)! - place.get(b.finding.id)!,
  );
}

function newestStored(findings: Finding[]): string | null {
  return newestFirst(findings)[0].created_at;
}

// Repeated checks store trends and relationships later than the warning of the
// same morning, so by date alone a warning of this week would stand last.
export function warningsFirst(groups: FindingGroup[]): FindingGroup[] {
  const newest = Math.max(...groups.map((group) => Date.parse(group.storedAt ?? "") || 0));
  const recent = (group: FindingGroup) => group.kind === "event" && newest - Date.parse(group.storedAt ?? "") <= 7 * DAY_MS;
  return [...groups.filter(recent), ...groups.filter((group) => !recent(group))];
}

function lastDay(group: FindingGroup, basis: AnalyticalTimeBasis): string {
  return group.kind === "event" ? (readingOf(group.others.at(-1) ?? group.finding, basis).day ?? "") : "";
}

function clockText(iso: string | null, basis: AnalyticalTimeBasis, tr: PageText): string {
  if (!iso) return tr("Time not recorded");
  return new Date(iso).toLocaleString(tr.locale, {
    timeZone: basis.time_zone,
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
}

// One line per row behind a card: when, on the person's clock, and what.
export function otherLine(finding: Finding, basis: AnalyticalTimeBasis, tr: PageText = english): string {
  if (finding.finding_type !== "anomaly") return `${clockText(finding.created_at, basis, tr)} · ${resultClaim(finding, tr)}`;
  const reading = readingOf(finding, basis);
  const when = clockText(reading.at, basis, tr);
  return reading.value === null ? when : `${when} · ${withUnit(amount(reading.value, 0, tr), reading.metric)}`;
}
