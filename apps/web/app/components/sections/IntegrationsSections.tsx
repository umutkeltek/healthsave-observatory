import { firstVisitChoosesPassword } from "../../lib/webAuthStore.server";
import { english } from "../../lib/pageText";
import { getPageText } from "../../lib/i18n.server";
// Integrations page section: live source/destination posture from v2 reads.
import Link from "next/link";

import type { Readiness, SourceView } from "../../lib/api";
import { agoLabel, safePrivacy, safeReadiness, safeSources } from "../../lib/load";
import { narratorState } from "../../lib/narrator";
import { freshness, friendlyName } from "../../lib/provenance";

// "connected" only while the source keeps syncing; past the provenance stale
// threshold (lib/provenance.ts freshness) it is "stale", whatever it once was.
type CardState = "connected" | "stale" | "available" | "optional" | "narrator";

type IntegrationCard = {
  key: string;
  name: string;
  kind: string;
  state: CardState;
  detail: string;
  meta?: string;
  href?: string;
  hrefLabel?: string;
};

const KNOWN_SOURCES: Record<string, { name: string; kind: string }> = {
  apple_health: { name: "Apple Health", kind: "source · iOS app" },
  "apple-healthkit-ios": { name: "Apple Health", kind: "source · iOS app" },
  "health-auto-export": { name: "Health Auto Export", kind: "source · iOS app" },
  whoop: { name: "Whoop", kind: "source · cloud API" },
  amazfit: { name: "Amazfit / Zepp", kind: "source · cloud API" },
};

type ReadinessSource = NonNullable<Readiness["sources"]>[number];

export function sourceCard(source: SourceView, ingest: ReadinessSource | undefined, tr = english): IntegrationCard {
  const known = KNOWN_SOURCES[source.plugin_id];
  return {
    key: source.plugin_id,
    name: known?.name ?? friendlyName(source.display_name ?? source.plugin_id),
    kind: known?.kind ?? "source",
    state: freshness(source.last_seen_at).stale ? "stale" : "connected",
    detail: ingest
      ? tr("{0} observations received.", ingest.observation_count.toLocaleString(tr.locale))
      : tr("Source identity exists; no readiness aggregate yet."),
    meta: tr("last seen {0}", agoLabel(source.last_seen_at, tr)),
  };
}

export async function IntegrationsSection() {
  const tr = await getPageText();
  const [sources, readiness, privacy] = await Promise.all([
    safeSources(),
    safeReadiness(),
    safePrivacy(),
  ]);
  const ingestBySource = new Map((readiness?.sources ?? []).map((s) => [s.source_plugin_id ?? "", s]));

  const connected: IntegrationCard[] = (sources ?? []).map((source) =>
    sourceCard(source, ingestBySource.get(source.plugin_id), tr),
  );

  // A failed privacy read is "unknown", not "off" (Settings does the same).
  const narrator = narratorState(privacy);
  const routes: IntegrationCard[] = [
    {
      key: "narrator",
      name: tr("Narrator"),
      kind: "destination · briefs",
      state: "narrator",
      detail:
        !privacy || narrator === "unknown"
          ? tr("Narrator state unknown: the privacy settings could not be read.")
          : narrator === "off"
            ? tr("Off. Findings remain computed evidence only.")
            : tr("{0} ({1}). Cloud egress {2}.", privacy.provider, tr.label(privacy.is_local ? "local" : "cloud"), tr.label(privacy.cloud_active ? "active" : "blocked")),
      href: "/intelligence",
      hrefLabel: tr("Manage"),
    },
    {
      key: "ha-mqtt",
      name: "Home Assistant",
      kind: "destination · MQTT",
      state: "optional",
      detail: tr("Publishes your readings to your own MQTT broker, once you set it up."),
      meta: firstVisitChoosesPassword() ? tr("Not included in the one-file installation.") : tr("Off until you start it on the server: {0}", "./healthsave up --home-assistant"),
    },
    {
      key: "grafana",
      name: "Grafana",
      kind: "destination · dashboards",
      state: "optional",
      detail: tr("Optional power-user dashboards over the same canonical store."),
      meta: firstVisitChoosesPassword() ? tr("Not included in the one-file installation.") : tr("port 3000 in the standard setup, on the server itself only"),
    },
    {
      key: "export",
      name: tr("CSV and JSON"),
      kind: "destination · export",
      state: "connected",
      detail: tr("Export every metric through /api/v2/export. Your data remains portable."),
    },
  ];

  const availableAll: IntegrationCard[] = [
    {
      key: "health-connect",
      name: tr("Android Health Connect"),
      kind: "source · Android app",
      state: "available",
      detail: tr("Sent by HealthSave for Android, which needs an https:// address for this server."),
    },
    {
      key: "webhook",
      name: tr("Generic webhook"),
      kind: "source · custom ingest",
      state: "available",
      detail: tr("Planned ingest for scales, cuffs, CSV imports, and scripts."),
    },
  ];
  const available = availableAll.filter((card) => !connected.some((c) => c.key === card.key));

  return (
    <>
      <div className="section-label">{tr("Sources, data in")}</div>
      <section className="grid intg-grid">
        {connected.length === 0 && (
          <article className="card">
            <h2>{tr("No sources yet")}</h2>
            <p className="empty">
              {sources === null
                ? tr("Backend unreachable. Source state is unknown.")
                : tr("Point the HealthSave app at this server to connect your first source.")}
            </p>
          </article>
        )}

        {connected.map((card) => (
          <IntegrationTile tr={tr} key={card.key} card={card} />
        ))}

        {available.map((card) => (
          <IntegrationTile tr={tr} key={card.key} card={card} />
        ))}
      </section>

      <div className="section-label">{tr("Destinations, data out")}</div>
      <section className="grid intg-grid">
        {routes.map((card) => (
          <IntegrationTile tr={tr} key={card.key} card={card} />
        ))}
      </section>

      <section className="lead">
        <p className="meta">
          {tr("Per-device provenance lives in")} <Link href="/sources">{tr("Sources")}</Link>{tr(". Egress policy lives in")}{" "}
          <Link href="/privacy">{tr("Privacy")}</Link>.
        </p>
      </section>
    </>
  );
}

function IntegrationTile({ tr = english, card }: { card: IntegrationCard } & { tr?: typeof english }) {
  const badge =
    card.state === "connected"
      ? { label: "connected", cls: "intg-on" }
      : card.state === "stale"
        ? { label: tr("no new data"), cls: "intg-stale" }
      : card.state === "narrator"
        ? { label: "manageable", cls: "intg-manage" }
        : card.state === "optional"
          ? { label: tr("optional"), cls: "intg-host" }
          : { label: "coming", cls: "intg-soon" };

  return (
    <article className="card intg-card">
      <div className="intg-head">
        <h2>{tr.label(card.name)}</h2>
        <span className={`intg-badge ${badge.cls}`}>{tr.label(badge.label)}</span>
      </div>
      <div className="intg-kind mono">{tr.label(card.kind)}</div>
      <p className="intg-detail">{card.detail}</p>

      {card.meta && <div className="meta">{card.meta}</div>}

      {card.href && (
        <div className="exp-action">
          <Link className="btn btn-ghost" href={card.href}>
            {card.hrefLabel ?? tr("Open")}
          </Link>
        </div>
      )}
    </article>
  );
}
