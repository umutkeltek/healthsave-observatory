import { english } from "../../lib/pageText";
import { isOldReading } from "../../lib/dataAge";
import { resolveWebAuth } from "../../lib/webAuthStore.server";
import { getPageText } from "../../lib/i18n.server";
import { cache } from "react";
import Link from "next/link";
import type { Finding, Privacy, Readiness } from "../../lib/api";
import { isNarratorQuiet, type NarratorState, narratorState } from "../../lib/narrator";
import {
  agoLabel,
  dataState,
  hasAnyData,
  messagesLeave,
  loadReadinessSparklines,
  safeCandidates,
  safeExperiments,
  safeFindings,
  safeLatest,
  safeMetrics,
  safeNarratives,
  safePrivacy,
  safeReadiness,
  safeReceipts,
  safeSeries,
  safeSeriesMany,
  safeStreams,
  safeTimeBasis,
} from "../../lib/load";
import { metricBasis, timeBasisLabel } from "../../lib/analyticalTime";
import { recoveryEvidence } from "../../lib/findingPresentation";
import { recoveryState } from "../../lib/recoveryState";
import { getFocusGoal, getPinnedMetrics } from "../../lib/prefs";
import { TodayTrend } from "../TodayTrend";
import { friendlyName } from "../../lib/provenance";
import { hasOwnerDailyTotalSemantics } from "../../lib/series";
import { TodayFindings } from "../TodayFindings";
import { TodayMetricCard } from "../TodayMetricCard";
import { DEFAULT_TODAY_METRICS, presentTodayDefs, recoveryRecency, findingEvidenceHref, dailyReadings, sleepDurationFromStages, todayKey, todayReadings, type TodayTrendOption } from "../../lib/todayPresentation";
import { ExperimentsCard } from "../ExperimentsCard";
import { FocusGoalPicker } from "../FocusGoalPicker";
import { GoalRibbon } from "../GoalRibbon";
import { LocalVaultReceipt, type VaultStep } from "../LocalVaultReceipt";
import { ReadinessCard } from "../ReadinessCard";
import { RecoveryHero } from "../RecoveryHero";
import { WeeklyBriefCard } from "../WeeklyBriefCard";

function recoveryFinding(findings: Finding[] | null): Finding | undefined {
  return findings?.find((finding) => finding.finding_type === "recovery_score");
}

function recoveryScore(findings: Finding[] | null): number | null {
  return recoveryEvidence(recoveryFinding(findings))?.score ?? null;
}

function recoveryCompleteness(findings: Finding[] | null, tr = english): string | null {
  const evidence = recoveryEvidence(recoveryFinding(findings));
  return evidence ? tr("{0} of {1} signals", evidence.inputCount, evidence.inputTotal) : null;
}

const CONTRIBUTOR_DEFS = [
  { key: "hrv_vs_baseline_pct", label: "HRV", unit: "%", positiveIsGood: true },
  { key: "rhr_vs_baseline_pct", label: "Resting HR", unit: "%", positiveIsGood: false },
  { key: "respiratory_rate_vs_baseline_pct", label: "Resp. rate", unit: "%", positiveIsGood: false },
  { key: "temperature_deviation_c", label: "Wrist temp", unit: "°C", positiveIsGood: false },
];

function recoveryContributors(findings: Finding[] | null) {
  const found = recoveryFinding(findings);
  if (!recoveryEvidence(found)) return [];
  const raw = found?.structured_data?.contributors as Record<string, unknown> | undefined;
  if (!raw) return [];
  return CONTRIBUTOR_DEFS.flatMap((def) => {
    const value = raw[def.key];
    return typeof value === "number" && Number.isFinite(value)
      ? [{ label: def.label, value, unit: def.unit, positiveIsGood: def.positiveIsGood }]
      : [];
  });
}

function recoveryDelta(findings: Finding[] | null): number | null {
  const found = recoveryFinding(findings);
  if (!recoveryEvidence(found)) return null;
  const delta = found?.structured_data?.delta_pct_vs_baseline;
  return typeof delta === "number" && Number.isFinite(delta) ? delta : null;
}

function readyMetricCount(readiness: Readiness | null): number {
  return (
    readiness?.metrics.filter((metric) =>
      Object.values(metric.analyzable ?? {}).some((gate) => gate.is_sufficient),
    ).length ?? 0
  );
}

