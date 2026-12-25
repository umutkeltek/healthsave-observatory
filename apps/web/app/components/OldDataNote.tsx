import type { Readiness } from "../lib/api";
import { english } from "../lib/pageText";

// The tag tells the pricing page's own logs which place a visit came from.
// Nothing loads from that site; rel="noreferrer" keeps this server's address out.
export const PRO_URL = "https://healthsave.app/pricing/?utm_source=observatory_quiet";

type Tr = { tr?: typeof english };

function sendsFromPhone(sources: Readiness["sources"]): boolean {
  return sources.length === 0 || sources.some((s) => !s.source_plugin_id || /apple|healthkit/i.test(s.source_plugin_id));
}

// Without web sign-in /settings/pair refuses to show the code, so the button
// leads to where sign-in is turned on.
export function PairingButton({ tr = english, canPair }: { canPair: boolean } & Tr) {
  return (
    <a className="btn btn-ghost old-data-action" href={canPair ? "/settings/pair" : "/settings"}>
      {canPair ? tr("Show pairing code") : tr("Open Settings")}
    </a>
  );
}

// The server cannot know who has Pro, so both cases are always shown.
export function OldDataNote({ tr = english, sources, canPair }: { sources: Readiness["sources"]; canPair: boolean } & Tr) {
  const headline = <p className="old-data-headline">{tr("The newest reading is more than a day old.")}</p>;
  if (!sendsFromPhone(sources)) {
    return (
      <div className="old-data">
        {headline}
        <a className="btn btn-ghost old-data-action" href="/sources">{tr("Check your sources")}</a>
      </div>
    );
  }
  return (
    <div className="old-data">
      {headline}
      <dl>
        <div>
          <dt>{tr("Without Pro")}</dt>
          <dd>
            {canPair
              ? tr("On an iPhone, scan the pairing code, then tap Sync Latest Changes in HealthSave. It sends the last 7 days, free. On Android, sending to a server needs Pro.")
              : tr("Turn on web sign-in in Settings to see the pairing code, or run healthsave pair on the server. On an iPhone, scan it, then tap Sync Latest Changes in HealthSave. It sends the last 7 days, free. On Android, sending to a server needs Pro.")}
            <PairingButton tr={tr} canPair={canPair} />
          </dd>
        </div>
        <div>
          <dt>{tr("With Pro")}</dt>
          <dd>{tr("When automatic sync is on, HealthSave sends new readings by itself. The phone picks the time, so it can be hours late. Open the app to send them now.")}</dd>
        </div>
      </dl>
      <p className="old-data-more">
        {tr("Pro is a one-time purchase in the app. Each app store sells its own.")}{" "}
        <a href={PRO_URL} target="_blank" rel="noreferrer">{tr("See what Pro adds ↗")}</a>
      </p>
    </div>
  );
}
