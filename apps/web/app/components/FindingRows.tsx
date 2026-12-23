import Link from "next/link";

import type { AnalyticalTimeBasis } from "../lib/analyticalTime";
import { otherLine, type FindingGroup } from "../lib/findingGroups";
import { english } from "../lib/pageText";
import { findingEvidenceHref } from "../lib/todayPresentation";

// The stored rows one card stands for, each still open to its own page.
export function FindingRows({ tr = english, group, basis }: { group: FindingGroup; basis: AnalyticalTimeBasis } & { tr?: typeof english }) {
  if (group.others.length === 0) return null;
  return (
    <details className="fc-drill">
      <summary>
        {group.kind === "event"
          ? tr("All {0} readings", group.others.length)
          : tr("Earlier results ({0})", group.others.length)}
      </summary>
      <ul className="fc-rows">
        {group.others.map((finding) => (
          <li key={finding.id}>
            <Link href={findingEvidenceHref(finding.id)}>{otherLine(finding, basis, tr)}</Link>
          </li>
        ))}
      </ul>
    </details>
  );
}