function changeCount(findings: Finding[] | null): number {
  return findings?.filter((finding) => finding.finding_type !== "recovery_score").length ?? 0;
}

export function todaySummary(score: number | null, findings: Finding[] | null, readiness: Readiness | null, tr = english): string {
  const ready = readyMetricCount(readiness);
  const changes = changeCount(findings);
  const readyLine = ready > 0 ? tr("{0} signals have enough history.", ready) : tr("Your baseline is still building.");

  if (score === null) {
    return tr("Recovery is still building. {0}", readyLine);
  }
  switch (recoveryState(score).label) {
    case "Steady":
      return changes > 0
        ? tr("You look steady. The findings below show what changed. {0}", readyLine)
        : tr("You look steady. No major changes need attention. {0}", readyLine);
    case "Worth watching":
      return tr("Some signals are worth watching today. Start with the first change below. {0}", readyLine);
    default:
      return tr("Recovery is low today. The signal bars show what pulled it down. {0}", readyLine);
  }
}

// The Today vault's posture. A privacy read that failed is "unknown": it never
// falls back to the green "Stays local" seal or a blocked cloud step.
export type VaultReceipt = {
  steps: VaultStep[];
  title: string;
  seal: string;
  variant: "local" | "egress" | "unknown";
};

export function vaultReceipt(
  privacy: Privacy | null,
  readiness: Readiness | null,
  tr = english,
  messages: boolean | null = false,
): VaultReceipt {
  const sourceCount = readiness?.sources?.length ?? 0;
  const totalRows = (readiness?.sources ?? []).reduce((n, s) => n + (s.observation_count ?? 0), 0);
  const head: VaultStep[] = [
    { label: tr("HealthSave sync"), meta: sourceCount > 1 ? tr("{0} sources", sourceCount) : agoLabel(readiness?.last_ingested_at, tr) },
    { label: tr("Local store"), meta: totalRows ? tr("{0} rows", totalRows.toLocaleString(tr.locale)) : "ready" },
    { label: tr("Pattern checks"), meta: tr("on this server") },
  ];
  if (privacy === null) {
    return {
      steps: [...head, { label: tr("Briefs"), meta: "unknown" }, { label: tr("Cloud sharing"), meta: "unknown" }],
      title: tr("Data privacy"),
      seal: tr("Privacy status unknown"),
      variant: "unknown",
    };
  }
  const cloudActive = privacy.cloud_active;
  const briefs: VaultStep = isNarratorQuiet(privacy)
    ? { label: tr("Briefs"), meta: tr("off") }
    : { label: privacy.is_local ? tr("Private briefs") : tr("Cloud briefs"), meta: privacy.is_local ? "local" : privacy.provider };
  return {
    steps: [...head, briefs, { label: tr("Cloud sharing"), meta: cloudActive ? "on" : "off", blocked: !cloudActive }],
    title: cloudActive ? tr("Data sharing") : tr("Data privacy"),
    seal: cloudActive ? tr("Cloud briefs on") : messages === false ? tr("Stays local") : tr("Only your messages leave"),
    variant: cloudActive ? "egress" : "local",
  };
}

