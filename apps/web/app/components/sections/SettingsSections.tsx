import { getPageText } from "../../lib/i18n.server";
import { english } from "../../lib/pageText";
// Settings page sections - preferences (cookie reads), the service cards
// (network reads), and the system versions each stream behind their own
// boundary so a slow backend never delays the inline-manageable prefs.

import Link from "next/link";

import { fetchAnalyticalTime, fetchMeta } from "../../lib/api";
import { AnalyticalTimeSettingsForm } from "../AnalyticalTimeSettings";
import { LanguageSwitcher } from "../LanguageSwitcher";
import { PinButton } from "../PinButton";
import { StandaloneDensityToggle } from "../DensityToggle";
import { getDictionary } from "../../lib/i18n";
import { getAvailableLocales, getLocale } from "../../lib/i18n.server";
import { safeIntelligence, safeMetrics, safePrivacy, safeSources } from "../../lib/load";
import { narratorState } from "../../lib/narrator";
import { getDensity, getPinnedMetrics } from "../../lib/prefs";
import { MIN_WEB_PASSWORD_LENGTH, resolveWebAuth } from "../../lib/webAuthStore.server";
import { WebSignInSettingsForm } from "../WebSignInSettings";

async function safeMeta() {
  try {
    return await fetchMeta();
  } catch {
    return null;
  }
}

async function safeAnalyticalTime() {
  try {
    return await fetchAnalyticalTime();
  } catch {
    return null;
  }
}

export async function AnalyticalTimeSection() {
  const [settings, locale] = await Promise.all([safeAnalyticalTime(), getLocale()]);
  const copy = getDictionary(locale).analyticalTime;
  if (!settings) {
    return (
      <section className="lead">
        <article className="card">
          <h2>{copy.title}</h2>
          <p className="empty">{copy.unavailable}</p>
        </article>
      </section>
    );
  }
  return <section className="lead"><AnalyticalTimeSettingsForm initial={settings} copy={copy} /></section>;
}

