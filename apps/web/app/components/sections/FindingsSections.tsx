import { getPageText } from "../../lib/i18n.server";
// Findings page sections - the weekly brief and the evidence list stream
// independently (both reads are cache()-deduped with the layout chrome).

import Link from "next/link";
import { EvidenceCard } from "../EvidenceCard";
import { FindingCard, PROOF_RANGE } from "../FindingCard";
import { WeeklyBriefCard } from "../WeeklyBriefCard";
import { UTC_TIME_BASIS } from "../../lib/analyticalTime";
import { checksLine } from "../../lib/checks";
import { catalogMetricId, findingGroups, warningsFirst } from "../../lib/findingGroups";
import { cardMetricIsPlottable } from "../../lib/findingPresentation";
import { safeAnalyticalTime, safeFindings, safeLatest, safePrivacy, safeSeries, safeSeriesMany } from "../../lib/load";
import { narratorState } from "../../lib/narrator";

export async function BriefSection() {
  const tr = await getPageText();
  const [latest, privacy] = await Promise.all([safeLatest(), safePrivacy()]);
  // Link "evidence" to the finding cards below (same page anchor).
  return (
    <section className="lead">
      <WeeklyBriefCard
        tr={tr}
        latest={latest}
        narratorOff={narratorState(privacy) === "off"}
        evidenceHref="#evidence"
      />
      {latest && <p className="findings-sub">{checksLine(latest.checks, tr)}</p>}
    </section>
  );
}

export async function FindingsEvidenceSection({
  selectedId,
}: { selectedId?: string } = {}) {
  const tr = await getPageText();
  const [findings, analyticalTime] = await Promise.all([safeFindings(), safeAnalyticalTime()]);
  const basis = analyticalTime ?? UTC_TIME_BASIS;

  if (findings === null) {
    return (
      <section className="lead">
        <EvidenceCard tr={tr} findings={null} />
      </section>
    );
  }

  if (selectedId) {
    const selected = /^\d+$/.test(selectedId)
      ? findings.find((finding) => String(finding.id) === selectedId)
      : undefined;
    // The row a card stands for opens as that card; any other row as itself.
    const group =
      selected &&
      (findingGroups(findings, basis, tr).find((item) => item.finding === selected) ??
        findingGroups([selected], basis, tr)[0]);
    const metric = selected?.card?.metric;
    const series =
      metric && cardMetricIsPlottable(metric)
        ? await safeSeries(catalogMetricId(metric), PROOF_RANGE)
        : null;
    return (
      <section className="lead selected-finding" id="selected-finding">
        <div className="today-section-heading">
          <h2>{tr("Selected finding")}</h2>
          <Link href="/findings">
            {tr("All findings")} <span aria-hidden>→</span>
          </Link>
        </div>
        {selected && group ? (
          selected.card ? (
            <FindingCard tr={tr} group={group} basis={basis} series={series} numbersOpen />
          ) : (
            <EvidenceCard tr={tr}
              findings={[selected]}
              basis={basis}
              title={tr("Finding evidence")}
              subtitle={tr("The recorded finding and its calculation.")}
            />
          )
        ) : (
          <article className="card">
            <h3>{tr("This finding is no longer in the current list")}</h3>
            <p>{tr("Open all findings to see the latest evidence.")}</p>
          </article>
        )}
      </section>
    );
  }

  // Versioning story stays VISIBLE-honest: findings that carry a computed card
  // (schema_version 1) render as the ONE card grammar, this week's
  // warnings first, then newest first; legacy findings (card=null, schema_version 0)
  // keep their prior rendering, framed as "Earlier findings".
  const carded = warningsFirst(findingGroups(findings.filter((finding) => finding.card), basis, tr));
  const legacy = findings.filter((finding) => !finding.card);

  if (carded.length === 0) {
    return (
      <section className="lead" id="evidence">
        <EvidenceCard tr={tr} findings={legacy} basis={basis} />
      </section>
    );
  }

  // One /api/v2/series batch for every DISTINCT plottable proof metric, resolved
  // ONCE here — instead of each FindingCard firing its own uncached safeSeries
  // (an N+1 storm, and worse when a metric repeats across cards; the findings
  // API returns up to 200). safeSeriesMany is cache()-deduped and NUL-keyed.
  const proofMetrics = [
    ...new Set(
      carded
        .map(({ finding }) => catalogMetricId(finding.card?.metric ?? ""))
        .filter((metric) => cardMetricIsPlottable(metric)),
    ),
  ];
  const seriesByMetric = await safeSeriesMany(proofMetrics, PROOF_RANGE);

  return (
    <section className="lead" id="evidence">
      <header className="findings-head">
        <h2>{tr("Evidence")}</h2>
        <p className="findings-sub">
          {tr("Each finding, computed from your own data — the claim, its proof against your baseline, and the numbers behind it.")}
        </p>
      </header>
      <div className="finding-cards">
        {carded.map((group) => (
          <FindingCard tr={tr}
            key={group.key}
            group={group}
            basis={basis}
            series={seriesByMetric.get(catalogMetricId(group.finding.card?.metric ?? "")) ?? null}
          />
        ))}
      </div>
      {legacy.length > 0 && (
        <EvidenceCard tr={tr}
          findings={legacy}
          basis={basis}
          title={tr("Earlier findings")}
          subtitle={tr("Recorded before evidence cards existed — kept exactly as computed (schema v0).")}
        />
      )}
    </section>
  );
}
