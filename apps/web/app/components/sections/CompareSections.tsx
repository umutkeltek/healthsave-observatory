import { getPageText } from "../../lib/i18n.server";
// Compare page section - controls, chart, and comparison card are one coupled
// unit (they all derive from the same catalog + series reads), so they stream
// behind a single boundary while the intro paints immediately.

import { CompareControls } from "../CompareControls";
import { ComparisonCard, type Side } from "../ComparisonCard";
import { MultiSeriesChart, type ChartSeries } from "../MultiSeriesChart";
import { type Delta, groupBySource, groupByStream, periodSplit } from "../../lib/analytics";
import type { MetricSeries, SeriesPoint, StreamView } from "../../lib/api";
import { comparability } from "../../lib/healthOpinion";
import { safeMetrics, safeSeriesRead, safeStreams, safeTimeBasis } from "../../lib/load";
import { rangeLabel } from "../../lib/ranges";

export const COMPARE_RANGES = ["7d", "30d", "90d", "1y", "all"];

const round1 = (n: number): number => Number(n.toFixed(1));
const byTime = (a: SeriesPoint, b: SeriesPoint): number => (a.t < b.t ? -1 : a.t > b.t ? 1 : 0);

function vals(points: SeriesPoint[]): number[] {
  return points.map((p) => p.value).filter((v): v is number => v !== null);
}

function timed(points: SeriesPoint[]): { t: string; value: number }[] {
  return points.flatMap((point) =>
    point.value === null ? [] : [{ t: point.t, value: point.value }],
  );
}

function mean(values: number[]): number {
  return values.length ? values.reduce((a, b) => a + b, 0) / values.length : 0;
}

type CardModel = { a: Side; b: Side; delta: Delta; caveat: string | null; warn: boolean };

// A device stream's human label - the registry's device_label, or a tidied
// fallback from the stream id so demo/unknown streams still read sensibly.
function streamLabel(id: string, labels: Map<string, string>): string {
  const known = labels.get(id);
  if (known) return known;
  const tidy = id.replace(/^demo-/, "").replace(/-/g, " ").trim();
  return tidy ? tidy.replace(/\b\w/g, (c) => c.toUpperCase()) : id;
}