export async function PreferencesSection() {
  const tr = await getPageText();
  const [density, pinned, catalog, locale] = await Promise.all([
    getDensity(),
    getPinnedMetrics(),
    safeMetrics(),
    getLocale(),
  ]);
  const dict = getDictionary(locale);
  const availableLocales = getAvailableLocales();
  const pinnedRows = pinned.map((id) => ({
    id,
    name: catalog?.find((m) => m.id === id)?.display_name ?? id,
  }));
  return (
    <>
      <section className="lead">
        <div className="card">
          <h2>{dict.settings.viewTitle}</h2>
          <p className="set-hint">
            <strong>{dict.settings.viewHintEssentials}</strong>{" "}
            {dict.settings.viewHint.split("{observatory}")[0]}
            <strong>{dict.settings.viewHintObservatory}</strong>
            {dict.settings.viewHint.split("{observatory}")[1]}
          </p>
          <div className="set-toggle-row">
            <StandaloneDensityToggle density={density} />
          </div>
        </div>
      </section>

      {availableLocales.length > 1 ? (
        <section className="lead">
          <div className="card">
            <h2>{dict.settings.languageTitle}</h2>
            <p className="set-hint">{dict.settings.languageHint}</p>
            <div className="set-toggle-row">
              <LanguageSwitcher />
            </div>
          </div>
        </section>
      ) : null}

      <section className="lead">
        <div className="card">
          <h2>{dict.settings.pinnedSignals}</h2>
          {pinnedRows.length === 0 ? (
            <p className="empty">
              {dict.settings.noPinned.split("{library}")[0]}
              <Link href="/library">{dict.nav.library}</Link>
              {dict.settings.noPinned.split("{library}")[1]}
            </p>
          ) : (
            <ul className="set-pins">
              {pinnedRows.map((row) => (
                <li key={row.id} className="set-pin-row">
                  <PinButton metricId={row.id} pinned />
                  <Link href={`/library/${encodeURIComponent(row.id)}`} className="lib-name">
                    {tr.label(row.name)}
                  </Link>
                  <span className="mono set-pin-id">{row.id}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>
    </>
  );
}

export async function ServicesSection() {
  const tr = await getPageText();
  const [intelligence, privacy, sources] = await Promise.all([
    safeIntelligence(),
    safePrivacy(),
    safeSources(),
  ]);
  const narratorOff = narratorState(privacy) === "off";
  return (
    <div className="row-2">
      <article className="card">
        <h2>{tr("Intelligence")}</h2>
        <p className="set-hint">
          {privacy
            ? tr("Narrator {0}{1} - provider, fallback chain, redaction and consent are managed end-to-end on the Intelligence page.", narratorOff
                  ? tr("off")
                  : `${tr.label(privacy.is_local ? "local" : "cloud")} · ${privacy.provider}`, intelligence?.managed_by_env ? tr(" (set by deploy env)") : "")
            : tr("Narrator settings unavailable (backend unreachable).")}
        </p>
        <div className="exp-action">
          <Link className="btn btn-ghost" href="/intelligence">
            {tr("Manage narrator")}
          </Link>
        </div>
      </article>

      <article className="card">
        <h2>{tr("Integrations")}</h2>
        <p className="set-hint">
          {sources
            ? tr("{0} source{1} connected. Sources, destinations and what each one can do live on the Integrations page.", sources.length, sources.length === 1 ? "" : "s")
            : tr("Source state unavailable (backend unreachable).")}
        </p>
        <div className="exp-action">
          <Link className="btn btn-ghost" href="/integrations">
            {tr("Manage integrations")}
          </Link>
        </div>
      </article>
    </div>
  );
}

export async function WebSignInSection() {
  const tr = await getPageText();
  const auth = await resolveWebAuth();
  if (auth.mode === "unreadable") {
    return (
      <section className="lead">
        <article className="card">
          <h2>{tr("Web sign-in")}</h2>
          <p className="empty">{tr("The sign-in setting file is damaged. Run healthsave web-password reset on the server.")}</p>
        </article>
      </section>
    );
  }
  return (
    <section className="lead">
      <WebSignInSettingsForm mode={auth.mode} source={auth.source} minLength={MIN_WEB_PASSWORD_LENGTH} />
    </section>
  );
}

// The tag tells the pricing page's own logs which place a visit came from.
// Nothing here loads from or reports to that site; the link only opens on a click,
// and rel="noreferrer" keeps this server's address out of the request.
export const CARE_URL = "https://healthsave.app/pricing/?utm_source=observatory_app#care";

const TRUENAS_STORAGE_URL = "https://apps.truenas.com/getting-started/app-storage/";

// Backups are run on the server, so this card only says how: the free commands
// first, then one quiet line on the optional Care licence.
export function BackupsSection({ tr = english }: { tr?: typeof english } = {}) {
  return (
    <section className="lead">
      <div className="card">
        <h2>{tr("Backups")}</h2>
        <p>
          {tr("On the server,")} <code>healthsave backup</code> {tr("writes one file with the database,")} <code>.env</code> {tr("and")}{" "}
          <code>config.yaml</code>. <code>healthsave restore FILE</code> {tr("brings it back. Both are free.")}
        </p>
        <p>
          {tr("The TrueNAS app does not include these commands. If its Postgres Data Storage is a Host Path, back up that dataset with TrueNAS snapshot and replication tasks. If it is an ixVolume, TrueNAS's own screens cannot back it up as of version 25.10.")}{" "}
          <a href={TRUENAS_STORAGE_URL} target="_blank" rel="noreferrer">
            {tr("TrueNAS storage guide ↗")}
          </a>
        </p>
        <p className="meta" style={{ marginTop: 10 }}>
          {tr("Want them looked after? Observatory Care ($99 a year) adds encrypted backups on a schedule, copied to storage you choose, and restore drills.")}{" "}
          <a href={CARE_URL} target="_blank" rel="noreferrer">
            {tr("About Care ↗")}
          </a>
        </p>
      </div>
    </section>
  );
}

export async function SystemSection() {
  const tr = await getPageText();
  const meta = await safeMeta();
  return (
    <section className="lead">
      <div className="card">
        <h2>{tr("System")}</h2>
        {meta ? (
          <div className="set-system mono">
            <span>
              <span className="lib-stat-label">{tr("api")}</span> {tr.label(meta.versions.api_contract)}
            </span>
            <span>
              <span className="lib-stat-label">{tr("ontology")}</span> {tr.label(meta.versions.ontology)}
            </span>
            <span>
              <span className="lib-stat-label">{tr("normalizer")}</span> {tr.label(meta.versions.normalizer)}
            </span>
            <span>
              <span className="lib-stat-label">{tr("fusion")}</span> {tr.label(meta.versions.fusion_policy)}
            </span>
            <span>
              <span className="lib-stat-label">v2</span> {meta.v2_status}
            </span>
          </div>
        ) : (
          <p className="empty">{tr("Version info unavailable (backend unreachable).")}</p>
        )}
        <p className="meta" style={{ marginTop: 10 }}>
          {tr("Egress posture and the chain of custody live under")} <Link href="/privacy">{tr("Privacy")}</Link>.
        </p>
        {(await resolveWebAuth()).mode === "password" ? (
          <form method="post" action="/auth/logout" className="exp-action">
            <button className="btn btn-ghost" type="submit">
              {tr("Sign out of this browser")}
            </button>
          </form>
        ) : null}
      </div>
    </section>
  );
}
