import { english } from "../lib/pageText";
import { type AnalyticalTimeBasis, readingDateLabel } from "../lib/analyticalTime";
import type { MetricSeries, SeriesPoint } from "../lib/api";
import { formatValue } from "../lib/format";

// Card summarising walking load: highest-fidelity signals the device exposes.
// Each stat is a real series point with a meaningful aggregation, never an
// invented number. Empty sections collapse to an honest "no data" line.
type NamedSeries = { name: string; unit: string | null; series: MetricSeries | null; basis: AnalyticalTimeBasis };

function latest(points: SeriesPoint[]): SeriesPoint | null {
  if (points.length === 0) return null;
  return [...points].sort((a, b) => (a.t < b.t ? 1 : a.t > b.t ? -1 : 0))[0];
}

function fmt(value: number | null, unit: string | null, tr = english): string {
  return formatValue(value, unit, undefined, tr);
}

function Stat({ tr = english, name, unit, series, basis }: NamedSeries & { tr?: typeof english }) {
  const last = latest(series?.points ?? []);
  const value = last && last.value !== null ? last.value : null;
  // Prefer the backend's canonical unit; the prop is the fallback so the card
  // can't silently lie if a unit string ever changes upstream.
  const unitFromSeries = series?.metric.canonical_unit ?? unit;
  return (
    <div className="mobility-stat">
      <span className="mobility-stat-label">{name}</span>
      <span className="mobility-stat-value big mono">{fmt(value, unitFromSeries, tr)}</span>
      <span className="mobility-stat-meta meta">
        {last ? readingDateLabel(last, basis, tr) : tr("no data yet")}
      </span>
    </div>
  );
}

export function MobilityCard({ tr = english, seriesByMetric, basis }: { seriesByMetric: Record<string, MetricSeries | null>; basis: AnalyticalTimeBasis } & { tr?: typeof english }) {
  const totalPoints = Object.values(seriesByMetric).reduce(
    (n, s) => n + (s?.points.filter((p) => p.value !== null).length ?? 0),
    0,
  );
  if (totalPoints === 0) {
    return (
      <article className="card">
        <h2>{tr("Walking")}</h2>
        <p className="empty">
          {tr("No walking data yet. Apple Watch Full Export and supported devices can stream speed, step length, asymmetry, and walking heart rate into this card.")}
        </p>
      </article>
    );
  }

  return (
    <article className="card">
      <h2>{tr("Walking")}</h2>
      <div className="mobility-stats">
        <Stat tr={tr} basis={basis} name="Walking HR" unit="bpm" series={seriesByMetric["vital.walking_heart_rate_average"] ?? null} />
        <Stat tr={tr} basis={basis} name="Speed" unit="m/s" series={seriesByMetric["mobility.walking_speed"] ?? null} />
        <Stat tr={tr} basis={basis} name="Step length" unit="cm" series={seriesByMetric["mobility.walking_step_length"] ?? null} />
        <Stat tr={tr} basis={basis} name="Asymmetry" unit="%" series={seriesByMetric["mobility.walking_asymmetry"] ?? null} />
      </div>
    </article>
  );
}
