import { english } from "../lib/pageText";
import type { MetricReadiness, Readiness } from "../lib/api";
import { isOldReading } from "../lib/dataAge";
import { formatAgo } from "../lib/format";
import { friendlyName } from "../lib/provenance";
import { OldDataNote, PairingButton } from "./OldDataNote";

// Human-meaningful labels for the per-metric gates the backend grades.
const GATE_LABELS: Record<string, string> = {
  anomaly_detection: "Anomalies",
  trend_analysis: "Trends",
};

function GateBadge({ tr = english, label, verdict }: { label: string; verdict: MetricReadiness["analyzable"][string] } & { tr?: typeof english }) {
  if (verdict.is_sufficient) {
    return <span className="badge ready">{label} ✓</span>;
  }
  const more =
    verdict.days_until_sufficient != null ? `${verdict.days_until_sufficient}d` : tr("more data");
  return <span className="badge waiting">{`${label} · ${more}`}</span>;
}

// Compact trend line for a readiness row - drawn from the metric's recent
// series when available, so the table shows shape, not just counts.
function MiniSparkline({ values }: { values: number[] }) {
  if (values.length < 2) return null;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const w = 88;
  const h = 26;
  const step = w / (values.length - 1);
  const d = values
    .map(
      (v, i) =>
        `${i === 0 ? "M" : "L"} ${(i * step).toFixed(1)} ${(h - ((v - min) / span) * h).toFixed(1)}`,
    )
    .join(" ");
  return (
    <svg
      className="metric-spark"
      viewBox={`0 0 ${w} ${h}`}
      preserveAspectRatio="none"
      aria-hidden
    >
      <path d={d} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

function MetricRow({ tr = english, metric, values }: { metric: MetricReadiness; values?: number[] } & { tr?: typeof english }) {
  return (
    <li className="metric-row">
      <div className="metric-id">
        <span className="metric-name">{tr.label(metric.display_name)}</span>
        <span className="metric-cov">
          {metric.observation_count.toLocaleString(tr.locale)} {tr("readings ·")} {metric.days_with_data} {tr("days")}
        </span>
      </div>
      {values && values.length >= 2 && <MiniSparkline values={values} />}
      <div className="badges">
        {Object.entries(GATE_LABELS).map(([key, label]) => {
          const verdict = metric.analyzable[key];
          return verdict ? <GateBadge tr={tr} key={key} label={tr.label(label)} verdict={verdict} /> : null;
        })}
      </div>
    </li>
  );
}

export function ReadinessCard({ tr = english,
  readiness,
  sparklines,
  compact = false,
  canPair,
}: {
  readiness: Readiness | null;
  sparklines?: Record<string, number[]>;
  compact?: boolean;
  canPair: boolean;
} & { tr?: typeof english }) {
  if (!readiness) {
    return (
      <article className="card readiness">
        <h2>{tr("Data Readiness")}</h2>
        <p className="empty">{tr("Backend unreachable. Start HealthSave Observatory and sync from the app.")}</p>
      </article>
    );
  }

  if (readiness.metrics.length === 0) {
    return (
      <article className="card readiness">
        <h2>{tr("Data Readiness")}</h2>
        <p className="empty">{tr("No data yet.")}</p>
        <p className="rel-sub">
          {canPair
            ? tr("Use the QR code or link to send the last 7 days from HealthSave for free.")
            : tr("Turn on web sign-in in Settings to see the pairing code, or run healthsave pair on the server. HealthSave then sends the last 7 days for free.")}{" "}
          {tr("Pro adds automatic sync and your full history.")}
        </p>
        <PairingButton tr={tr} canPair={canPair} />
      </article>
    );
  }

  const stale = isOldReading(readiness.last_observation_at);
  const visibleLimit = compact ? 5 : 14;
  const visibleMetrics = readiness.metrics.slice(0, visibleLimit);
  const hiddenCount = readiness.metrics.length - visibleMetrics.length;

  return (
    <article className={`card readiness ${compact ? "readiness-compact" : ""}`}>
      <h2>{compact ? tr("Data Health") : tr("Data Readiness")}</h2>

      <div className="readiness-head">
        <div className="big">
          {readiness.summary.metrics_with_data}
          <span className="unit">{tr("metrics with data")}</span>
        </div>
        <div className={`freshness ${stale ? "down" : "up"}`}>
          {stale ? "▼" : "▲"} {tr("last reading")} {formatAgo(readiness.last_observation_at, tr)}
        </div>
      </div>

      {stale && <OldDataNote tr={tr} sources={readiness.sources} canPair={canPair} />}

      {readiness.sources.length > 0 && (
        <div className="chips">
          {readiness.sources.map((source) => (
            <span className="chip" key={source.source_plugin_id ?? "unknown"}>
              {source.source_plugin_id ? friendlyName(source.source_plugin_id) : tr("unknown")} · {source.observation_count.toLocaleString(tr.locale)}
            </span>
          ))}
        </div>
      )}

      <ul className="metric-rows">
        {visibleMetrics.map((metric) => (
          <MetricRow tr={tr}
            key={metric.metric_id}
            metric={metric}
            values={sparklines?.[metric.metric_id]}
          />
        ))}
      </ul>

      <div className="meta">
        {compact
          ? tr("{0} important metrics shown", visibleMetrics.length)
          : tr("{0} metrics · ✓ = ready to analyze now", readiness.metrics.length)}
        {hiddenCount > 0 && !compact ? tr(" · {0} more in Observatory mode", hiddenCount) : ""}
        {compact ? (
          <>
            {" · "}
            <a href="/data">{tr("Review all metrics")}</a>
          </>
        ) : null}
      </div>
    </article>
  );
}
