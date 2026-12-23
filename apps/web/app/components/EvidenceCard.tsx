import { english } from "../lib/pageText";
import { type AnalyticalTimeBasis, localDate, UTC_TIME_BASIS } from "../lib/analyticalTime";
import type { Finding } from "../lib/api";
import {
  displayItemsForFindings,
  findingProofLine,
  groupFindingsForDisplay,
  type FindingDisplayItem,
  userFindingSummary,
  userFindingTitle,
} from "../lib/findingPresentation";

const TYPE_LABELS: Record<string, string> = {
  anomaly: "Attention",
  trend: "Trend",
  correlation: "Relationship",
  summary: "Summary",
  recovery_score: "Recovery",
};

function EvidenceRow({ tr = english, finding }: { finding: Finding } & { tr?: typeof english }) {
  const kind = finding.finding_type ?? "finding";
  const label = TYPE_LABELS[kind] ?? kind;
  const entries = Object.entries(finding.structured_data ?? {});

  return (
    <li className="evidence-item insight-item">
      <div className="evidence-head insight-head">
        <span className="type-badge">{tr.label(label)}</span>
        <span className="evidence-metric">{userFindingTitle(finding, tr)}</span>
      </div>
      <p className="evidence-sum insight-summary">{userFindingSummary(finding, tr)}</p>
      <div className="why">{tr("Why included:")} {findingProofLine(finding, tr)}</div>

      {entries.length > 0 && (
        <details className="calc">
          <summary>{tr("Show calculation")}</summary>
          <dl className="calc-grid">
            {entries.map(([key, value]) => (
              <div className="calc-row" key={key}>
                <dt>{tr.label(key)}</dt>
                <dd>{typeof value === "number" ? tr.number(value) : tr.label(String(value))}</dd>
              </div>
            ))}
          </dl>
        </details>
      )}
    </li>
  );
}

function EvidenceCluster({ tr = english, item, basis }: { item: Extract<FindingDisplayItem, { kind: "cluster" }>; basis: AnalyticalTimeBasis } & { tr?: typeof english }) {
  return (
    <li className="evidence-item insight-item evidence-cluster">
      <div className="evidence-head insight-head">
        <span className="type-badge">{tr("Summary")}</span>
        <span className="evidence-metric">{item.title}</span>
        <span className="count-pill">{item.count}</span>
      </div>
      <p className="evidence-sum insight-summary">{item.summary}</p>
      <div className="why">{tr("Why included:")} {item.proof}</div>
      <details className="calc">
        <summary>{tr("Show individual checks")}</summary>
        <ol className="cluster-list">
          {item.findings.map((finding) => (
            <li key={finding.id}>
              <span>{userFindingSummary(finding, tr)}</span>
              {finding.created_at && <span>{localDate(finding.created_at, basis, tr, {})}</span>}
            </li>
          ))}
        </ol>
      </details>
    </li>
  );
}

function EvidenceItem({ tr = english, item, basis }: { item: FindingDisplayItem; basis: AnalyticalTimeBasis } & { tr?: typeof english }) {
  if (item.kind === "cluster") return <EvidenceCluster tr={tr} item={item} basis={basis} />;
  return <EvidenceRow tr={tr} finding={item.finding} />;
}

export function EvidenceCard({ tr = english,
  findings,
  compact = false,
  basis = UTC_TIME_BASIS,
  title = "What changed",
  subtitle = "Important signals first. Calculations stay available when you need proof.",
}: {
  findings: Finding[] | null;
  compact?: boolean;
  basis?: AnalyticalTimeBasis;
  // Overridable so the findings page can frame legacy (schema-v0, pre-card)
  // findings honestly as "Earlier findings" beneath the evidence cards.
  title?: string;
  subtitle?: string;
} & { tr?: typeof english }) {
  if (findings === null) {
    return (
      <article className="card evidence">
        <h2>{tr("Findings")}</h2>
        <p className="empty">{tr("Backend unreachable. Start HealthSave Observatory and sync the app.")}</p>
      </article>
    );
  }

  if (findings.length === 0) {
    return (
      <article className="card evidence">
        <h2>{tr("Findings")}</h2>
        <p className="empty">{tr("No findings yet. Trends, anomalies, and recovery context appear after baselines build.")}</p>
      </article>
    );
  }

  const groups = groupFindingsForDisplay(findings).filter((group) => group.findings.length > 0);
  const visibleGroups = compact ? groups.slice(0, 3) : groups;
  const maxPerGroup = compact ? 2 : 6;

  return (
    <article className="card evidence">
      <div className="card-head split">
        <div>
          <h2>{tr.label(title)}</h2>
          <p className="card-subtitle">{tr.label(subtitle)}</p>
        </div>
        <span className="meta">
          {findings.length} {tr("finding")}{findings.length === 1 ? "" : "s"}
        </span>
      </div>

      <div className="finding-groups">
        {visibleGroups.map((group) => {
          const items = displayItemsForFindings(group.findings, tr);
          const shown = items.slice(0, maxPerGroup);
          const shownCount = shown.reduce((total, item) => total + item.count, 0);
          const hidden = group.findings.length - shownCount;

          return (
            <section className={`finding-group finding-group-${group.id}`} key={group.id}>
              <div className="finding-group-head">
                <div>
                  <h3>{tr.label(group.title)}</h3>
                  <p>{tr.label(group.description)}</p>
                </div>
                <span className="count-pill">{group.findings.length}</span>
              </div>
              <ul className="evidence-list">
                {shown.map((item) => (
                  <EvidenceItem tr={tr} key={item.key} item={item} basis={basis} />
                ))}
              </ul>
              {hidden > 0 && <div className="meta">+ {hidden} {tr("more findings in this group")}</div>}
            </section>
          );
        })}
      </div>

      <div className="meta">{tr("Computed locally from your Observatory data.")}</div>
    </article>
  );
}
