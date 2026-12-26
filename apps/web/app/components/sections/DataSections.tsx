import { getPageText } from "../../lib/i18n.server";
import { resolveWebAuth } from "../../lib/webAuthStore.server";
// The Data explorer, split into independently-streamed async sections (same
// pattern as TodaySections). The explorer grid is the heavy read; readiness
// and export ride their own boundaries so a slow coverage aggregate never
// gates the filter bar's first paint. Shared reads (readiness, metrics) are
// cache()-deduped in lib/load.ts.

import { DataTable } from "../DataTable";
import { DayOfWeekChart } from "../DayOfWeekChart";
import { ExportCard } from "../ExportCard";
import { FilterBar } from "../FilterBar";
import { HeatmapChart } from "../HeatmapChart";
import { MetricCard } from "../MetricCard";
import { ReadinessCard } from "../ReadinessCard";
import { SleepCard } from "../SleepCard";
import { SourceDistribution } from "../SourceDistribution";
import { ZoneBar } from "../ZoneBar";
import { currentAnalyticalDayOfWeek, metricBasis, timeBasisLabel } from "../../lib/analyticalTime";
import { dayOfWeekPivot, distribution, hrZoneHistogram, weekHourPivot } from "../../lib/analytics";
import type { MetricSeries, MetricSummary, SeriesPoint, StreamView } from "../../lib/api";
import {
  type DataState,
  GRID_METRICS,
  loadReadinessSparklines,
  safeExportMetrics,
  safeMetrics,
  safeReadiness,
  safeSeries,
  safeSeriesRead,
  safeStreams,
  safeTimeBasis,
} from "../../lib/load";
import { friendlyName } from "../../lib/provenance";
import { hasUsablePoints, rangeLabel } from "../../lib/ranges";

export const RANGES = ["24h", "7d", "30d", "90d", "1y", "all"];
// The range the Data page shows when the URL names none it knows.
export const DEFAULT_DATA_RANGE = "7d";
// N+1 guard: never fetch more than this many series in one render. The default
// (unfiltered) grid uses the smaller ceiling; an explicit category filter may
// show a few more, but stays bounded.
const DEFAULT_CAP = 8;
const FILTERED_CAP = 12;

export type DataFilters = {
  metricSel: string;
  categorySel: string;
  sourceSel: string;
  deviceSel: string;
  sortSel: string;
  range: string;
};

type Card = { metric: MetricSummary; series: MetricSeries | null };

// The Patterns panels read the selected metric's own series. A read that failed
// (or never happened because the catalog failed) is "unreachable" and shows no
// panels: demo readings never stand in for a person's data outside /demo.
export function patternsState(series: MetricSeries | null): DataState {
  if (series === null) return "unreachable";
  return hasUsablePoints(series) ? "data" : "empty";
}

export function buildSourceLabels(points: SeriesPoint[], streams: StreamView[]): Record<string, string> {
  const streamById = new Map(streams.map((stream) => [stream.id, stream]));
  const labels: Record<string, string> = {};

  for (const point of points) {
    const stream = point.stream_id ? streamById.get(point.stream_id) : undefined;
    if (stream) {
      labels[point.source_id] = friendlyName(stream.source_plugin_id);
    } else if (!(point.source_id in labels)) {
      labels[point.source_id] = point.source_id;
    }
  }

  return labels;
}

// Sort the visible cards by the chosen key, derived from each series.
export function sortCards(cards: Card[], sort: string): Card[] {
  if (sort === "name") {
    return [...cards].sort((a, b) => a.metric.display_name.localeCompare(b.metric.display_name));
  }
  const sortValue = (card: Card): number => {
    const points = (card.series?.points ?? []).filter(
      (point) => point.value !== null && Number.isFinite(point.value),
    );
    if (sort === "coverage") return points.length;
    const timestamps = points.map((point) => Date.parse(point.t)).filter(Number.isFinite);
    return timestamps.length > 0 ? Math.max(...timestamps) : Number.NEGATIVE_INFINITY;
  };
  if (sort === "recent" || sort === "coverage") {
    return [...cards].sort((a, b) => sortValue(b) - sortValue(a));
  }
  return cards; // default order
}

