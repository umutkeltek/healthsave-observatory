import { english } from "../lib/pageText";
// Privacy made tangible: the egress posture rendered as a chain of custody -
// source → store → engine → local model → (blocked) cloud - instead of a prose
// "we respect your privacy" card. Each step is a link in a visible chain.

export type VaultStep = { label: string; meta: string; blocked?: boolean };

export function LocalVaultReceipt({ tr = english,
  steps,
  title = "Local Vault",
  seal = "No cloud egress",
  variant = "local",
  auditNote,
}: {
  steps: VaultStep[];
  title?: string;
  seal?: string;
  variant?: "local" | "egress" | "unknown";
  // Real chain-of-custody proof from /api/v2/receipts (e.g. the last
  // egress-relevant config event) - renders under the chain when available.
  auditNote?: string | null;
} & { tr?: typeof english }) {
  return (
    <article className={`card vault ${variant === "egress" ? "vault-egress" : variant === "unknown" ? "vault-unknown" : ""}`}>
      <div className="vault-head">
        <div className="card-title">{tr.label(title)}</div>
        <span className="vault-seal">{tr.label(seal)}</span>
      </div>
      <ul className="chain">
        {steps.map((step) => (
          <li key={step.label} className={`chain-step ${step.blocked ? "blocked" : ""}`}>
            <span className="chain-label">{tr.label(step.label)}</span>
            <span className="chain-meta">{tr.label(step.meta)}</span>
          </li>
        ))}
      </ul>
      {auditNote && <div className="vault-audit mono">{auditNote}</div>}
    </article>
  );
}
