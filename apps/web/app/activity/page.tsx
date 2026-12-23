import { getPageText } from "../lib/i18n.server";
import { english } from "../lib/pageText";
import type { Metadata } from "next";
import { Suspense } from "react";

import { BaselineRibbon } from "../components/BaselineRibbon";
import { DayRuler, DayScrub, ScrubAnswer } from "../components/chart/DayRuler";
import { buildScrubSeries, calendarDays, usualBand } from "../components/chart/dayScrub";
import { CountUp } from "../components/CountUp";
import { CardSkeleton } from "../components/Skeletons";
import { safeSeries, safeSeriesMany, safeTimeBasis } from "../lib/load";
import { formatValue } from "../lib/format";
import { timeBasisLabel } from "../lib/analyticalTime";
import { hasOwnerDailyTotalSemantics } from "../lib/series";
import { dailyReadings, todayKey, todayReadings, trendWindow, weekSummary } from "../lib/todayPresentation";

export const revalidate = 30;
export async function generateMetadata(): Promise<Metadata> {
  const tr = await getPageText();
  return { title: tr("Activity · HealthSave Observatory") };
}

function numberLabel(value: number, tr = english): string {
  const abs = Math.abs(value);
  if (abs >= 10000) return tr.decimal((value / 1000).toFixed(1)) + (tr.pt ? " mil" : "k");
  if (abs >= 1000) return Math.round(value).toLocaleString(tr.locale);
  return abs < 10 && !Number.isInteger(value) ? tr.decimal(value.toFixed(1)) : Math.round(value).toLocaleString(tr.locale);
}

type StrainCard = {
  metricId: string;
  title: string;
  unit: string;
  icon: string;
  tone?: "neutral" | "up" | "warn";
};

const STRAIN_CARDS: StrainCard[] = [
  { metricId: "activity.steps", title: "Steps", unit: "steps", icon: "👣" },
  { metricId: "activity.exercise_minutes", title: "Exercise", unit: "min", icon: "🏃" },
  { metricId: "activity.active_energy", title: "Active energy", unit: "kcal", icon: "🔥" },
  { metricId: "vital.resting_heart_rate", title: "Resting HR", unit: "bpm", icon: "❤️" },
  { metricId: "vital.walking_heart_rate_average", title: "Walking HR", unit: "bpm", icon: "🚶", tone: "warn" },
];

function StrainSectionFallback() {
  return (
    <div className="activity-grid">
      {STRAIN_CARDS.map((card) => (
        <article key={card.metricId} className="card skeleton-card" aria-hidden>
          <div className="sk sk-eyebrow" />
          <div className="sk sk-line lg" style={{ height: 32, maxWidth: 100 }} />
          <div className="sk sk-line sm" style={{ maxWidth: "60%" }} />
        </article>
      ))}
    </div>
  );
}

// Read at 30 days: a window of 7 x 24 hours would cut into the seventh day.
async function strainWeeks() {
  const tr = await getPageText();
  const [seriesMap, basis] = await Promise.all([
    safeSeriesMany(STRAIN_CARDS.map((c) => c.metricId), "30d"),
    safeTimeBasis(),
  ]);
  const now = new Date().toISOString();
  return STRAIN_CARDS.map((card) => ({ card, ...weekSummary(seriesMap.get(card.metricId) ?? null, basis, now, tr) }));
}

