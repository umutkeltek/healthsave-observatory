import { getPageText } from "../../lib/i18n.server";
import type { Metadata } from "next";
import { Suspense } from "react";

import { HabitTestFormSection } from "../../components/sections/ExperimentsSections";
import { LeadSkeleton } from "../../components/Skeletons";

export async function generateMetadata(): Promise<Metadata> {
  const tr = await getPageText();
  return { title: tr("Test a habit · HealthSave") };
}

export default async function NewHabitTestPage({
  searchParams,
}: {
  // The result a found relationship is about (/experiments/new?result=vital.hrv_sdnn).
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { result } = await searchParams;
  return (
    <Suspense fallback={<LeadSkeleton />}>
      <HabitTestFormSection preset={typeof result === "string" ? result : null} />
    </Suspense>
  );
}
