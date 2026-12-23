import { english } from "../lib/pageText";
import type { EgressClass, Privacy } from "../lib/api";
import { isNarratorOff, isNarratorQuiet } from "../lib/narrator";

const CLASS_LABELS: Record<string, string> = {
  raw_observations: "Raw observations",
  findings: "Derived findings",
  aggregates: "Aggregates",
  evidence: "Evidence snippets",
  prompt: "Narrator prompt",
};

const CLASS_COPY: Record<string, string> = {
  raw_observations: "Reading-level health records.",
  findings: "Statistical conclusions already computed on this host.",
  aggregates: "Rollups and summaries, not individual readings.",
  evidence: "Small proof lines attached to findings.",
  prompt: "The redacted package assembled for narration.",
};

const ORDER = ["raw_observations", "findings", "aggregates", "evidence", "prompt"];

function label(payloadClass: string): string {
  return CLASS_LABELS[payloadClass] ?? payloadClass.replace(/_/g, " ");
}

function description(payloadClass: string, tr = english): string {
  return CLASS_COPY[payloadClass] ?? tr("Classified by the Observatory egress policy.");
}

function normalizeRows(privacy: Privacy, tr = english): EgressClass[] {
  const byClass = new Map<string, EgressClass>();
  for (const row of privacy.egress) byClass.set(row.payload_class, row);

  byClass.set("raw_observations", {
    payload_class: "raw_observations",
    allowed: false,
    leaves_host: Boolean(privacy.raw_observations_leave_host),
    reason: tr("Raw observations are categorically blocked from cloud egress."),
  });

  return [
    ...ORDER.filter((key) => byClass.has(key)).map((key) => byClass.get(key)!),
    ...[...byClass.values()].filter((row) => !ORDER.includes(row.payload_class)),
  ];
}

function rowStatus(row: EgressClass, privacy: Privacy, tr = english): { label: string; tone: string } {
  if (row.leaves_host) return { label: tr("Leaves to {0}", privacy.provider), tone: "leaves" };
  if (row.allowed && privacy.is_local) return { label: tr("Allowed locally"), tone: "onhost" };
  if (row.allowed) return { label: tr("Eligible, blocked now"), tone: "blocked" };
  return { label: tr("Blocked"), tone: "blocked" };
}

function policyReason(row: EgressClass, privacy: Privacy, tr = english): string {
  if (row.payload_class === "raw_observations") {
    return tr("Raw readings are never eligible for cloud narration.");
  }
  if (row.leaves_host && row.payload_class === "prompt") {
    return privacy.cloud_prompt_redaction === false
      ? tr("Built from derived findings after consent. Prompt redaction is off.")
      : tr("Built from redacted derived findings after consent.");
  }
  if (row.leaves_host) {
    return tr("Allowed because cloud narration is active and consented.");
  }
  if (row.allowed && privacy.is_local) {
    return tr("Allowed only inside the local route.");
  }
  if (row.allowed) {
    return tr("Eligible by class, but no bytes leave while cloud egress is off.");
  }
  return tr("Denied by the default-deny egress policy.");
}

function postureTitle(privacy: Privacy, tr = english, messages: boolean | null = false): string {
  if (isNarratorQuiet(privacy)) return messages === false ? tr("On-host only") : tr("Only your messages leave");
  if (privacy.is_local) return tr("Local narration");
  if (privacy.cloud_active) return tr("Cloud narration active");
  return tr("Cloud provider configured, egress off");
}

// messages: whether the messages the person asked for go out as well. Null: not
// known, and then no sentence here says that nothing leaves.
export function PrivacyCard({ tr = english, privacy, messages = false }: { privacy: Privacy | null; messages?: boolean | null } & { tr?: typeof english }) {
  if (privacy === null) {
    return (
      <article className="card privacy">
        <h2>{tr("What Leaves This Host")}</h2>
        <p className="empty">{tr("Backend unreachable. Start HealthSave Observatory to see egress posture.")}</p>
      </article>
    );
  }

  const narratorOff = isNarratorQuiet(privacy);
  const local = narratorOff || privacy.is_local || !privacy.cloud_active;
  const rows = normalizeRows(privacy, tr);
  const leaving = rows.filter((row) => row.leaves_host).map((row) => tr.label(label(row.payload_class)));
  if (messages) leaving.push(tr("Findings, in your messages"));
  const redaction = privacy.cloud_prompt_redaction ?? true;
  const detail = narratorOff
    ? isNarratorOff(privacy.provider)
      ? tr("No narrator is configured. Findings are computed locally and no prompt is assembled.")
      : tr("AI briefs are off. Findings are computed locally and no prompt is assembled.")
    : privacy.is_local
      ? messages === false
        ? tr("Narration runs locally through {0}. No health data leaves this host.", privacy.provider)
        : tr("Narration runs locally through {0}. Only the messages you asked for leave this host.", privacy.provider)
      : privacy.cloud_active
        ? tr("Only policy-approved, derived classes leave for {0}. Raw observations remain blocked.", privacy.provider)
        : messages === false
          ? tr("{0} is configured, but cloud egress is off. Nothing currently leaves this host.", privacy.provider)
          : tr("{0} is configured, but cloud egress is off. Only the messages you asked for leave this host.", privacy.provider);

  return (
    <article className="card privacy">
      <div className="card-head split">
        <div>
          <h2>{tr("What Leaves This Host")}</h2>
          <p className="card-subtitle">{detail}</p>
        </div>
        <span className={`badge ${local ? "ready" : "waiting"}`}>
          {postureTitle(privacy, tr, messages)}
        </span>
      </div>

      <div className="privacy-kpis">
        <div>
          <span>{tr("Raw observations")}</span>
          <strong>{tr("Blocked")}</strong>
        </div>
        <div>
          <span>{tr("Current destination")}</span>
          <strong>{narratorOff ? tr("none") : privacy.provider}</strong>
        </div>
        <div>
          <span>{tr("Cloud egress")}</span>
          <strong>{tr.label(privacy.cloud_active ? "active" : "off")}</strong>
        </div>
        <div>
          <span>{tr("Prompt redaction")}</span>
          <strong>{tr.label(redaction ? "on" : "off")}</strong>
        </div>
      </div>

      <div className="policy-list" aria-label={tr("Egress policy by payload class")}>
        {rows.map((row) => {
          const status = rowStatus(row, privacy, tr);
          return (
            <div className="policy-row" key={row.payload_class}>
              <div>
                <strong>{tr.label(label(row.payload_class))}</strong>
                <span>{tr.label(description(row.payload_class, tr))}</span>
              </div>
              <span className={`policy-status ${status.tone}`}>{tr.label(status.label)}</span>
              <p>{policyReason(row, privacy, tr)}</p>
            </div>
          );
        })}
      </div>

      <div className="chips privacy-leaving" aria-label={tr("Classes leaving host now")}>
        {leaving.length > 0 ? (
          leaving.map((name) => <span className="chip" key={name}>{name}</span>)
        ) : (
          <span className="chip">{tr("No classes leave this host now")}</span>
        )}
      </div>

      <div className="assurance">{tr("Raw observations never leave host.")}</div>
    </article>
  );
}
