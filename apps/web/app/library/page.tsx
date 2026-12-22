import { getPageText } from "../lib/i18n.server";
import type { Metadata } from "next";
import { Suspense } from "react";

import { LibrarySection } from "../components/sections/LibrarySections";
import { CardSkeleton, LeadSkeleton } from "../components/Skeletons";

export const revalidate = 30;
export async function generateMetadata(): Promise<Metadata> {
  const tr = await getPageText();
  return { title: tr("Library · HealthSave Observatory") };
}

export default function LibraryPage() {
  return (
    <Suspense
      fallback={
        <>
          <LeadSkeleton />
          <CardSkeleton />
        </>
      }
    >
      <LibrarySection />
    </Suspense>
  );
}