async function StrainCards() {
  const tr = await getPageText();
  const weeks = await strainWeeks();

  return (
    <div className="activity-grid">
      {weeks.map(({ card, latest, average }) => {
        return (
          <article key={card.metricId} className={`card activity-card${card.tone === "warn" ? " activity-tone-warn" : ""}`}>
            <div className="activity-card-head">
              <span className="activity-card-icon" aria-hidden>{card.icon}</span>
              <h2>{tr.label(card.title)}</h2>
            </div>
            <div className="activity-card-value">
              {latest ? (
                <>
                  <span className="activity-big">
                    <CountUp value={Math.round(latest.value)} />
                  </span>
                  <span className="activity-unit">{tr.label(card.unit)}</span>
                </>
              ) : (
                <span className="activity-big muted">—</span>
              )}
            </div>
            <div className="activity-card-foot mono">
              {average !== null ? (
                <span>
                  {tr("7d avg")} <strong>{numberLabel(average, tr)}</strong> {tr.label(card.unit)}
                </span>
              ) : (
                <span>{latest ? tr("7d avg from tomorrow") : tr("no readings in 7d")}</span>
              )}
              <span className="activity-fresh">{latest?.when ?? tr("no data")}</span>
            </div>
          </article>
        );
      })}
    </div>
  );
}

async function StepsTimeline() {
  const tr = await getPageText();
  const [series, basis] = await Promise.all([safeSeries("activity.steps", "30d"), safeTimeBasis()]);
  if (!series || series.points.length < 3) return null;
  // One value per day, chosen the way Today chooses it: the all-source day
  // total when the server has one, otherwise one stream. Never a blend.
  const readings = todayReadings(series);
  const totals = hasOwnerDailyTotalSemantics(readings);
  const today = todayKey(totals ? "day-total" : "readings", basis, new Date().toISOString());
  const days = trendWindow(dailyReadings(readings, basis), 30, today);
  if (days.length < 2) return null;
  const steps = buildScrubSeries({
    dates: calendarDays(today, 30),
    readings: days,
    band: usualBand(days.map((day) => day.value)),
    unit: "steps",
    format: (value) => formatValue(value, undefined, undefined, tr),
    incompleteLatest: true,
  }, tr);

  return (
    <section className="lead">
      <article className="card">
        <DayScrub series={steps}>
          <h2 className="scrub-soft">{tr("30-day steps")}</h2>
          <BaselineRibbon tr={tr}
            values={[]}
            scrub={steps}
            height={132}
            ariaLabel={steps.usual ? tr("Steps for each of the last 30 days, with your usual range as a band") : tr("Steps for each of the last 30 days")}
          />
          <DayRuler label={tr("Steps, day")} />
          <ScrubAnswer />
          <p className="scrub-caption scrub-soft">{totals ? tr("Daily totals. Days start at midnight in {0}.", basis.time_zone) : timeBasisLabel(basis, tr)}</p>
        </DayScrub>
      </article>
    </section>
  );
}

async function WeeklyStrain() {
  const tr = await getPageText();
  const [rhrSeries, walkHrSeries] = await Promise.all([
    safeSeries("vital.resting_heart_rate", "30d"),
    safeSeries("vital.walking_heart_rate_average", "30d"),
  ]);

  const rhrVals = rhrSeries?.points.filter((p): p is typeof p & { value: number } => p.value !== null) ?? [];
  const walkHrVals = walkHrSeries?.points.filter((p): p is typeof p & { value: number } => p.value !== null) ?? [];

  const rhrAvg = rhrVals.length > 0 ? rhrVals.reduce((a, p) => a + p.value, 0) / rhrVals.length : null;
  const walkAvg = walkHrVals.length > 0 ? walkHrVals.reduce((a, p) => a + p.value, 0) / walkHrVals.length : null;

  // ── Cardiovascular load (strain) ────────────────────────────────────────
  //
  // Formula: strain = (walkingHR − restingHR) / restingHR × 100
  //
  // This is a simple proxy for cardiovascular strain. A healthy adult at rest
  // has a narrow gap (10-25%); a wider gap (30-40%+) indicates the heart is
  // working harder during daily movement. The absolute number matters less than
  // the week-over-week trend — rising strain with no change in routine can
  // signal overtraining, stress, or illness onset.
  //
  // Assumptions:
  //  • Walking HR is a representative sub-maximal load. A true strain model
  //    would incorporate max HR, HR reserve, METs, and training impulse (TRIMP).
  //  • Resting HR is the floor. In practice, Apple Watch resting HR is a daily
  //    summary (not truly basal), but it's the best available floor.
  //  • 30-day window smooths daily noise. A 7-day window is more responsive
  //    but noisier; the 30-day avg trades latency for stability.
  //
  // TODO(calibration): population-norm tuning. A 25% threshold for "elevated"
  //   is a heuristic. With enough population data, this threshold can be
  //   calibrated against age, sex, fitness level, and HRV.
  const strain = rhrAvg && walkAvg ? Math.round(((walkAvg - rhrAvg) / rhrAvg) * 100) : null;

  return (
    <section className="lead">
      <article className="card activity-strain-card">
        <h2>{tr("Cardiovascular load")}</h2>
        <p className="activity-strain-desc">
          {tr("The gap between your resting and walking heart rate estimates how hard your cardiovascular system worked this month. A wider gap means higher strain.")}
        </p>
        {strain !== null ? (
          <div className={`activity-strain-value ${strain > 25 ? "up" : ""}`}>
            <strong>+{strain}%</strong>
            <span>{tr("walking HR above resting")}</span>
          </div>
        ) : (
          <p className="empty">{tr("Not enough heart rate data for a strain estimate.")}</p>
        )}
        <div className="activity-strain-meta mono">
          {rhrAvg ? <span>{tr("Resting avg:")} {Math.round(rhrAvg)} bpm</span> : null}
          {walkAvg ? <span>{tr("Walking avg:")} {Math.round(walkAvg)} bpm</span> : null}
        </div>
      </article>
    </section>
  );
}