export async function EmptyToday({ state }: { state: "empty" | "unreachable" }) {
  const tr = await getPageText();
  if (state === "unreachable") {
    return (
      <section className="lead">
        <article className="hero today-hero">
          <div className="hero-eyebrow">{tr("Today")}</div>
          <h2>{tr("Today could not load")}</h2>
          <p className="recovery-line" style={{ marginTop: 8 }}>
            {tr("Today loaded, but your Observatory data did not answer. Check the sync service or use the demo while it reconnects.")}
          </p>
          <div className="exp-action">
            <a className="btn" href="/demo">
              {tr("Explore demo")}
            </a>
          <span className="empty">{tr("The demo uses local sample data while your connection recovers.")}</span>
          </div>
        </article>
      </section>
    );
  }

  const goal = await getFocusGoal();
  return (
    <section className="lead">
      <article className="hero today-hero firstrun">
        <div className="hero-eyebrow">{tr("Welcome")}</div>
        <h2>{tr("Your private observatory is ready")}</h2>
        <p className="recovery-line">
          {tr("Your Apple Health data will appear here after your first sync.")}
        </p>
        <ol className="firstrun-steps">
          <li className="firstrun-step">
            <span className="firstrun-n">1</span>
            <div>
              <a className="btn firstrun-pair" href="/settings/pair">{tr("Pair an iPhone")}</a>
              <span className="firstrun-hint">
                {tr("Use the QR code or link to send the last 7 days from HealthSave for free.")}
              </span>
              <span className="firstrun-hint">{tr("Pro adds automatic sync and your full history.")}</span>
            </div>
          </li>
          <li className="firstrun-step">
            <span className="firstrun-n">2</span>
            <div>
              <strong>{tr("Explore your data.")}</strong>
              <span className="firstrun-hint">
                <a href="/">{tr("Today")}</a> {tr("tracks recovery.")}{" "}
                <a href="/sleep">{tr("Sleep")}</a> {tr("shows your nights.")}{" "}
                <a href="/activity">{tr("Activity")}</a> {tr("measures daily strain.")}
              </span>
            </div>
          </li>
          <li className="firstrun-step">
            <span className="firstrun-n">3</span>
            <div>
              <strong>{tr("Try the demo.")}</strong>
              <span className="firstrun-hint">
                <a href="/demo">{tr("Explore demo")}</a> {tr("— a 30-day recovery story with real-looking data.")}
              </span>
            </div>
          </li>
          <li className="firstrun-step">
            <span className="firstrun-n">4</span>
            <div>
              <strong>{tr("Set your focus.")}</strong>
              <span className="firstrun-hint">
                {goal
                  ? tr("Working toward: {0}. Tap again to change or clear it.", tr.label(goal.title))
                  : tr("Pick what you are working toward. Today will orient around it.")}
              </span>
              <FocusGoalPicker active={goal} />
            </div>
          </li>
        </ol>
      </article>
    </section>
  );
}

async function gridDefs(): Promise<{ defs: { id: string; title: string }[]; pinned: boolean }> {
  const pinned = await getPinnedMetrics();
  if (pinned.length === 0) return { defs: DEFAULT_TODAY_METRICS, pinned: false };
  const catalog = await safeMetrics();
  return {
    defs: pinned.map((id) => ({
      id,
      title: catalog?.find((m) => m.id === id)?.display_name ?? id,
    })),
    pinned: true,
  };
}

async function todaySeries7d() {
  const [{ defs }, goal] = await Promise.all([gridDefs(), getFocusGoal()]);
  const ids = defs.map((d) => d.id);
  const seen = new Set(ids);
  for (const id of goal?.metricIds ?? []) {
    if (!seen.has(id)) {
      seen.add(id);
      ids.push(id);
    }
  }
  return safeSeriesMany(ids, "7d");
}

export async function GoalSection() {
  const tr = await getPageText();
  if (!(await hasAnyData())) return null;
  const goal = await getFocusGoal();
  if (!goal) return null;
  const seriesById = await todaySeries7d();
  return <GoalRibbon tr={tr} goal={goal} seriesById={seriesById} />;
}

export async function HeroSection({ showSignals = true }: { showSignals?: boolean }) {
  const tr = await getPageText();
  const state = await dataState();
  if (state !== "data") return <EmptyToday state={state} />;

  const [readiness, findings, basis] = await Promise.all([
    safeReadiness(),
    safeFindings(),
    safeTimeBasis(),
  ]);
  const lastObs = readiness?.last_observation_at;
  const live = !isOldReading(lastObs);
  const score = recoveryScore(findings);
  const freshness = agoLabel(readiness?.last_observation_at, tr);
  const finding = recoveryFinding(findings);
  const recency = recoveryRecency(finding?.created_at);
  const summary = findings === null
    ? tr("Recovery could not load. You can still explore your recorded readings.")
    : score !== null && recency !== "current"
      ? recency === "older"
        ? tr("Your last recovery estimate. This calculation is over 24 hours old. Explore your latest readings below.")
        : tr("Recovery date unavailable. The date of this estimate could not be verified. Explore your latest readings below.")
      : todaySummary(score, findings, readiness, tr);

  return (
    <div className={`today-overview${showSignals ? "" : " today-overview-solo"}`}>
      <RecoveryHero tr={tr}
        freshness={freshness}
        live={live}
        score={score}
        contributors={recoveryContributors(findings)}
        summary={summary}
        recency={recency}
        computedAt={finding?.created_at}
        basis={basis}
        evidenceHref={finding ? findingEvidenceHref(finding.id) : undefined}
        unavailable={findings === null}
        byline={[{ lead: tr("Compared with "), strong: tr("your baseline") }]}
        deltaPct={recoveryDelta(findings)}
        evidenceLabel={recoveryCompleteness(findings, tr)}
        ribbon={null}
      />
      {showSignals && <SignalsSection />}
    </div>
  );
}

