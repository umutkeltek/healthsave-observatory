"use client";
import { usePageText } from "../I18nProvider";

import { type AnalyticalTimeBasis, localDate } from "../../lib/analyticalTime";
import type { IntelligenceView } from "../../lib/api";
import type { IntelligenceForm } from "./useIntelligenceForm";

// Cloud egress consent - deliberately separate from saving a provider:
// entering a key is configuration, this card is the explicit opt-in.
export function ConsentPanel({ form, view, basis }: { form: IntelligenceForm; view: IntelligenceView; basis: AnalyticalTimeBasis }) {
  const tr = usePageText();
  const granted = view.consent.granted;
  return (
    <section className="intel-card intel-consent">
      <h3 className="intel-h">{tr("Cloud egress consent")}</h3>
      {granted ? (
        <>
          <div className="consent-state ok">
            {tr("✓ Granted")}{view.consent.at ? tr(" on {0}", localDate(view.consent.at, basis, tr)) : ""}{tr(". Redacted findings may be sent to your cloud provider.")}
          </div>
          <button
            type="button"
            className="btn btn-ghost"
            disabled={form.pending}
            onClick={() => form.toggleConsent(false)}
          >
            {tr("Revoke consent")}
          </button>
        </>
      ) : (
        <>
          <p className="intel-sub">
            {tr("Entering a key isn’t consent. Cloud mode is configured but")}{" "}
            <strong>{tr("nothing is sent")}</strong> {tr("until you explicitly opt in here.")}
          </p>
          <label className="field field-check">
            <input
              type="checkbox"
              checked={form.consentChecked}
              onChange={(e) => form.setConsentChecked(e.target.checked)}
            />
            <span>
              {tr("I understand that redacted, derived findings will be sent to my chosen cloud provider. Raw health records never leave.")}
            </span>
          </label>
          <button
            type="button"
            className="btn"
            disabled={form.pending || !form.consentChecked}
            onClick={() => form.toggleConsent(true)}
          >
            {tr("Grant consent")}
          </button>
        </>
      )}
    </section>
  );
}