async function ActivityIntroNote() {
  const tr = await getPageText();
  if ((await strainWeeks()).some((week) => week.latest)) return null;
  return (
    <section className="route-note">
      <p>
        {tr("Steps and exercise minutes come from Apple Health. Sync from the HealthSave app to see your daily strain.")}{" "}
        <a href="/demo" style={{ color: "var(--accent)", fontWeight: 500 }}>
          {tr("Explore demo →")}
        </a>
      </p>
    </section>
  );
}

export default async function ActivityPage() {
  const tr = await getPageText();
  return (
    <div className="activity-page">
      <Suspense fallback={null}>
        <ActivityIntroNote />
      </Suspense>

      <Suspense fallback={<StrainSectionFallback />}>
        <StrainCards />
      </Suspense>

      <Suspense fallback={<CardSkeleton />}>
        <WeeklyStrain />
      </Suspense>

      <Suspense fallback={<CardSkeleton />}>
        <StepsTimeline />
      </Suspense>

      {/* How to read this */}
      <section className="lead">
        <article className="card">
          <h2>{tr("How to read this")}</h2>
          <div className="activity-notes">
            <div className="activity-note">
              <strong>{tr("Steps.")}</strong>{" "}{tr("Your daily step count from Apple Health. 7,000–10,000/day is a solid baseline for most adults. The trend ribbon shows whether you're moving more or less than usual.")}
            </div>
            <div className="activity-note">
              <strong>{tr("Exercise minutes.")}</strong> {tr("Apple Watch records this automatically when your heart rate indicates moderate activity. 150 minutes/week is the WHO guideline — the card shows your daily contribution.")}
            </div>
            <div className="activity-note">
              <strong>{tr("Resting heart rate.")}</strong> {tr("Lower is generally better (a fit heart pumps more blood per beat). A sustained rise can signal overtraining, stress, or illness — the ribbon catches those shifts.")}
            </div>
            <div className="activity-note">
              <strong>{tr("Walking heart rate.")}</strong>{" "}{tr("Your heart rate during a typical walk. A drop over time means you're getting fitter (less effort for the same walk). A sudden rise is worth watching.")}
            </div>
            <div className="activity-note">
              <strong>{tr("Cardiovascular load.")}</strong> {tr("The percentage gap between walking HR and resting HR. A wider gap means your heart works harder during daily activity. Trends show fitness changes — the absolute number matters less than the direction over weeks.")}
            </div>
          </div>
        </article>
      </section>
    </div>
  );
}
