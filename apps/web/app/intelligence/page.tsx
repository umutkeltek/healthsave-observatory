import { getPageText } from "../lib/i18n.server";
import type { Metadata } from "next";
import { Suspense } from "react";

import { IntelligenceSection } from "../components/sections/IntelligenceSections";
import { CardSkeleton } from "../components/Skeletons";

export async function generateMetadata(): Promise<Metadata> {
  const tr = await getPageText();
  return { title: tr("Intelligence · HealthSave") };
}
export const revalidate = 30;

// The topbar owns the page title; the settings surface streams in behind it.
export default function IntelligencePage() {
  return (
    <Suspense
      fallback={
        <>
          <CardSkeleton />
          <CardSkeleton />
        </>
      }
    >
      <IntelligenceSection />
    </Suspense>
  );
}
