import { english } from "../lib/pageText";
import { reliabilityFor } from "../lib/healthOpinion";
import type { ProvenanceRow } from "../lib/provenance";

function freshnessLabel(row: ProvenanceRow, tr = english): string {
  if (row.stale) return tr("Needs attention");
  if (row.freshness >= 0.9) return tr("Fresh");
  if (row.freshness >= 0.65) return tr("Recent");
  return tr("Aging");
}

export function ProvenanceTable({ tr = english, rows, demo }: { rows: ProvenanceRow[]; demo?: boolean } & { tr?: typeof english }) {
  if (rows.length === 0) {
    return (
      <article className="card prov-card-shell">
        <div className="prov-head">
          <h2>{tr("Active Streams")}</h2>
        </div>
        <p className="empty">{tr("No streams yet. Connect a source to see devices, sync age, and origin.")}</p>
      </article>
    );
  }

  return (
    <article className="card prov-card-shell">
      <div className="prov-head">
        <div>
          <h2>{tr("Active Streams")}</h2>
          <p className="card-subtitle">{tr("Human source names first. Raw stream tokens stay available in details.")}</p>
        </div>
        <span className="chip mono">
          {rows.length} {rows.length === 1 ? tr("connection") : tr("connections")}
        </span>
      </div>

      <div className="prov-card-list">
        {rows.map((row) => {
          const pct = Math.round(row.freshness * 100);
          const reliability = reliabilityFor(row.sourceName);

          return (
            <section key={row.streamId} className={`prov-source-card ${row.stale ? "is-stale" : ""}`}>
              <div className="prov-source-main">
                <h3 title={tr.label(reliability.note)}>{tr.label(row.sourceName)}</h3>
                <p>
                  {row.hardware} {tr("via")} {tr.label(row.origin)}
                </p>
              </div>

              <div className="prov-source-sync">
                <span>{tr("Last sync")}</span>
                <strong className={row.stale ? "stale" : ""}>{row.lastSync}</strong>
                <em>{tr.label(freshnessLabel(row, tr))}</em>
              </div>

              <div className="prov-source-meter" aria-label={tr("freshness {0} percent", pct)}>
                <span style={{ width: `${pct}%` }} />
              </div>

              <details className="prov-technical">
                <summary>{tr("Stream details")}</summary>
                <dl>
                  <div>
                    <dt>{tr("Stream token")}</dt>
                    <dd>
                      <code>{row.shortId}</code>
                    </dd>
                  </div>
                  <div>
                    <dt>{tr("Full ID")}</dt>
                    <dd>
                      <code>{row.streamId}</code>
                    </dd>
                  </div>
                  <div>
                    <dt>{tr("Reliability")}</dt>
                    <dd>{tr.label(reliability.note)}</dd>
                  </div>
                </dl>
              </details>
            </section>
          );
        })}
      </div>

      {demo && <p className="prov-demo-note">{tr("Showing demo provenance. Connect a source to see your own streams.")}</p>}
    </article>
  );
}
