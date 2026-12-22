import { english } from "../lib/pageText";
import type { SourceCount } from "../lib/analytics";

// Where the visible readings came from - count per source over the current
// filter/range, computed by analytics.distribution(). A provenance-at-a-glance
// strip; the /sources page carries the full chain of custody.
export function SourceDistribution({ tr = english,
  dist,
  sourceLabels,
}: {
  dist: SourceCount[];
  sourceLabels: Record<string, string>;
} & { tr?: typeof english }) {
  if (dist.length === 0) return null;
  const total = dist.reduce((sum, d) => sum + d.count, 0);
  return (
    <div className="source-dist" aria-label={tr("Readings by source")}>
      {dist.map((d) => {
        const pct = total ? Math.round((d.count / total) * 100) : 0;
        return (
          <span className="source-chip" key={d.source_id} title={tr("{0} readings", d.count)}>
            <span className="source-chip-name">{sourceLabels[d.source_id] ?? d.source_id}</span>
            <span className="source-chip-count">
              {d.count.toLocaleString(tr.locale)} · {pct}%
            </span>
          </span>
        );
      })}
    </div>
  );
}
