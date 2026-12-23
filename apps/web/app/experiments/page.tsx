import { getPageText } from "../lib/i18n.server";
import type { Metadata } from "next";
import { Suspense } from "react";

import { ExperimentsListSection, HabitTestsSection } from "../components/sections/ExperimentsSections";
import { LeadSkeleton } from "../components/Skeletons";

export async function generateMetadata(): Promise<Metadata> {
  const tr = await getPageText();
  return { title: tr("Experiments · HealthSave") };
}
export const revalidate = 30;

export default function ExperimentsPage() {
  return (
    <>
      <Suspense fallback={<LeadSkeleton />}>
        <HabitTestsSection />
      </Suspense>
      <Suspense fallback={<LeadSkeleton />}>
        <ExperimentsListSection />
      </Suspense>
    </>
  );
}
