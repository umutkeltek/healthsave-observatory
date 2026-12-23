import { getPageText } from "../lib/i18n.server";
import type { Metadata } from "next";
import { Suspense } from "react";

import {
  AnalyticalTimeSection,
  BackupsSection,
  PreferencesSection,
  ServicesSection,
  SystemSection,
  WebSignInSection,
} from "../components/sections/SettingsSections";
import { MessagesSection } from "../components/sections/MessagesSection";
import { CardSkeleton, LeadSkeleton, RowSkeleton } from "../components/Skeletons";

// Dynamic: the web sign-in section must show the current setting, not a cached one.
export const dynamic = "force-dynamic";
export async function generateMetadata(): Promise<Metadata> {
  const tr = await getPageText();
  return { title: tr("Settings · HealthSave Observatory") };
}

// One place to see and manage everything configurable, end to end. Each
// section either manages inline (view mode, pins) or links to its dedicated
// surface (Intelligence, Integrations) - no orphaned settings. Sections
// stream independently so a slow backend never delays the cookie-backed prefs.
export default async function SettingsPage() {
  const tr = await getPageText();
  return (
    <>
      <Suspense
        fallback={
          <>
            <LeadSkeleton />
            <LeadSkeleton />
          </>
        }
      >
        <PreferencesSection />
      </Suspense>
      <Suspense fallback={<CardSkeleton />}>
        <AnalyticalTimeSection />
      </Suspense>
      <Suspense fallback={<CardSkeleton />}>
        <MessagesSection />
      </Suspense>
      <Suspense fallback={<RowSkeleton />}>
        <ServicesSection />
      </Suspense>
      <Suspense fallback={<CardSkeleton />}>
        <WebSignInSection />
      </Suspense>
      <p><a href="/settings/pair">{tr("Pair an iPhone with this server")}</a></p>
      <BackupsSection tr={tr} />
      <Suspense fallback={<CardSkeleton />}>
        <SystemSection />
      </Suspense>
    </>
  );
}
