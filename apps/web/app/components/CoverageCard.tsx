import { english } from "../lib/pageText";
import { coverageVerdict, reliabilityFor } from "../lib/healthOpinion";
import type { Coverage } from "../lib/provenance";

function sourceHint(best: string, tr = english): string {
  if (best === "raw signals") return tr("kept as source evidence");
  return tr("best for {0}", best);
}

export function CoverageCard({ tr = english, headline, domains }: Coverage & { tr?: typeof english }) {
  const verdict = coverageVerdict(domains, tr);

  if (domains.length === 0) {
    return (
      <article className="card coverage">
        <div className="cov-top">
          <h2>{tr("Coverage")}</h2>
          <span className={`cov-state ${verdict.state}`}>{tr.label(verdict.label)}</span>
        </div>
        <p className="empty">{verdict.line}</p>
      </article>
    );
  }

  return (
    <article className="card coverage">
      <div className="cov-top">
        <h2>{tr("Coverage")}</h2>
        <span className={`cov-state ${verdict.state}`}>{tr.label(verdict.label)}</span>
      </div>
      <div className="cov-headline">
        <span className="cov-num">
          {headline}
          <span className="cov-pct">%</span>
        </span>
        <span className="cov-sub">{tr("mean device freshness")}</span>
      </div>
      <p className="cov-verdict">{verdict.line}</p>
      <ul className="cov-list">
        {domains.map((d) => {
          const rel = reliabilityFor(d.label);
          return (
            <li className="cov-row" key={d.id}>
              <span className="cov-label" title={tr.label(rel.note)}>
                <span className="cov-name">
                  <span className={`cov-conf ${rel.confidence}`} aria-label={tr("{0} confidence", tr.label(rel.confidence))} />
                  {tr.label(d.label)}
                </span>
                <span className="cov-rel">
                  {tr("{0} confidence", tr.label(rel.confidence))} — {sourceHint(tr.label(rel.best), tr)}
                </span>
              </span>
              <span className="cov-track" aria-label={tr("{0} percent fresh", d.pct)}>
                <span className={`cov-fill ${d.tone === "warn" ? "warn" : "ok"}`} style={{ width: `${d.pct}%` }} />
              </span>
              <span className="cov-val">{d.pct}%</span>
            </li>
          );
        })}
      </ul>
    </article>
  );
}
