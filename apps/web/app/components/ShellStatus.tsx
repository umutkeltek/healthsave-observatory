import { getPageText } from "../lib/i18n.server";
import { english } from "../lib/pageText";
// Async server components for the chrome's posture/sync status. The layout
// streams these inside Suspense so the shell paints immediately instead of
// waiting on the privacy + readiness reads (the old first-byte waterfall).
// Fallbacks (shown while loading) assert only what we can't get wrong
// ("on-host", no sync claim). A privacy read that failed is "posture unknown"
// (postureChip), not the loading fallback.

import { agoLabel, messagesLeave, postureChip, safePrivacy, safeReadiness } from "../lib/load";

async function loadStatus() {
  const tr = await getPageText();
  const [privacy, readiness, messages] = await Promise.all([safePrivacy(), safeReadiness(), messagesLeave()]);
  return {
    posture: postureChip(privacy, tr, messages),
    synced: agoLabel(readiness?.last_ingested_at ?? readiness?.last_observation_at ?? null, tr),
  };
}

export async function SidebarStatus() {
  const tr = await getPageText();
  const { posture, synced } = await loadStatus();
  return (
    <>
      <div className="status-line">
        <span className={`status-dot ${posture.ok ? "" : "warn"}`} />
        {posture.text}
      </div>
      <div className="status-sub">{tr("synced")} {synced}</div>
    </>
  );
}

export function SidebarStatusFallback({ tr = english }: { tr?: typeof english } = {}) {
  return (
    <>
      <div className="status-line">
        <span className="status-dot" />
        {tr("on-host")}
      </div>
      <div className="status-sub">{tr("synced …")}</div>
    </>
  );
}

export async function TopbarStatus() {
  const tr = await getPageText();
  const { posture, synced } = await loadStatus();
  return (
    <>
      <span className="pill mono">{posture.text}</span>
      <span className="pill mono">{tr("synced")} {synced}</span>
    </>
  );
}

export function TopbarStatusFallback({ tr = english }: { tr?: typeof english } = {}) {
  return (
    <>
      <span className="pill mono">{tr("on-host")}</span>
      <span className="pill mono">{tr("synced …")}</span>
    </>
  );
}
