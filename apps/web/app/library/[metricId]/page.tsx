import { getPageText } from "../../lib/i18n.server";
import { english } from "../../lib/pageText";
import type { Metadata } from "next";
import Link from "next/link";

import { detectDivergence, groupBySource } from "../../lib/analytics";
import { anomalyPinIndices } from "../../lib/annotations";
import { quantile } from "../../components/chart/scale";
import { daysCovered, formatValue } from "../../lib/format";
import { comparability } from "../../lib/healthOpinion";
import {
  chartViewLabel,
  dailyGroupSummaries,
  dailyPoints,
  dailyDateLabel,
  readingLineKeys,
  shortHistoryNote,
  splitDailyGroupKey,
} from "../../lib/dailyView";
import { type AnalyticalTimeBasis, isDayTotal, readingDateLabel } from "../../lib/analyticalTime";
import type { SeriesPoint } from "../../lib/api";
import {
  agoLabel,
  type ChartRead,
  safeChartForRange,
  safeFindings,
  safeMetrics,
  safeReadiness,
  safeStreams,
  safeTimeBasis,
} from "../../lib/load";
import { METRIC_NOTES } from "../../lib/metricNotes";
import { getPinnedMetrics } from "../../lib/prefs";
import { friendlyName, shortId } from "../../lib/provenance";
import { rangeLabel, rangeSeriesView } from "../../lib/ranges";
import { hasOwnerDailyTotalSemantics, summarizeNumericSeries } from "../../lib/series";
import { lastReadingLabel } from "../../lib/todayPresentation";
import { BaselineRibbon } from "../../components/BaselineRibbon";
import { MultiSeriesChart } from "../../components/MultiSeriesChart";
import { PinButton } from "../../components/PinButton";

export const revalidate = 30;
export async function generateMetadata(): Promise<Metadata> {
  const tr = await getPageText();
  return { title: tr("Signal · HealthSave Observatory") };
}

const RANGES = ["7d", "30d", "90d", "1y", "all"] as const;
type Range = (typeof RANGES)[number];

const RANGE_CHIPS: Record<Range, string> = {
  "7d": "7 days",
  "30d": "30 days",
  "90d": "90 days",
  "1y": "1 year",
  all: "All time",
};

function numberLabel(value: number | null | undefined, tr = english): string {
  return formatValue(value, undefined, { nullLabel: "-" }, tr);
}

function latestLabel(points: SeriesPoint[], basis: AnalyticalTimeBasis, tr = english): string {
  const latest = [...points].sort((a, b) => new Date(b.t).getTime() - new Date(a.t).getTime())[0];
  return latest ? lastReadingLabel(latest.t, isDayTotal(latest), basis, tr) : tr("no recent reading");
}