export async function CompareSection({
  metricSel,
  mode,
  range,
}: {
  metricSel: string;
  mode: "period" | "source" | "device";
  range: string;
}) {
  const tr = await getPageText();
  const [metrics, streams, timeBasis] = await Promise.all([safeMetrics(), safeStreams(), safeTimeBasis()]);
  const all = metrics ?? [];
  const metricId = metricSel || all[0]?.id || null;
  const streamLabels = new Map<string, string>(
    (streams ?? []).map((s: StreamView) => [s.id, s.device_label ?? s.source_plugin_id]),
  );

  const read = metricId ? await safeSeriesRead(metricId, range) : null;
  if (read === null || read.kind !== "series" || metricId === null) {
    // Nothing to compare: the catalog or the series read failed, or there are no
    // signals yet. Say which - an illustrative comparison never stands in for
    // the person's own data outside /demo.
    const notFound = read?.kind === "not-found";
    const unreachable = !notFound && (metricId !== null || metrics === null);
    return (
      <>
        <CompareControls
          metrics={all.map((m) => ({ id: m.id, display_name: m.display_name, category: m.category }))}
          ranges={COMPARE_RANGES}
          selected={{ metric: metricSel, mode, range }}
        />
        <section className="lead">
          <article className="card">
            <p className="empty">
              {notFound
                ? tr("No signal called “{0}” on this Observatory. Pick one from the list above.", metricId)
                : unreachable
                  ? tr("The Observatory API did not answer, so this comparison cannot be shown right now.")
                  : tr("No signals yet. Sync data from HealthSave, then compare.")}
            </p>
          </article>
        </section>
        <footer className="foot">{tr("compare · nothing left this host")}</footer>
      </>
    );
  }
  const series: MetricSeries = read.series;
  const unit = series.metric.canonical_unit ?? "";

  let chart: ChartSeries[] = [];
  let card: CardModel | null = null;
  let note: string | null = null;

  if (mode === "device") {
    const groups = [...groupByStream(series.points).entries()]
      .map(([id, pts]) => ({ id, label: streamLabel(id, streamLabels), pts: [...pts].sort(byTime) }))
      .sort((a, b) => b.pts.length - a.pts.length);
    chart = groups.slice(0, 4).map((g) => ({ label: g.label, points: timed(g.pts) }));
    if (groups.length < 2) {
      note = tr("Only one device stream for this metric. Connect another device to compare.");
    } else {
      const [A, B] = groups;
      const ma = mean(vals(A.pts));
      const mb = mean(vals(B.pts));
      const abs = round1(mb - ma);
      const pct = ma !== 0 ? Number(((abs / Math.abs(ma)) * 100).toFixed(1)) : null;
      const cmp = comparability(metricId, [A.label, B.label], tr);
      card = {
        a: { label: A.label, value: round1(ma), meta: tr("{0} readings", vals(A.pts).length) },
        b: { label: B.label, value: round1(mb), meta: tr("{0} readings", vals(B.pts).length) },
        delta: { abs, pct, direction: abs > 0 ? "up" : abs < 0 ? "down" : "flat" },
        caveat: cmp.caveat,
        warn: cmp.warn,
      };
    }
  } else if (mode === "source") {
    const groups = [...groupBySource(series.points).entries()]
      .map(([source, pts]) => ({ source, pts: [...pts].sort(byTime) }))
      .sort((a, b) => b.pts.length - a.pts.length);
    chart = groups.slice(0, 4).map((g) => ({ label: g.source, points: timed(g.pts) }));
    if (groups.length < 2) {
      note = tr("Only one source for this metric. Connect another source to compare.");
    } else {
      const [A, B] = groups;
      const ma = mean(vals(A.pts));
      const mb = mean(vals(B.pts));
      const abs = round1(mb - ma);
      const pct = ma !== 0 ? Number(((abs / Math.abs(ma)) * 100).toFixed(1)) : null;
      const cmp = comparability(metricId, [A.source, B.source], tr);
      card = {
        a: { label: A.source, value: round1(ma), meta: tr("{0} readings", vals(A.pts).length) },
        b: { label: B.source, value: round1(mb), meta: tr("{0} readings", vals(B.pts).length) },
        delta: { abs, pct, direction: abs > 0 ? "up" : abs < 0 ? "down" : "flat" },
        caveat: cmp.caveat,
        warn: cmp.warn,
      };
    }
  } else {
    const sorted = [...series.points].filter((p) => p.value !== null).sort(byTime);
    const mid = Math.floor(sorted.length / 2);
    chart = [
      { label: tr("Earlier"), points: timed(sorted.slice(0, mid)) },
      { label: tr("Later"), points: timed(sorted.slice(mid)) },
    ];
    const ps = periodSplit(series.points);
    // Don't render a 0-vs-0 card when neither half has data — it reads as broken,
    // not as "no signal yet". Surface a single honest note instead.
    if (ps.a.n === 0 && ps.b.n === 0) {
      note = tr("No readings in this range. Sync a few days of data, then compare.");
    } else {
      const cmp = comparability(metricId, [...new Set(series.points.map((p) => p.source_id))], tr);
      card = {
        a: { label: tr("Earlier"), value: round1(ps.a.mean), meta: tr("{0} readings", ps.a.n) },
        b: { label: tr("Later"), value: round1(ps.b.mean), meta: tr("{0} readings", ps.b.n) },
        delta: { abs: round1(ps.delta.abs), pct: ps.delta.pct, direction: ps.delta.direction },
        caveat: cmp.warn ? cmp.caveat : null,
        warn: cmp.warn,
      };
    }
  }

  const times = series.points.map((p) => p.t).filter(Boolean).sort();
  const dateDomain: [string, string] | undefined =
    times.length >= 2 ? [times[0], times[times.length - 1]] : undefined;

  const controlMetrics = all.length
    ? all.map((m) => ({ id: m.id, display_name: m.display_name, category: m.category }))
    : [{ id: series.metric.id, display_name: series.metric.display_name, category: series.metric.category }];

  return (
    <>
      <CompareControls metrics={controlMetrics} ranges={COMPARE_RANGES} selected={{ metric: metricSel, mode, range }} />

      <section className="lead">
        <article className="card">
          <div className="card-title">
            {tr.label(series.metric.display_name)}
            {` · ${tr.label(rangeLabel(range))}`}
          </div>
          <MultiSeriesChart tr={tr} series={chart} unit={unit || null} dateDomain={dateDomain} basis={timeBasis} />
        </article>
      </section>

      {card && (
        <section className="lead">
          <ComparisonCard tr={tr}
            title={
              mode === "device"
                ? tr("Device vs device")
                : mode === "source"
                  ? tr("Source vs source")
                  : tr("Period vs previous")
            }
            unit={unit}
            a={card.a}
            b={card.b}
            delta={card.delta}
            caveat={card.caveat}
            warn={card.warn}
          />
        </section>
      )}
      {note && (
        <section className="lead">
          <article className="card">
            <p className="empty">{note}</p>
          </article>
        </section>
      )}

      <footer className="foot">
        {tr("{0} · {1} · nothing left this host", tr.label(series.metric.display_name), tr.label(rangeLabel(range)))}
      </footer>
    </>
  );
}
