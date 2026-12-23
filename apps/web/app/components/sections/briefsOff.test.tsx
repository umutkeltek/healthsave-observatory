// A server where the AI brief is switched off, as after the ordinary setup: no
// page says that an AI is there or that syncing more data will bring a brief.
import { afterEach, beforeEach, describe, expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";

import type { IntelligenceView, Privacy } from "../../lib/api";
import { postureChip } from "../../lib/load";
import { narratorState } from "../../lib/narrator";
import { clearSwrCache } from "../../lib/ttlCache";
import { RuntimeCard } from "../IntelligenceSettings";
import { PrivacyCard } from "../PrivacyCard";
import { BriefSection } from "./FindingsSections";
import { ServicesSection } from "./SettingsSections";
import { IntegrationsSection } from "./IntegrationsSections";
import { vaultReceipt } from "./TodaySections";

const BRIEFS_OFF: Privacy = {
  briefs_enabled: false,
  provider: "ollama",
  destination: "local",
  is_local: true,
  allow_cloud_egress: false,
  cloud_active: false,
  cloud_prompt_redaction: true,
  raw_observations_leave_host: false,
  egress: [{ payload_class: "prompt", allowed: true, leaves_host: false, reason: "local" }],
};

const INTELLIGENCE: IntelligenceView = {
  mode: "off",
  managed_by_env: true,
  env_provider: "ollama",
  allow_cloud_egress: false,
  redact_cloud_prompts: true,
  revision: 0,
  consent: { granted: false, version: null, at: null },
  primary: null,
  fallback: [],
};

const check = (enabled: boolean, cron: string, after_sync = false) => ({ enabled, cron, after_sync });
const LATEST = {
  daily_briefing: null,
  weekly_summary: null,
  runs: { daily_briefing: null, weekly_summary: null },
  checks: {
    anomaly_check: check(true, "*/30 * * * *", true),
    recovery_check: check(true, "0 6 * * *"),
    trend_analysis: check(true, "0 9 * * 1"),
    correlation_analysis: check(true, "0 10 1 * *"),
    daily_briefing: check(false, "0 7 * * *"),
    weekly_summary: check(false, "0 8 * * 1"),
  },
};

const realFetch = globalThis.fetch;
const realWarn = console.warn;
let privacy: Privacy = BRIEFS_OFF;

beforeEach(() => {
  clearSwrCache();
  privacy = BRIEFS_OFF;
  console.warn = () => {};
  globalThis.fetch = (async (url: string) => {
    if (url.includes("/insights/latest")) return Response.json(LATEST);
    if (url.includes("/privacy")) return Response.json(privacy);
    if (url.includes("/intelligence")) return Response.json(INTELLIGENCE);
    return Response.json({ detail: "none" }, { status: 404 });
  }) as unknown as typeof fetch;
});

afterEach(() => {
  globalThis.fetch = realFetch;
  console.warn = realWarn;
  clearSwrCache();
});

const textOf = (html: string) =>
  html.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/\s+/g, " ").replace(/ ([.,])/g, "$1");

describe("with AI briefs switched off", () => {
  test("the state is off, whatever provider the settings name", () => {
    expect(narratorState(BRIEFS_OFF)).toBe("off");
    expect(narratorState({ ...BRIEFS_OFF, briefs_enabled: true })).toBe("on");
    // An older server does not say; the provider is all there is.
    expect(narratorState({ provider: "ollama" })).toBe("on");
  });

  test("the top bar and the Today strip name no AI", () => {
    expect(postureChip(BRIEFS_OFF)).toEqual({ text: "on-host · no egress", ok: true });
    expect(vaultReceipt(BRIEFS_OFF, null).steps.find((step) => step.label === "Briefs")?.meta).toBe("off");
  });

  // The bug: "No brief yet. Sync a few days of data, then refresh." beside "Briefs are off".
  test("Findings says that briefs are off, and when the other checks run", async () => {
    const text = textOf(renderToStaticMarkup(await BriefSection()));
    expect(text).toContain("Briefs are off. Findings work without them.");
    // The page behind the link explains the switch; it cannot flip it.
    expect(text).toContain("How to turn briefs on");
    expect(text).not.toContain("Sync a few days of data");
    expect(text).not.toContain("once enough data is synced");
    expect(text).toContain("These checks run by themselves: unusual readings every 30 minutes and after a sync;");
  });

  test("Findings waits for data only when briefs are on", async () => {
    privacy = { ...BRIEFS_OFF, briefs_enabled: true };
    const text = textOf(renderToStaticMarkup(await BriefSection()));
    expect(text).toContain("No brief yet. Sync a few days of data, then refresh.");
    expect(text).not.toContain("Briefs are off.");
  });

  // Consent for a cloud provider stays visible: "on-host" would hide it.
  test("a cloud provider with consent is still shown", () => {
    const cloud = { ...BRIEFS_OFF, provider: "openrouter", is_local: false, cloud_active: true };
    expect(postureChip(cloud)).toEqual({ text: "cloud · openrouter", ok: false });
    expect(vaultReceipt(cloud, null).variant).toBe("egress");
    expect(textOf(renderToStaticMarkup(PrivacyCard({ privacy: cloud })))).not.toContain("On-host only");
  });

  test("Settings, Integrations and Privacy name no AI", async () => {
    const pages = [await ServicesSection(), await IntegrationsSection(), PrivacyCard({ privacy: BRIEFS_OFF })];
    for (const page of pages) expect(textOf(renderToStaticMarkup(page)).toLowerCase()).not.toContain("ollama");
  });

  test("Intelligence says how briefs are switched on, since its form cannot do it", () => {
    const text = textOf(renderToStaticMarkup(<RuntimeCard view={INTELLIGENCE} privacy={BRIEFS_OFF} />));
    expect(text).toContain("AI briefs are off");
    expect(text).not.toContain("Local narration");
    expect(text).toContain("healthsave setup advanced");
    expect(text).toContain("ANALYSIS_DAILY_BRIEFING_ENABLED=true");
    const on = textOf(
      renderToStaticMarkup(<RuntimeCard view={INTELLIGENCE} privacy={{ ...BRIEFS_OFF, briefs_enabled: true }} />),
    );
    expect(on).toContain("Local narration · ollama");
  });
});
