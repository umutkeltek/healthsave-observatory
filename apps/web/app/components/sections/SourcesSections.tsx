import { english } from "../../lib/pageText";
import { getPageText } from "../../lib/i18n.server";
// Sources page section - provenance table, divergence log, and coverage share
// the same identity reads, so they stream behind one boundary. An UNREACHABLE
// backend says so: demo provenance never stands in for the person's own
// sources outside /demo.

import { CoverageCard } from "../CoverageCard";
import { DivergenceLog } from "../DivergenceLog";
import { ProvenanceTable } from "../ProvenanceTable";
import { buildCoverage, buildProvenanceRows } from "../../lib/provenance";
import { safeSources, safeStreams } from "../../lib/load";

function VaultNote({ tr = english }: { tr?: typeof english } = {}) {
  return (
    <article className="card vault-note">
      <h2>{tr("Local Vault")}</h2>
      <p className="empty">
        {tr("Raw telemetry is stored on this host. Egress to external analysis requires explicit opt-in and passes automated redaction first.")}
      </p>
    </article>
  );
}

export async function ProvenanceSection() {
  const tr = await getPageText();
  const [streams, sources] = await Promise.all([safeStreams(), safeSources()]);

  if (streams === null) {
    return (
      <>
        <div className="today-grid prov-grid">
          <div className="col-8 prov-main">
            <article className="card">
              <p className="empty">
                {tr("The Observatory API did not answer, so sources and their freshness cannot be shown right now.")}
              </p>
            </article>
          </div>
          <div className="col-4 prov-aside">
            <VaultNote tr={tr} />
          </div>
        </div>
        <footer className="foot">{tr("provenance unavailable · nothing left this host")}</footer>
      </>
    );
  }

  const rows = buildProvenanceRows(streams, sources ?? [], tr);
  const coverage = buildCoverage(rows);

  return (
    <>
      <div className="today-grid prov-grid">
        <div className="col-8 prov-main">
          <ProvenanceTable tr={tr} rows={rows} />
          <div className="section-label">{tr("Divergence Logs")}</div>
          <DivergenceLog tr={tr} divergences={[]} live />
        </div>

        <div className="col-4 prov-aside">
          <CoverageCard tr={tr} {...coverage} />
          <VaultNote tr={tr} />
        </div>
      </div>

      <footer className="foot">
        {tr("{0} stream{1} · provenance from the v2 identity registry · nothing left this host", coverage.total, coverage.total === 1 ? "" : "s")}
      </footer>
    </>
  );
}