export async function ExplorerSection({ filters }: { filters: DataFilters }) {
  const tr = await getPageText();
  const { metricSel, categorySel, sourceSel, deviceSel, sortSel, range } = filters;

  const [metrics, streams, timeBasis] = await Promise.all([
    safeMetrics(),
    safeStreams(),
    safeTimeBasis(),
  ]);
  const all = metrics ?? [];
  const categories = [...new Set(all.map((m) => m.category).filter(Boolean))].sort();

  // Default grid, also the fallback when the backend is unreachable (so the
  // page still renders the familiar cards in their graceful empty state).
  const fallback: MetricSummary[] = GRID_METRICS.map((g) => ({
    id: g.id,
    display_name: g.title,
    category: "",
    value_type: "",
    canonical_unit: null,
  }));

  // Resolve the visible metric set from the active filters, bounded to guard N+1.
  let visible: MetricSummary[];
  // Default-grid metrics that only earn a card when they hold readings.
  const optional = new Set<string>();
  if (all.length === 0) {
    visible = fallback;
  } else if (metricSel) {
    visible = all.filter((m) => m.id === metricSel);
  } else if (categorySel) {
    visible = all.filter((m) => m.category === categorySel).slice(0, FILTERED_CAP);
  } else {
    const byId = new Map(all.map((m) => [m.id, m]));
    const defaults = GRID_METRICS.map((g) => byId.get(g.id)).filter((m): m is MetricSummary => Boolean(m));
    visible = (defaults.length ? defaults : all).slice(0, DEFAULT_CAP);
    // RMSSD is its own HRV measure: when it streams it gets its own card
    // right after SDNN, never merged into it (healthOpinion.ts).
    const rmssd = byId.get("vital.hrv_rmssd");
    const sdnnAt = visible.findIndex((m) => m.id === "vital.hrv_sdnn");
    if (rmssd && sdnnAt >= 0) {
      visible.splice(sdnnAt + 1, 0, rmssd);
      optional.add(rmssd.id);
    }
  }
  const isDefault = !metricSel && !categorySel;
  // A metric id in the URL that resolves to nothing (backend reachable) is an
  // invalid selection — show an honest empty state, not "0 metrics" + demo.
  const unknownMetric = Boolean(metricSel) && all.length > 0 && visible.length === 0;

  const [allReads, sleep] = await Promise.all([
    Promise.all(visible.map((m) => safeSeriesRead(m.id, range))),
    isDefault ? safeSeries("sleep.stage", range) : Promise.resolve(null),
  ]);
  const shown = visible.map((m, i) => {
    const read = allReads[i];
    return !optional.has(m.id) || (read.kind === "series" && read.series.points.length > 0);
  });
  visible = visible.filter((_, i) => shown[i]);
  const reads = allReads.filter((_, i) => shown[i]);

  // Source + device facets from the actually-fetched points.
  const seriesList = reads.map((read) => (read.kind === "series" ? read.series : null));
  // A metric the backend answered 404 for is not found, not unreachable.
  const notFound = new Set(visible.filter((_, i) => reads[i].kind === "not-found").map((m) => m.id));
  const allPoints = seriesList.flatMap((s) => s?.points ?? []);
  const sourceLabels = buildSourceLabels(allPoints, streams ?? []);
  const sources = [...new Set(allPoints.map((p) => p.source_id))]
    .map((id) => ({ id, label: sourceLabels[id] ?? id }))
    .sort((a, b) => a.label.localeCompare(b.label));
  const streamLabels = new Map((streams ?? []).map((s) => [s.id, s.device_label ?? s.source_plugin_id]));
  // Device names for a card that shows two sources apart: the stream's own
  // label ("Apple Watch", "Whoop"), falling back to the source name.
  const deviceLabels: Record<string, string> = {
    ...sourceLabels,
    ...Object.fromEntries((streams ?? []).map((s) => [s.id, s.device_label ?? friendlyName(s.source_plugin_id)])),
  };
  const deviceIds = [...new Set(allPoints.map((p) => p.stream_id).filter((s): s is string => Boolean(s)))];
  const devices = deviceIds
    .map((id) => ({ id, label: streamLabels.get(id) ?? id }))
    .sort((a, b) => a.label.localeCompare(b.label));

  const keep = (p: SeriesPoint): boolean =>
    (!sourceSel || p.source_id === sourceSel) && (!deviceSel || p.stream_id === deviceSel);
  const filtering = Boolean(sourceSel || deviceSel);

  const dist = distribution(allPoints.filter(keep));

  // Apply the source/device filter to each series client-side, then sort.
  const cards = sortCards(
    visible.map((metric, i) => {
      const series = seriesList[i];
      // A day's total may come from another device, so a filtered card shows readings only.
      const filtered = series && filtering
        ? { ...series, points: series.points.filter(keep), day_totals: undefined }
        : series;
      return { metric, series: filtered };
    }),
    sortSel,
  );

  // Patterns panels for a single selected metric (exotic Grafana panels,
  // computed from its series points). Unreachable when that read failed.
  const selectedMetric: MetricSummary | null = metricSel
    ? (all.find((m) => m.id === metricSel) ??
      fallback.find((m) => m.id === metricSel) ?? {
        id: metricSel,
        display_name: metricSel.split(".").pop() ?? metricSel,
        category: "",
        value_type: "",
        canonical_unit: null,
      })
    : null;

  let patterns: { metric: MetricSummary; points: SeriesPoint[]; unit: string; isHr: boolean } | null = null;
  let patternsUnavailable: { metric: MetricSummary; reason: "not-found" | "unreachable" } | null = null;
  if (selectedMetric) {
    const liveSeries = cards.length === 1 && cards[0].metric.id === metricSel ? cards[0].series : null;
    if (notFound.has(selectedMetric.id)) {
      patternsUnavailable = { metric: selectedMetric, reason: "not-found" };
    } else if (patternsState(liveSeries) === "unreachable") {
      patternsUnavailable = { metric: selectedMetric, reason: "unreachable" };
    } else if (liveSeries) {
      patterns = {
        metric: selectedMetric,
        points: liveSeries.points,
        unit: liveSeries.metric.canonical_unit ?? "",
        isHr: selectedMetric.id.includes("heart_rate") || liveSeries.metric.canonical_unit === "bpm",
      };
    }
  }
  const patternBasis = patterns ? metricBasis(patterns.metric.id, timeBasis) : timeBasis;

  return (
    <>
      <FilterBar
        metrics={(all.length ? all : fallback).map((m) => ({
          id: m.id,
          display_name: m.display_name,
          category: m.category,
        }))}
        categories={categories}
        sources={sources}
        devices={devices}
        ranges={RANGES}
        defaultRange={DEFAULT_DATA_RANGE}
        selected={{
          range,
          category: categorySel,
          metric: metricSel,
          source: sourceSel,
          device: deviceSel,
          sort: sortSel,
        }}
      />

      <SourceDistribution tr={tr} dist={dist} sourceLabels={sourceLabels} />

      {unknownMetric ? (
        <p className="empty">{tr("No signal called “")}{metricSel}{tr("”. Pick one from the filter above.")}</p>
      ) : (
        <div className="section-label">
          {metrics === null
            ? tr("Metrics")
            : tr("{0} metric{1} · {2}{3}{4}", visible.length, visible.length === 1 ? "" : tr.pt ? "es" : "s", tr.label(rangeLabel(range)), sourceSel ? ` · ${sourceSel}` : "", deviceSel ? ` · ${streamLabels.get(deviceSel) ?? deviceSel}` : "")}
        </div>
      )}
      <section className="grid">
        {cards.map(({ metric, series }) => (
          <MetricCard tr={tr}
            key={metric.id}
            series={series}
            fallbackTitle={metric.display_name}
            missing={notFound.has(metric.id)}
            sourceLabels={deviceLabels}
          />
        ))}
        {isDefault && <SleepCard tr={tr} series={sleep} basis={timeBasis} />}
      </section>

      {patternsUnavailable && !unknownMetric && (
        <>
          <div className="section-label">{tr("Patterns ·")} {tr.label(patternsUnavailable.metric.display_name)}</div>
          <article className="card">
            <p className="empty">
              {patternsUnavailable.reason === "not-found"
                ? tr("No signal called “{0}” on this Observatory. Pick one from the filter above.", patternsUnavailable.metric.id)
                : tr("The Observatory API did not answer, so patterns for this signal cannot be shown right now.")}
            </p>
          </article>
        </>
      )}

      {patterns && !unknownMetric && (
        <>
          <div className="section-label">{tr("Patterns ·")} {tr.label(patterns.metric.display_name)}</div>
          <div className="today-grid prov-grid">
            <article className="card col-8">
              <div className="card-title">{tr("When in the week")}</div>
              <p className="meta">{timeBasisLabel(patternBasis, tr)}</p>
              <HeatmapChart tr={tr} cells={weekHourPivot(patterns.points, "mean", patternBasis)} unit={patterns.unit} />
            </article>
            <article className="card col-4">
              <div className="card-title">{tr("By weekday")}</div>
              <p className="meta">{timeBasisLabel(patternBasis, tr)}</p>
              <DayOfWeekChart tr={tr}
                cells={dayOfWeekPivot(patterns.points, "mean", patternBasis)}
                unit={patterns.unit}
                todayDow={currentAnalyticalDayOfWeek(patternBasis)}
              />
            </article>
            {patterns.isHr && (
              <article className="card col-12">
                <div className="card-title">{tr("Heart-rate zones")}</div>
                <ZoneBar tr={tr} zones={hrZoneHistogram(patterns.points)} />
              </article>
            )}
            <article className="card col-12">
              <div className="card-title">{tr("Recent readings")}</div>
              <DataTable points={patterns.points} unit={patterns.unit} sourceLabels={sourceLabels} basis={timeBasis} />
            </article>
          </div>
        </>
      )}
    </>
  );
}

export async function DataReadinessSection() {
  const tr = await getPageText();
  const readiness = await safeReadiness();
  const sparklines = await loadReadinessSparklines(readiness);
  const canPair = (await resolveWebAuth()).mode === "password";
  return (
    <>
      <div className="section-label" style={{ marginTop: 36 }}>
        {tr("Data readiness")}
      </div>
      <section className="lead">
        <ReadinessCard tr={tr} readiness={readiness} sparklines={sparklines} canPair={canPair} />
      </section>
    </>
  );
}

export async function DataExportSection() {
  const tr = await getPageText();
  const [exportMetrics, basis] = await Promise.all([safeExportMetrics(), safeTimeBasis()]);
  return (
    <>
      <div className="section-label" style={{ marginTop: 36 }}>
        {tr("Take it with you")}
      </div>
      <section className="lead">
        <ExportCard metrics={exportMetrics} basis={basis} />
      </section>
    </>
  );
}
