import { english } from "../lib/pageText";
import Link from "next/link";
import type { Finding } from "../lib/api";
import {
  findingGroupId,
  userFindingSummary,
  userFindingTitle,
} from "../lib/findingPresentation";
import { formatAgo } from "../lib/format";
import { findingEvidenceHref, todayFindings } from "../lib/todayPresentation";

export function TodayFindings({ tr = english, findings }: { findings: Finding[] | null } & { tr?: typeof english }) {
  const selected = todayFindings(findings ?? []);
  return (
    <article className="card today-findings">
      <div className="today-section-heading">
        <h2>{tr("Worth a closer look")}</h2>
        <Link href="/findings">
          {tr("All findings")} <span aria-hidden>↗</span>
        </Link>
      </div>
      {selected.length > 0 ? (
        <ul className="today-finding-list">
          {selected.map((finding) => (
            <li key={finding.id}>
              <Link
                className="today-finding-link"
                href={findingEvidenceHref(finding.id)}
              >
                <span
                  className={`today-finding-mark finding-${findingGroupId(finding)}`}
                  aria-hidden
                />
                <div>
                  <h3>{userFindingTitle(finding, tr)}</h3>
                  <p>{userFindingSummary(finding, tr)}</p>
                  <span className="today-finding-time">
                    {finding.finding_type === "anomaly"
                      ? tr("Attention")
                      : finding.finding_type === "trend"
                        ? tr("Trend")
                        : finding.finding_type === "correlation"
                          ? tr("Relationship")
                          : tr("Finding")}{" "}
                    · {formatAgo(finding.created_at, tr)} {tr("· View evidence")}
                  </span>
                </div>
                <span className="today-finding-arrow" aria-hidden>
                  →
                </span>
              </Link>
            </li>
          ))}
        </ul>
      ) : (
        <p className="empty">
          {findings === null
            ? tr("Findings could not load. Try again shortly.")
            : tr("No new changes to highlight. Your readings will help build a clearer picture.")}
        </p>
      )}
    </article>
  );
}
