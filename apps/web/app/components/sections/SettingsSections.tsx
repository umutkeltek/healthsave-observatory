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
import { firstVisitChoosesPassword, MIN_WEB_PASSWORD_LENGTH, resolveWebAuth } from "../../lib/webAuthStore.server";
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
  if (auth.mode === "choose") return null;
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
      <WebSignInSettingsForm oneFile={firstVisitChoosesPassword()} mode={auth.mode} source={auth.source} minLength={MIN_WEB_PASSWORD_LENGTH} />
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
  if (firstVisitChoosesPassword()) {
    return (
      <section className="lead">
        <div className="card">
          <h2>{tr("Backups")}</h2>
          <p>{tr("Stop the server and back up all four volumes together. Keep the copy private. It contains your readings and keys.")}</p>
          <a href="https://github.com/umutkeltek/healthsave-observatory/blob/main/docs/one-file-install.md" target="_blank" rel="noreferrer">
            {tr("Backup, restore and password recovery ↗")}
          </a>
        </div>
      </section>
    );
  }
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

const UPDATE_COMMAND = "./healthsave update";
const RELEASES_URL = "https://github.com/umutkeltek/healthsave-observatory/releases";
const FEEDBACK_URL = "https://github.com/umutkeltek/healthsave-observatory/issues/new/choose";

// "v1.6.15" or "1.6.15" → "v1.6.15"; anything else is not a release.
function release(version: string | undefined): string | null {
  const match = /^v?(\d+\.\d+\.\d+)$/.exec(version?.trim() ?? "");
  return match ? `v${match[1]}` : null;
}

/** Which release runs and how to move on. Nobody is asked whether there is a newer one. */
export function VersionInfo({ tr = english, api, web }: { api?: string; web?: string } & { tr?: typeof english }) {
  const server = release(api);
  const dashboard = release(web);
  return (
    <>
      <p>
        {server ? (
          <strong>{tr("Observatory {0}", server)}</strong>
        ) : dashboard ? (
          tr("Dashboard {0}. The server behind it is older and does not say its version.", dashboard)
        ) : (
          tr("The server is older than this dashboard and does not say its version.")
        )}
        {server && dashboard && server !== dashboard && (
          <> {tr("This dashboard is {0} and the server behind it is {1}. Update again so both are the same.", dashboard, server)}</>
        )}
      </p>
      <p>
        {firstVisitChoosesPassword() ? tr("Back up first. Update in your app catalog or replace the Compose file in the same project.") : <>{tr("To update, run")} <code>{UPDATE_COMMAND}</code> {tr("on the server. It saves a backup first only if the database is running. An install from an app catalog such as TrueNAS updates in that catalog. This server asks nobody for a newer version; the list is here:")}</>}{" "}
        <a href={RELEASES_URL} target="_blank" rel="noreferrer">
          {tr("Releases and what changed ↗")}
        </a>
      </p>
      <p>
        {tr("This server tells nobody how it is used. If a number looks wrong, or after a week you want to say what helps and what doesn't, write it here in any language:")}{" "}
        <a href={FEEDBACK_URL} target="_blank" rel="noreferrer">
          {tr("Tell how it goes ↗")}
        </a>
      </p>
    </>
  );
}

export async function SystemSection() {
  const tr = await getPageText();
  const meta = await safeMeta();
  return (
    <section className="lead">
      <div className="card">
        <h2>{tr("System")}</h2>
        {meta && <VersionInfo tr={tr} api={meta.versions.observatory} web={process.env.OBSERVATORY_VERSION} />}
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
