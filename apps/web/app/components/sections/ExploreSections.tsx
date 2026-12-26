import { english } from "../../lib/pageText";
import { getPageText } from "../../lib/i18n.server";
// The Explore dashboard body (server component). Reads the parsed dashboard
// state, fetches each panel's metric series once (deduped), and renders each
// panel with the shared grain/stat applied via the pure analytics engine. The
// interactive bits are client islands (ExploreControls / PanelToolbar); the
// charts are server-rendered and re-run whenever the URL state changes.

import {
  type AnalyticalTimeBasis,
  currentAnalyticalDayOfWeek,
  localDate,
  metricBasis,
  timeBasisLabel,
  UTC_TIME_BASIS,
} from "../../lib/analyticalTime";
import { hrZoneHistogram, weekHourPivot } from "../../lib/analytics";
import {
  fetchRange,
  normalize,
  type ExplorePanel,
  type ExploreState,
} from "../../lib/explore";
import { exploreLinePoints, exploreWeekdays, usesActivityDays, type ExploreRead } from "../../lib/exploreReadings";
import { loadExplore } from "../../lib/loadExplore";
import { safeMetrics, safeTimeBasis } from "../../lib/load";
import { DayOfWeekChart } from "../DayOfWeekChart";
import { ExploreControls, PanelToolbar, type MetricOpt } from "../ExploreControls";
import { HeatmapChart } from "../HeatmapChart";
import { MultiSeriesChart, type ChartSeries } from "../MultiSeriesChart";
import { ZoneBar } from "../ZoneBar";

// Honest data-density hint: tells the user how many samples their dashboard
// actually pulled and the calendar span. "All time" hides nothing — the user
// sees the full history's earliest/latest stamp. "30d" with only 6 days of
// data is honest too: the user can see why their chart looks sparse.
type Density = {
  totalPoints: number;
  metricsWithData: number;
  metricsTotal: number;
  earliest: string | null;
  latest: string | null;
};

function computeDensity(reads: ExploreRead[]): Density | null {
  let total = 0;
  let metricsWithData = 0;
  let earliest: string | null = null;
  let latest: string | null = null;
  for (const { points, buckets } of reads) {
    if (buckets) {
      if (buckets.length) metricsWithData += 1;
      for (const b of buckets) {
        total += b.numeric_count;
        if (!earliest || Date.parse(b.first_at) < Date.parse(earliest)) earliest = b.first_at;
        if (!latest || Date.parse(b.last_at) > Date.parse(latest)) latest = b.last_at;
      }
      continue;
    }
    const valued = points.filter((p) => p.value !== null);
    if (valued.length > 0) metricsWithData += 1;
    total += valued.length;
    for (const p of valued) {
      if (!earliest || Date.parse(p.t) < Date.parse(earliest)) earliest = p.t;
      if (!latest || Date.parse(p.t) > Date.parse(latest)) latest = p.t;
    }
  }
  const metricsTotal = reads.length;
  if (total === 0) return null;
  return { totalPoints: total, metricsWithData, metricsTotal, earliest, latest };
}

function DataDensityHint({ tr = english, density, range, timeBasis }: { density: Density; range: string; timeBasis: AnalyticalTimeBasis } & { tr?: typeof english }) {
  return (
    <p className="explore-density mono">
      {density.totalPoints.toLocaleString(tr.locale)} {tr("samples across")}{" "}
      {density.metricsWithData}/{density.metricsTotal} {tr("signals")}
      {density.earliest && density.latest && (
        <>
          {" · "}
          {localDate(density.earliest, timeBasis, tr)} → {localDate(density.latest, timeBasis, tr)}
          {range === "all" ? tr(" (entire history)") : ""}
        </>
      )}
    </p>
  );
}