export default async function MetricDetailPage({
  params,
  searchParams,
}: {
  params: Promise<{ metricId: string }>;
  searchParams: Promise<{ range?: string }>;
}) {
  const tr = await getPageText();
  const { metricId: rawId } = await params;
  const metricId = /^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$/.test(rawId) ? rawId : "";
  const sp = await searchParams;
  const range: Range = RANGES.includes(sp.range as Range) ? (sp.range as Range) : "30d";

  const noSeries: ChartRead = { read: { kind: "empty", olderData: "none" }, daily: null, dailyFailed: false };
  const [chart, metrics, readiness, pinned, findings, streams, basis] = await Promise.all([
    metricId ? safeChartForRange(metricId, range) : Promise.resolve(noSeries),
    safeMetrics(),
    safeReadiness(),
    getPinnedMetrics(),
    safeFindings(),
    safeStreams(),
    safeTimeBasis(),
  ]);

  // One state for what the chart shows: the requested range, the all-time
  // fallback (labelled as all time, always disclosed), empty, or unreachable.
  const { read, daily, dailyFailed } = chart;
  const view = rangeSeriesView(read, range, basis, tr);
  const effective = view.series;
  const metric = metrics?.find((m) => m.id === metricId) ?? effective?.metric;
  const stat = readiness?.metrics.find((m) => m.metric_id === metricId);

  // No catalog answer and no series answer: the API is down, which says
  // nothing about whether the signal exists.
  if (!metric && metrics === null) {
    return (
      <section className="lead">
        <article className="card lib-unknown">
          <h2>{tr("Signal unavailable")}</h2>
          <p className="empty">{tr("The Observatory API did not answer, so this signal cannot be shown right now.")}</p>
          <Link href="/library" className="btn">
            {tr("Back to Library")}
          </Link>
        </article>
      </section>
    );
  }

  if (!metric) {
    return (
      <section className="lead">
        <article className="card lib-unknown">
          <h2>{tr("Unknown signal")}</h2>
          <p className="empty">{tr("That signal is not in the metric registry.")}</p>
          <Link href="/library" className="btn">
            {tr("Back to Library")}
          </Link>
        </article>
      </section>
    );
  }

  // Daily view: one point per day for each device stream and scope; the
  // newest reading still comes from the raw read, which keeps the newest rows.
  const rawPoints = effective?.points ?? [];
  const points = daily ? dailyPoints(daily) : rawPoints;
  const viewLabel = chartViewLabel(effective, daily, dailyFailed, tr);
  const numericPoints = points.filter((p): p is typeof p & { value: number } => p.value !== null);
  const values = numericPoints.map((p) => p.value);
  const bySource = groupBySource(points);
  const sourceIds = [...bySource.keys()];
  const multiSource = sourceIds.length > 1;
  const isOwnerDailyTotal = hasOwnerDailyTotalSemantics(points) && !(daily && multiSource);
  const sorted = [...values].sort((a, b) => a - b);
  const { latest: latestObs } = summarizeNumericSeries(rawPoints);
  const last = latestObs?.value ?? null;

  // Resolve a point's source_id to a human label: prefer the device from the
  // stream registry, then a known integration name, then a shortened id — never
  // surface a raw 36-char UUID as the source name.
  const streamLabel = new Map(
    (streams ?? []).map((s) => [s.id, s.device_label ?? friendlyName(s.source_plugin_id)] as const),
  );
  const streamLabelFor = (id: string): string => {
    const mapped = streamLabel.get(id);
    if (mapped) return mapped;
    const friendly = friendlyName(id);
    if (friendly !== id) return friendly;
    return /^[0-9a-f]{8}-[0-9a-f]{4}-/i.test(id) ? tr("Stream {0}", shortId(id)) : id;
  };
  const sourceLabel = (key: string): string => {
    if (!daily) return streamLabelFor(key);
    const { id, dayTotal } = splitDailyGroupKey(key);
    return dayTotal ? tr("{0} (day total)", streamLabelFor(id)) : streamLabelFor(id);
  };
  const pluginByStream = new Map((streams ?? []).map((s) => [s.id, s.source_plugin_id] as const));
  const comp = comparability(
    metricId,
    daily ? sourceIds.map((key) => pluginByStream.get(splitDailyGroupKey(key).id) ?? key) : sourceIds, tr,
  );
  const fromPhone = points.some((p) => /apple|healthkit/i.test(pluginByStream.get(p.stream_id ?? "") ?? ""));
  const historyNote = shortHistoryNote({
    range: read.kind === "fallback" ? "all" : range,
    earliest: stat?.first_observation_at ?? numericPoints[0]?.t ?? null,
    fromPhone,
    complete: !dailyFailed,
    now: new Date(),
  }, tr);
  const readingSources = daily ? readingLineKeys(sourceIds) : sourceIds;
  const dayTotalLines = sourceIds.length - readingSources.length;
  const sourceCount = readingSources.length || sourceIds.length;
  const divergence = detectDivergence(
    daily ? points.filter((p) => !splitDailyGroupKey(p.source_id).dayTotal) : points,
  );
  const notes = METRIC_NOTES[metricId] ?? [];

  const stats =
    sorted.length >= 2 && (!daily || sourceIds.length === 1)
      ? [
          { label: "min", value: sorted[0] },
          { label: "P25", value: quantile(sorted, 0.25) },
          { label: "median", value: quantile(sorted, 0.5) },
          { label: "P75", value: quantile(sorted, 0.75) },
          { label: "max", value: sorted[sorted.length - 1] },
          { label: "last", value: last },
        ]
      : [];

  const perSourceSeries = multiSource
    ? [...bySource.entries()]
        .map(([sourceId, pts]) => ({
          label: sourceLabel(sourceId),
          points: pts.flatMap((point) =>
            point.value === null ? [] : [{ t: point.t, value: point.value }],
          ),
        }))
        .filter((s) => s.points.length >= 2)
    : [];

  const sourceSummaries = (
    daily
      ? dailyGroupSummaries(daily).map((group) => ({
          id: group.key,
          label: sourceLabel(group.key),
          count: group.readings,
          numericCount: group.numericReadings,
          last: lastReadingLabel(group.lastAt, splitDailyGroupKey(group.key).dayTotal, basis, tr),
        }))
      : [...bySource.entries()].map(([sourceId, pts]) => ({
          id: sourceId,
          label: sourceLabel(sourceId),
          count: pts.length,
          numericCount: pts.filter((p) => p.value !== null).length,
          last: latestLabel(pts, basis, tr),
        }))
  )
    .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label));

  const anomalies = anomalyPinIndices(
    numericPoints.map((p) => p.t),
    findings,
    metricId,
  );

  return (
    <>
      <section className="lead">
        <article className="card lib-detail-card">
          <div className="lib-detail-head">
            <div>
              <div className="hero-eyebrow">
                {tr.label(metric.category)} / {tr.label(metric.value_type)}
                {metric.canonical_unit ? ` / ${tr.label(metric.canonical_unit)}` : ""}
              </div>
              <h1 className="lib-detail-title">{tr.label(metric.display_name)}</h1>
            </div>
            <div className="lib-detail-actions">
              <PinButton metricId={metricId} pinned={pinned.includes(metricId)} />
              <nav className="lib-ranges" aria-label={tr("Range")}>
                {RANGES.map((r) => (
                  <Link
                    key={r}
                    href={`/library/${encodeURIComponent(metricId)}?range=${r}`}
                    className={`chip ${r === range ? "chip-active" : ""}`}
                  >
                    {tr.label(RANGE_CHIPS[r])}
                  </Link>
                ))}
              </nav>
            </div>
          </div>

          <div className="lib-detail-summary">
            <div className="lib-focus-number">
              <span>{tr("Latest")}</span>
              <strong>
                {numberLabel(last, tr)}
                {metric.canonical_unit && <em>{tr.label(metric.canonical_unit)}</em>}
              </strong>
              <small>
                {!stat
                  ? tr("no readiness stats")
                  : isOwnerDailyTotal
                    ? lastReadingLabel(stat.last_observation_at, true, basis, tr)
                    : tr("last {0}", agoLabel(stat.last_observation_at, tr))}
              </small>
            </div>
            <div className="lib-summary-tile">
              <span>{tr("Observations")}</span>
              <strong>{(stat?.observation_count ?? daily?.reading_count ?? values.length).toLocaleString(tr.locale)}</strong>
              <small>
                {stat
                  ? daysCovered(stat.days_with_data, tr)
                  : tr("{0} in {1}", (daily?.reading_count ?? values.length).toLocaleString(tr.locale), view.windowLabel.toLowerCase())}
              </small>
            </div>
            <div className="lib-summary-tile">
              <span>{tr("Sources")}</span>
              <strong>{sourceIds.length || "-"}</strong>
              <small>{sourceIds.length === 0 ? tr("none shown") : multiSource ? tr("kept separate") : tr("single stream")}</small>
            </div>
            <div className="lib-summary-tile">
              <span>{tr("Trend status")}</span>
              <strong>{Object.values(stat?.analyzable ?? {}).some((g) => g.is_sufficient) ? tr("Ready") : tr("Building")}</strong>
              <small>{read.kind === "fallback" ? tr("{0} shown", view.windowLabel) : tr("{0} range selected", tr.label(rangeLabel(range)))}</small>
            </div>
          </div>

          <div className="lib-chart-panel">
            <div className="lib-chart-head">
              <h2>{isOwnerDailyTotal ? tr("Daily total trace") : multiSource ? tr("Source traces") : tr("Baseline trace")}</h2>
              <p>
                {isOwnerDailyTotal
                  ? tr("One total a day over all sources, on the date your phone counted it.")
                  : multiSource
                    ? tr("Each source remains independent.")
                    : tr("The band shows your own P25-P75 range.")}
              </p>
            </div>
            {view.note && (
              <p className={`${read.kind === "fallback" ? "meta" : "empty"} lib-fallback-note`}>{view.note}</p>
            )}
            {viewLabel && (
              <p className={`${viewLabel.kind === "cut" ? "empty" : "meta"} lib-view-label`} data-view={viewLabel.kind}>
                {viewLabel.text}
              </p>
            )}
            {historyNote && <p className="meta lib-history-note">{historyNote}</p>}
            {values.length >= 2 && !multiSource && (
              <BaselineRibbon tr={tr}
                values={values}
                anomalies={anomalies}
                height={132}
                axis={[view.windowLabel, read.kind === "fallback" ? tr("latest") : tr("today")]}
                hoverLabels={numericPoints.map((p) =>
                  daily
                    ? dailyDateLabel(p.t, tr)
                    : readingDateLabel(p, basis, tr),
                )}
                unit={metric.canonical_unit}
              />
            )}
            {multiSource && perSourceSeries.length >= 1 && (
              <MultiSeriesChart tr={tr}
                series={perSourceSeries}
                unit={metric.canonical_unit}
                basis={basis}
                dateDomain={
                  numericPoints.length >= 2
                    ? [numericPoints[0].t, numericPoints[numericPoints.length - 1].t]
                    : undefined
                }
              />
            )}
            {values.length < 2 && !view.note && (
              <p className="empty lib-fallback-note">
                {stat?.observation_count
                  ? tr("No numeric readings in the {0} range. Try a longer range.", tr.label(rangeLabel(range)))
                  : tr("No data for this signal yet. It appears here when a source streams it.")}
              </p>
            )}
          </div>

          {stats.length > 0 && (
            <div className="lib-stats-strip mono">
              {stats.map((s) => (
                <span key={s.label}>
                  <span className="lib-stat-label">{tr.label(s.label)}</span> {numberLabel(s.value, tr)}
                </span>
              ))}
            </div>
          )}
        </article>
      </section>

      <section className="lead lib-detail-grid">
        <article className="card">
          <h2>{tr("Sources")}</h2>
          {sourceSummaries.length === 0 ? (
            <p className="empty">
              {read.kind === "unreachable"
                ? tr("Sources cannot be shown while the Observatory API is not answering.")
                : tr("No sources contributed points in this range.")}
            </p>
          ) : (
            <div className="lib-source-list">
              {sourceSummaries.map((source) => (
                <div key={source.id} className="lib-source-row">
                  <div>
                    <strong>{source.label}</strong>
                    <span>{source.last}</span>
                  </div>
                  <p>
                    {source.numericCount.toLocaleString(tr.locale)} {tr("numeric /")} {source.count.toLocaleString(tr.locale)} {tr("total")}
                  </p>
                </div>
              ))}
            </div>
          )}
        </article>

        <article className="card">
          <h2>{tr("Interpretation")}</h2>
          {multiSource ? (
            <p className="lib-divergence">
              <strong>
                {sourceCount} {sourceCount === 1 ? tr("source streams") : tr("sources stream")} {tr("this signal.")}
              </strong>{" "}
              {tr("Disagreeing sources stay separate.")}
              {dayTotalLines > 0
                ? tr(" The day total the phone sent is its own line; it is never added to or compared with one source.")
                : ""}
              {readingSources.length > 1 && divergence.diverged && divergence.gapPct !== null
                ? tr(" Current gap is about {0}%.", Math.round(divergence.gapPct))
                : ""}
              {comp.caveat ? ` ${comp.caveat}` : ""}
            </p>
          ) : read.kind === "unreachable" ? (
            <p className="empty">{tr("Nothing to interpret while the Observatory API is not answering.")}</p>
          ) : (
            <p className="empty">{tr("Single-source signal. Compare source behavior when another stream contributes data.")}</p>
          )}
        </article>
      </section>

      {notes.length > 0 && (
        <section className="lead">
          <div className="card">
            <h2>{tr("How to read this")}</h2>
            <ul className="lib-notes">
              {notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          </div>
        </section>
      )}

      <section className="lead">
        <p className="meta">
          <Link href="/library">{tr("Back to all signals")}</Link>
        </p>
      </section>
    </>
  );
}
