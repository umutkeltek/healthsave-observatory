import { english } from "../lib/pageText";
import { type AnalyticalTimeBasis, metricBasis } from "../lib/analyticalTime";
import type { MetricSeries } from "../lib/api";
import { formatAgo, formatValue } from "../lib/format";
import {
  dailyReadings,
  readingDate,
  stepTotalSource,
  todayKey,
  todayReadings,
  trendWindow,
} from "../lib/todayPresentation";
import { hasDailyTotalSemantics, sourceGroupLabel, splitBySource } from "../lib/series";
import { metricOneLiner } from "../lib/metricNotes";
import { TodayReadingTile, TodayTileAffordance } from "./TodayExploration";
import { Sparkline } from "./MetricCard";

export function TodayMetricCard({ tr = english,
  basis: saved,
  series,
  id,
  title,
  sourceLabels = {},
}: {
  basis: AnalyticalTimeBasis;
  series: MetricSeries | null;
  id: string;
  title: string;
  // Device name per stream id (or source id).
  sourceLabels?: Record<string, string>;
} & { tr?: typeof english }) {
  const basis = metricBasis(id, saved);
  const readings = todayReadings(series, basis);
  const latest = readings.at(-1);
  const source = stepTotalSource(series, latest, latest?.stream_id ? sourceLabels[latest.stream_id] : null, tr);
  const isDailyTotal = hasDailyTotalSemantics(readings);
  const today = series?.phone_today ?? todayKey(isDailyTotal ? "day-total" : "readings", basis, new Date().toISOString());
  const days = dailyReadings(readings, basis);
  const daily = trendWindow(days, 7, today);
  const latestDay = days.at(-1)?.date ?? today;
  const unit = series?.metric.canonical_unit;
  const isSleep = id === "sleep.duration" && unit === "min";
  const recentTotals = daily.slice(-7);
  const largestTotal = Math.max(1, ...recentTotals.map((point) => point.value));
  const sleepMinutes = Math.round(latest?.value ?? 0);
  const value = latest
    ? isSleep
      ? Math.floor(sleepMinutes / 60)
      : formatValue(latest.value, undefined, undefined, tr)
    : "—";
  const displayUnit = isSleep
    ? tr("h {0}m", sleepMinutes % 60)
    : id === "activity.steps" && unit === "count"
      ? tr("steps")
      : unit === "breaths/min"
        ? tr("br/min")
        : unit;
  const tone = id.startsWith("sleep.")
    ? "sleep"
    : id.startsWith("activity.")
      ? "activity"
      : "vital";

  const className = `today-metric today-metric-${tone}`;
  // RMSSD sits beside SDNN; one line keeps the reader from comparing the two.
  const note = metricOneLiner(id);
  // The card shows one device. When another device reports the same metric
  // (an Apple Watch and a Whoop), name the one shown and give the other's
  // latest reading on its own line: two readings, never averaged.
  const groups = series && !isDailyTotal ? splitBySource(series.points) : [];
  const shownIndex = latest
    ? groups.findIndex((g) => g.sourceId === latest.source_id && g.streamId === (latest.stream_id ?? null))
    : -1;
  const shownLabel = groups.length > 1 && shownIndex >= 0 ? sourceGroupLabel(groups[shownIndex], sourceLabels, shownIndex, tr) : null;
  const others = groups.length > 1
    ? groups
        .map((group, index) => ({ group, index }))
        .filter(({ index }) => index !== shownIndex)
        .map(({ group, index }) => `${sourceGroupLabel(group, sourceLabels, index, tr)} ${formatValue(group.latest.value, undefined, undefined, tr)} ${displayUnit ?? ""}`.trim())
    : [];
  const when = !isDailyTotal
    ? tr("Latest reading {0}", formatAgo(latest?.t, tr))
    : latestDay === today ? tr("Total for today so far") : tr("Daily total for {0}", readingDate(latestDay, tr));
  const contents = (
    <>
      <div className="today-metric-heading">
        <h2>{tr.label(title)}</h2>
        <TodayTileAffordance />
      </div>
      {note && <span className="today-metric-note">{tr.label(note)}</span>}
      {others.length > 0 && (
        <span className="today-metric-note">{tr("Also")} {others.join(", ")} {tr("· kept apart, not averaged")}</span>
      )}
      <div className="today-metric-reading">
        <strong>{value}</strong>
        {latest && <span>{displayUnit}</span>}
      </div>
      <div className="today-metric-chart" aria-hidden>
        {isDailyTotal && daily.length >= 2 ? (
          <div className="today-total-bars">
            {recentTotals.map((point, index) => (
              <span
                key={`${point.date}-${index}`}
                style={{
                  height: `${point.value > 0 ? Math.max(3, (point.value / largestTotal) * 100) : 0}%`,
                }}
              />
            ))}
          </div>
        ) : daily.length >= 2 ? (
          <Sparkline tr={tr}
            values={daily.map((day) => day.value)}
            label={tr("Daily median")}
          />
        ) : (
          <span className="today-metric-empty">
            {latest
              ? tr("More recent days will build a trend")
              : tr("No readings in the past 30 days")}
          </span>
        )}
      </div>
      <div className="today-metric-footer">
        {latest && isDailyTotal ? (
          <>
            <span>{source ? tr("Daily total · {0}", source) : tr("Daily total")}</span>
            <time dateTime={latestDay}>
              {latestDay === today ? tr("Today so far") : readingDate(latestDay, tr)}
            </time>
          </>
        ) : latest ? (
          <>
            <span>
              {shownLabel
                ? tr("Latest · {0}", shownLabel)
                : tr("Latest reading")}
            </span>
            <time dateTime={latest.t}>{formatAgo(latest.t, tr)}</time>
          </>
        ) : (
          <span>{tr("No recent data")}</span>
        )}
      </div>
    </>
  );
  return (
    <TodayReadingTile
      id={id}
      title={tr.label(title)}
      className={className}
      readingLabel={
        latest
          ? `${value} ${displayUnit ?? ""}. ${source ? `${source}. ` : ""}${when}`
          : tr("No recent readings")
      }
    >
      {contents}
    </TodayReadingTile>
  );
}