function PanelChart({ tr = english,
  panel,
  state,
  reads,
  nameById,
  unitById,
  timeBasis,
}: {
  panel: ExplorePanel;
  state: ExploreState;
  reads: Awaited<ReturnType<typeof loadExplore>>;
  nameById: Map<string, string>;
  unitById: Map<string, string>;
  timeBasis: AnalyticalTimeBasis;
} & { tr?: typeof english }) {
  const { grain, stat } = state;
  const error = panel.metrics.map((id) => reads.get(id, panel.chart).error).find(Boolean);
  if (error) return <p className="empty">{tr.label(error)}</p>;

  if (panel.chart === "line") {
    const overlay = panel.metrics.length > 1;
    const series: ChartSeries[] = panel.metrics.map((id) => {
      const points = exploreLinePoints(reads.get(id, panel.chart), state, metricBasis(id, timeBasis));
      // Overlaid metrics are normalized so different units share one axis
      // honestly (each on its own scale); timestamps remain unchanged.
      const values = points.map((point) => point.value);
      const normalized = overlay ? normalize(values) : values;
      return {
        label: nameById.get(id) ?? id,
        points: points.map((point, index) => ({ ...point, value: normalized[index] })),
      };
    });
    const unit = overlay ? null : unitById.get(panel.metrics[0]) || null;
    return (
      <>
        <MultiSeriesChart tr={tr} series={series} unit={unit} basis={grain === "raw" ? timeBasis : UTC_TIME_BASIS} />
        {overlay && <p className="panel-note">{tr("Overlaid signals are normalized to their own 0–1 range.")}</p>}
      </>
    );
  }

  const primary = panel.metrics[0];
  const read = reads.get(primary, panel.chart);
  const pts = read.points;
  const unit = unitById.get(primary) ?? "";
  const basis = metricBasis(primary, timeBasis);
  if (panel.chart === "heatmap") return <><p className="meta">{timeBasisLabel(basis, tr)}</p><HeatmapChart tr={tr} cells={weekHourPivot(pts, stat, basis)} unit={unit} /></>;
  if (panel.chart === "weekday") return <><p className="meta">{timeBasisLabel(basis, tr)}</p><DayOfWeekChart tr={tr} cells={exploreWeekdays(read, stat, basis)} unit={unit} todayDow={currentAnalyticalDayOfWeek(basis)} /></>;
  return <ZoneBar tr={tr} zones={hrZoneHistogram(pts)} />;
}

export async function ExploreSections({ state }: { state: ExploreState }) {
  const tr = await getPageText();
  const [loadedMetrics, timeBasis] = await Promise.all([safeMetrics(), safeTimeBasis()]);
  const metrics = loadedMetrics ?? [];
  const metricOpts: MetricOpt[] = metrics.map((m) => ({
    id: m.id,
    display_name: m.display_name,
    category: m.category,
  }));
  const nameById = new Map(metrics.map((m) => [m.id, tr.label(m.display_name)] as const));
  const unitById = new Map(metrics.map((m) => [m.id, m.canonical_unit ?? ""] as const));

  const range = fetchRange(state);
  const reads = await loadExplore(state, timeBasis);
  const density = computeDensity(reads.all);
  const finishedDays = state.stat === "mean" && state.panels.some(({ chart, metrics }) =>
    metrics.some((id) => usesActivityDays(id, chart, state)));

  return (
    <>
      <ExploreControls state={state} metrics={metricOpts} />
      {density && <DataDensityHint tr={tr} density={density} range={range} timeBasis={timeBasis} />}
      {finishedDays && <p className="panel-note">{tr("Activity averages use finished days only.")}</p>}
      {state.panels.length === 0 ? (
        <p className="empty">{tr("No panels yet — add a signal above to start building your view.")}</p>
      ) : (
        <div className="explore-grid">
          {state.panels.map((panel, i) => (
            <article className="card explore-panel" key={`${i}-${panel.chart}-${panel.metrics.join(",")}`}>
              <PanelToolbar state={state} index={i} metrics={metricOpts} />
              <PanelChart tr={tr}
                panel={panel}
                state={state}
                reads={reads}
                nameById={nameById}
                unitById={unitById}
                timeBasis={timeBasis}
              />
            </article>
          ))}
        </div>
      )}
    </>
  );
}