export async function VaultSection() {
  const tr = await getPageText();
  if (!(await hasAnyData())) return null;
  const [privacy, readiness, receipts, messages] = await Promise.all([
    safePrivacy(),
    safeReadiness(),
    safeReceipts(),
    messagesLeave(),
  ]);
  const receipt = vaultReceipt(privacy, readiness, tr, messages);
  const lastEvent = receipts?.events?.[0];
  const auditNote = lastEvent
    ? tr("Privacy setting changed - {0}", agoLabel(lastEvent.created_at, tr))
    : receipts?.events_unavailable
      ? tr("Privacy history is still being prepared")
      : null;

  return (
    <LocalVaultReceipt tr={tr}
      steps={receipt.steps}
      title={receipt.title}
      seal={receipt.seal}
      variant={receipt.variant}
      auditNote={auditNote}
    />
  );
}

// Tiles and the explorer share one window and source selection. This also
// avoids fetching the same signals once per UI surface.
const todaySeries30d = cache(async () => {
  const { defs, pinned } = await gridDefs();
  const [series, stages, basis] = await Promise.all([
    safeSeriesMany(defs.map((metric) => metric.id), "30d"),
    defs.some((metric) => metric.id === "sleep.duration") ? safeSeries("sleep.stage", "30d") : null,
    safeTimeBasis(),
  ]);
  const displayMap = new Map(series);
  if (defs.some((metric) => metric.id === "sleep.duration") && todayReadings(displayMap.get("sleep.duration") ?? null).length === 0) {
    const sleep = sleepDurationFromStages(stages, basis);
    if (sleep) displayMap.set("sleep.duration", sleep);
  }
  return { defs: presentTodayDefs(defs, pinned, displayMap), pinned, displayMap, basis };
});

async function trendOptions(): Promise<TodayTrendOption[]> {
  const tr = await getPageText();
  const [{ defs, displayMap, basis: saved }, streams] = await Promise.all([todaySeries30d(), safeStreams()]);
  const now = new Date().toISOString();
  return defs.map(({ id, title }) => {
    const basis = metricBasis(id, saved);
    const data = displayMap.get(id) ?? null;
    const readings = todayReadings(data);
    const latest = readings.at(-1);
    const dailyTotal = hasOwnerDailyTotalSemantics(readings);
    const reconciled = latest?.source_id === "reconciled-sleep";
    const stream = streams?.find((item) => item.id === latest?.stream_id);
    return {
      id, title, unit: id === "activity.steps" ? "steps" : data?.metric.canonical_unit ?? null,
      days: dailyReadings(readings, basis), latestAt: latest?.t ?? null,
      today: todayKey(dailyTotal ? "day-total" : "readings", basis, now),
      dayLabel: timeBasisLabel(dailyTotal ? { ...basis, day_boundary_minutes: 0 } : basis, tr),
      kind: dailyTotal ? "daily-total" : reconciled ? "nightly" : "daily-median",
      source: dailyTotal ? tr("Daily totals across sources") : reconciled ? tr("Reconciled sleep stages") :
        stream ? stream.device_label ?? friendlyName(stream.source_plugin_id) : latest ? tr("One source selected · see full history for provenance") : tr("No source readings available"),
    };
  });
}

export function briefSummaryLabel(state: NarratorState, tr = english): string {
  return state === "off" ? tr("Briefs are off") : state === "unknown" ? tr("Status unknown") : tr("Not available yet");
}

