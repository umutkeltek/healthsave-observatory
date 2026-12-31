import { english } from "../lib/pageText";
import { UTC_TIME_BASIS, type AnalyticalTimeBasis } from "../lib/analyticalTime";
import type { Finding } from "../lib/api";
import { findingGroups, type FindingGroup } from "../lib/findingGroups";
import { findingProofLine, groupFindingsForDisplay, userFindingTitle } from "../lib/findingPresentation";
import { FindingRows } from "./FindingRows";

const TYPE_LABELS: Record<string, string> = {
  anomaly: "Attention",
  trend: "Trend",
  correlation: "Relationship",
  summary: "Summary",
  recovery_score: "Recovery",
};

function EvidenceRow({ tr = english, group, basis }: { group: FindingGroup; basis: AnalyticalTimeBasis } & { tr?: typeof english }) {
  const { finding } = group;
  const kind = finding.finding_type ?? "finding";
  const label = TYPE_LABELS[kind] ?? kind;
  const data = finding.structured_data ?? {};
  const entries = Object.entries({ ...data, ...(data.context as object | undefined) }).filter(
    ([, value]) => typeof value !== "object",
  );

  return (
    <li className="evidence-item insight-item">
      <div className="evidence-head insight-head">
        <span className="type-badge">{tr.label(label)}</span>
        <span className="evidence-metric">{userFindingTitle(finding, tr)}</span>
      </div>
      <p className="evidence-sum insight-summary">{group.claim}</p>
      <div className="why">{tr("Why included:")} {findingProofLine(finding, tr)}</div>
      <FindingRows tr={tr} group={group} basis={basis} />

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

export function EvidenceCard({ tr = english,
  findings,
  basis = UTC_TIME_BASIS,
  compact = false,
  otherPerson = false,
  title = "What changed",
  subtitle = "Important signals first. Calculations stay available when you need proof.",
}: {
  findings: Finding[] | null;
  basis?: AnalyticalTimeBasis;
  compact?: boolean;
  // A participant is being viewed: findings are withheld, the server is fine.
  otherPerson?: boolean;
  // Overridable so the findings page can frame legacy (schema-v0, pre-card)
  // findings honestly as "Earlier findings" beneath the evidence cards.
  title?: string;
  subtitle?: string;
} & { tr?: typeof english }) {
  if (findings === null) {
    return (
      <article className="card evidence">
        <h2>{tr("Findings")}</h2>
        <p className="empty">{otherPerson
          ? tr("Switch to the primary person to view findings.")
          : tr("Backend unreachable. Start HealthSave Observatory and sync the app.")}</p>
      </article>
    );
  }

  if (findings.length === 0) {
    return (
      <article className="card evidence">
        <h2>{tr("Findings")}</h2>
        <p className="empty">{tr("No findings yet. Every check compares you with your own past, so it needs one to three weeks of data before it can say something.")}</p>
      </article>
    );
  }

  const cards = findingGroups(findings, basis, tr);
  const groups = groupFindingsForDisplay(cards.map((card) => card.finding)).filter((group) => group.findings.length > 0);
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
          {cards.length} {tr("finding")}{cards.length === 1 ? "" : "s"}
        </span>
      </div>

      <div className="finding-groups">
        {visibleGroups.map((group) => {
          const shown = group.findings.slice(0, maxPerGroup);
          const hidden = group.findings.length - shown.length;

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
                {shown.map((finding) => {
                  const card = cards.find((item) => item.finding === finding)!;
                  return <EvidenceRow tr={tr} key={card.key} group={card} basis={basis} />;
                })}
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
