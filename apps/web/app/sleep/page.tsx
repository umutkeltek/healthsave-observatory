import { getPageText } from "../lib/i18n.server";
import type { Metadata } from "next";

import { BaselineRibbon } from "../components/BaselineRibbon";
import { DayRuler, DayScrub, ScrubAnswer } from "../components/chart/DayRuler";
import { buildScrubSeries, calendarDays, usualBand } from "../components/chart/dayScrub";
import { ConsistencyGauge, Hypnogram, StageBreakdown } from "../components/SleepVisuals";
import { calendarDayKey, localDate } from "../lib/analyticalTime";
import { safeSeriesForRange, safeTimeBasis } from "../lib/load";
import { seriesCoverage } from "../lib/ranges";
import {
  bedtimeDelta,
  bedtimeLabel,
  consistencyScore,
  deriveNight,
  durationLabel,
  endedLastNight,
  groupSleepNights,
  nightLabel,
  nightlyDurations,
  sleepDebt,
  sleepTrends,
  type SleepNight,
} from "../lib/sleep";
import { readingDate } from "../lib/todayPresentation";

export const revalidate = 30;
export async function generateMetadata(): Promise<Metadata> {
  const tr = await getPageText();
  return { title: tr("Sleep · HealthSave Observatory") };
}

export default async function SleepPage() {
  const tr = await getPageText();
  // The last 30 days; when they hold nothing, the widest window, so a brand-new
  // sync has a chance to show something before the full 30d fills - labelled
  // as such. A read that failed is unreachable, never "no sleep data yet".
  const [read, basis] = await Promise.all([safeSeriesForRange("sleep.stage", "30d"), safeTimeBasis()]);

  if (read.kind === "unreachable") {
    return (
      <section className="lead">
        <article className="hero sleep-hero firstrun">
          <div className="hero-eyebrow">{tr("Sleep")}</div>
          <h2>{tr("Sleep could not load")}</h2>
          <p className="recovery-line">
            {tr("The Observatory API did not answer, so your nights cannot be shown right now.")}
          </p>
          <div style={{ marginTop: 16, display: "flex", gap: 12 }}>
            <a href="/" className="btn btn-ghost">
              {tr("← Today")}
            </a>
          </div>
        </article>
      </section>
    );
  }

  if (read.kind === "empty" && read.olderData === "unknown") {
    return (
      <section className="lead">
        <article className="hero sleep-hero firstrun">
          <div className="hero-eyebrow">{tr("Sleep")}</div>
          <h2>{tr("No sleep in the last 30 days")}</h2>
          <p className="recovery-line">{tr("Older nights could not be checked right now.")}</p>
        </article>
      </section>
    );
  }

  if (read.kind === "empty") {
    return (
      <section className="lead">
        <article className="hero sleep-hero firstrun">
          <div className="hero-eyebrow">{tr("Sleep")}</div>
          <h2>{tr("No sleep data yet")}</h2>
          <p className="recovery-line">
            {tr("Sync sleep data from HealthSave to see your nightly patterns, stage breakdown, and trends.")}
          </p>
          <p className="empty">
            {tr("Use the QR code or link to send the last 7 days from HealthSave for free.")}{" "}
            {tr("Pro adds automatic sync and your full history.")}
          </p>
          <div style={{ marginTop: 16, display: "flex", flexWrap: "wrap", gap: 12 }}>
            <a href="/settings/pair" className="btn btn-ghost">
              {tr("Pair an iPhone")}
            </a>
            <a href="/" className="btn btn-ghost">
              {tr("← Today")}
            </a>
            <a href="/demo" className="btn btn-ghost">
              {tr("Explore demo →")}
            </a>
          </div>
        </article>
      </section>
    );
  }

  const series = read.series;
  const usingFallback = read.kind === "fallback";
  const nightsMap = groupSleepNights(series.points, basis);
  const nights: SleepNight[] = [];
  for (const [key, points] of nightsMap) {
    const night = deriveNight(key, points);
    if (night) nights.push(night);
  }
  nights.sort((a, b) => b.date.localeCompare(a.date));

  const lastNight = nights[0];
  const now = Date.now();
  const trend = sleepTrends(nights);
  const consistency = consistencyScore(trend, basis);
  const debt = sleepDebt(trend);
  const { bedDelta, wakeDelta } = bedtimeDelta(trend, basis);

  // Duration array for baseline ribbon
  const durationValues = trend.durations;
  const sortedDurations = [...durationValues].sort((a, b) => a - b);
  // The last 30 nights, one slot per bedtime date, read with the day ruler.
  // A night is dated by its bedtime, so the newest slot is yesterday unless a
  // session already began today. The all-time fallback keeps the plain ribbon.
  const nightly = (() => {
    if (usingFallback) return null;
    const [yesterday, today] = calendarDays(calendarDayKey(new Date(now).toISOString(), basis)!, 2);
    const end = lastNight?.date === today ? today : yesterday;
    const dates = calendarDays(end, 30);
    const readings = nightlyDurations(nights, tr).filter((night) => night.date >= dates[0] && night.date <= end);
    if (readings.length < 2) return null;
    return buildScrubSeries({
      dates,
      readings,
      band: usualBand(readings.map((night) => night.value)),
      unit: null,
      format: (value) => durationLabel(value, tr),
    }, tr);
  })();

  return (
    <div className="sleep-page">
      {/* Hero: last night */}
      <section className="lead">
        <article className="hero sleep-hero">
          {usingFallback ? (
            (() => {
              const cov = seriesCoverage(series.points);
              return (
                <p className="meta" style={{ marginBottom: 12 }}>
                  {tr("Only")} {cov ? `${localDate(cov.first, basis, tr)} → ${localDate(cov.last, basis, tr)}` : tr("limited sleep data")} {tr("available. The Sleep page usually shows the last 30 days.")}
                </p>
              );
            })()
          ) : null}
          <div className="hero-eyebrow">{lastNight ? nightLabel(lastNight, now, basis, tr) : tr("Last night")}</div>
          {lastNight ? (
            <>
              <div className="sleep-hero-main">
                <div className="sleep-hero-lede">
                  <h1>{durationLabel(lastNight.durationMin, tr)}</h1>
                  <p className="sleep-hero-meta">
                    {bedtimeLabel(lastNight.bedtime, basis, tr)} → {bedtimeLabel(lastNight.wakeTime, basis, tr)}
                    {(bedDelta !== null || wakeDelta !== null) && (
                      <span className="sleep-delta">
                        {" · "}
                        {bedDelta !== null && tr("{0}{1} min bed", bedDelta > 0 ? "+" : "", bedDelta)}
                        {bedDelta !== null && wakeDelta !== null && ", "}
                        {wakeDelta !== null && tr("{0}{1} min wake", wakeDelta > 0 ? "+" : "", wakeDelta)}
                        {tr(" vs usual")}
                      </span>
                    )}
                  </p>
                  <Hypnogram tr={tr} segments={lastNight.segments} basis={basis} />
                </div>
                <div className="sleep-hero-side">
                  <StageBreakdown tr={tr} night={lastNight} />
                </div>
              </div>
            </>
          ) : (
            <p className="empty">{tr("Not enough data to identify a complete night.")}</p>
          )}
        </article>
      </section>

      {/* Stats row */}
      <section className="sleep-stats-row">
        <article className="card sleep-stat-card">
          <span className="sleep-stat-label">{tr("Consistency")}</span>
          <ConsistencyGauge tr={tr} score={consistency} />
        </article>
        <article className="card sleep-stat-card">
          <span className="sleep-stat-label">{tr("Sleep debt")}</span>
          {debt !== null ? (
            <div className={`sleep-debt ${debt > 0 ? "warn" : "good"}`}>
              <strong>{debt > 0 ? `+${debt}h` : "0h"}</strong>
              <span>{debt > 0 ? tr("behind 8h target") : tr("on track")}</span>
            </div>
          ) : (
            <p className="empty">{tr("Need more data.")}</p>
          )}
        </article>
        <article className="card sleep-stat-card">
          <span className="sleep-stat-label">{tr("Efficiency")}</span>
          {trend.efficiencies.length > 0 ? (
            <div className="sleep-debt good">
              <strong>{Math.round(trend.efficiencies[trend.efficiencies.length - 1])}%</strong>
              <span>{lastNight && endedLastNight(lastNight, now, basis) ? tr("last night") : tr("latest night")}</span>
            </div>
          ) : (
            <p className="empty">{tr("No data.")}</p>
          )}
        </article>
        <article className="card sleep-stat-card">
          <span className="sleep-stat-label">{tr("Avg duration")}</span>
          {sortedDurations.length > 0 ? (
            <div className="sleep-debt">
              <strong>{durationLabel(Math.round(sortedDurations.reduce((a, b) => a + b) / sortedDurations.length), tr)}</strong>
              <span>{trend.dates.length} {tr("nights")}</span>
            </div>
          ) : (
            <p className="empty">{tr("No data.")}</p>
          )}
        </article>
      </section>

      {/* 30-day duration trend */}
      {nightly ? (
        <section className="lead">
          <article className="card">
            <DayScrub series={nightly}>
              <h2 className="scrub-soft">{tr("30-day duration trend")}</h2>
              <BaselineRibbon tr={tr}
                values={[]}
                scrub={nightly}
                height={132}
                ariaLabel={nightly.usual ? tr("Sleep duration for each of the last 30 nights, with your usual range as a band") : tr("Sleep duration for each of the last 30 nights")}
              />
              <DayRuler label={tr("Sleep duration, night")} />
              <ScrubAnswer />
              <p className="scrub-caption scrub-soft">{tr("Nights carry the date of the evening they began. Times are in {0}.", basis.time_zone)}</p>
            </DayScrub>
          </article>
        </section>
      ) : durationValues.length >= 3 && (
        <section className="lead">
          <article className="card">
            <h2>{usingFallback ? tr("Duration trend · all time") : tr("30-day duration trend")}</h2>
            <BaselineRibbon tr={tr}
              values={durationValues}
              height={132}
              axis={usingFallback ? [tr("first night"), tr("latest night")] : [tr("30 days ago"), tr("today")]}
              hoverLabels={trend.dates.map((d) =>
                readingDate(d, tr),
              )}
              unit="min"
              ariaLabel={
                usingFallback
                  ? tr("Sleep duration over all recorded nights against your personal baseline")
                  : tr("Sleep duration over the last 30 days against your personal baseline")
              }
            />
          </article>
        </section>
      )}

      {/* How to read this */}
      <section className="lead">
        <article className="card">
          <h2>{tr("How to read this")}</h2>
          <div className="sleep-notes">
            <div className="sleep-note">
              <strong>{tr("Hypnogram.")}</strong> {tr("Each bar is a recorded interval; its width reflects elapsed time. Colours match common detailed sleep stages:")}{" "}
              <span className="sleep-note-deep">{tr("deep")}</span>,{" "}
              <span style={{ color: "var(--sleep-core)" }}>{tr("core")}</span>,{" "}
              <span style={{ color: "var(--sleep-rem)" }}>REM</span>{tr(", and")}{" "}
              <span style={{ color: "var(--sleep-awake)" }}>{tr("awake")}</span>{tr(". Light or unspecified sleep from other sources is labeled explicitly. A typical night cycles through detailed stages ~4–6 times.")}
            </div>
            <div className="sleep-note">
              <strong>{tr("Consistency.")}</strong> {tr("A score from 0–100 that measures how regular your bedtime and wake time are.")}{" "}
              {tr("80+ is excellent — you go to bed and wake up within ~30 minutes of the same time each night.")}{" "}
              {tr("Below 50 means your schedule varies widely and your circadian rhythm may feel the shift.")}
            </div>
            <div className="sleep-note">
              <strong>{tr("Sleep debt.")}</strong> {tr("The cumulative shortfall against an 8-hour target over the visible window.")}{" "}
              {tr("Positive hours means you're behind — a few hours is normal after a short night, a double-digit debt deserves attention.")}
            </div>
            <div className="sleep-note">
              <strong>{tr("Efficiency.")}</strong> {tr("Time asleep ÷ time in bed. 85%+ is typical for healthy adults.")}{" "}
              {tr("Fragmented sleep (many awake segments) drives this number down.")}
            </div>
          </div>
        </article>
      </section>
    </div>
  );
}