export async function TodayStorySection() {
  const tr = await getPageText();
  if (!(await hasAnyData())) return null;
  const [latest, findings, privacy, narratives, candidates, experiments, trends, basis] =
    await Promise.all([
      safeLatest(),
      safeFindings(),
      safePrivacy(),
      safeNarratives(),
      safeCandidates(),
      safeExperiments(),
      trendOptions(),
      safeTimeBasis(),
    ]);
  // A failed privacy read is "unknown": briefs are not reported as off.
  const narrator = narratorState(privacy);
  const hasBrief = Boolean(latest?.weekly_summary || latest?.daily_briefing);
  return (
    <>
      <section
        className="today-story-grid"
        aria-label={tr("Trends and recent changes")}
      >
        <TodayTrend options={trends} />
        <TodayFindings tr={tr} findings={findings} basis={basis} />
      </section>
      <div className="today-secondary">
        {hasBrief ? (
          <WeeklyBriefCard tr={tr}
            latest={latest}
            narratorOff={narrator === "off"}
            history={narratives ?? []}
            basis={basis}
          />
        ) : (
          <details className="today-disclosure">
            <summary>
              {tr("Weekly brief")}
              <span>
                {briefSummaryLabel(narrator, tr)}
              </span>
            </summary>
            <WeeklyBriefCard tr={tr}
              latest={latest}
              narratorOff={narrator === "off"}
              history={narratives ?? []}
              basis={basis}
            />
          </details>
        )}
        <details className="today-disclosure">
          <summary>
            {tr("Experiments")}<span>{tr("Ideas & progress")}</span>
          </summary>
          <ExperimentsCard tr={tr} experiments={experiments} candidates={candidates} />
        </details>
      </div>
    </>
  );
}

export async function SignalsSection() {
  const tr = await getPageText();
  if (!(await hasAnyData())) return null;
  const [{ defs: baseDefs, pinned, displayMap, basis }, goal, streams] = await Promise.all([
    todaySeries30d(),
    getFocusGoal(),
    safeStreams(),
  ]);
  const sourceLabels: Record<string, string> = Object.fromEntries(
    (streams ?? []).map((s) => [s.id, s.device_label ?? friendlyName(s.source_plugin_id)]),
  );
  let defs = baseDefs;
  if (goal) {
    const goalSet = new Set(goal.metricIds);
    defs = [
      ...defs.filter((d) => goalSet.has(d.id)),
      ...defs.filter((d) => !goalSet.has(d.id)),
    ];
  }
  // Pinned lists fold after six; the default list is short and shows whole
  // (six cards, seven when RMSSD streams beside SDNN).
  const shown = pinned ? 6 : defs.length;
  return (
    <section
      className="today-signals"
      aria-label={pinned ? tr("Pinned readings") : tr("Your latest readings")}
    >
      <div className="today-section-heading">
        <h2>{pinned ? tr("Your pinned readings") : tr("Your latest readings")}</h2>
        <Link href="/library">
          {tr("All signals")} <span aria-hidden>↗</span>
        </Link>
      </div>
      <div className="today-signal-grid">
        {defs.slice(0, shown).map((metric) => (
          <TodayMetricCard tr={tr} basis={basis}
            key={metric.id}
            id={metric.id}
            title={metric.title}
            series={displayMap.get(metric.id) ?? null}
            sourceLabels={sourceLabels}
          />
        ))}
      </div>
      {defs.length > shown && (
        <details className="today-more-signals">
          <summary>{defs.length - shown} {tr("more pinned readings")}</summary>
          <div className="today-signal-grid">
            {defs.slice(shown).map((metric) => (
              <TodayMetricCard tr={tr} basis={basis}
                key={metric.id}
                id={metric.id}
                title={metric.title}
                series={displayMap.get(metric.id) ?? null}
                sourceLabels={sourceLabels}
              />
            ))}
          </div>
        </details>
      )}
    </section>
  );
}

export async function ReadinessSection() {
  const tr = await getPageText();
  if (!(await hasAnyData())) return null;
  const readiness = await safeReadiness();
  const sparklines = await loadReadinessSparklines(readiness);
  const canPair = (await resolveWebAuth()).mode === "password";
  return (
    <ReadinessCard tr={tr} readiness={readiness} sparklines={sparklines} canPair={canPair} compact />
  );
}
