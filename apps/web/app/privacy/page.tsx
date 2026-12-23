import { getPageText } from "../lib/i18n.server";
import type { Metadata } from "next";
import { Suspense } from "react";

import { PrivacySection } from "../components/sections/PrivacySections";
import { CardSkeleton } from "../components/Skeletons";

export async function generateMetadata(): Promise<Metadata> {
  const tr = await getPageText();
  return { title: tr("Privacy · HealthSave") };
}
export const revalidate = 30;

export default function PrivacyPage() {
  return (
    <Suspense
      fallback={
        <section className="lead">
          <CardSkeleton />
        </section>
      }
    >
      <PrivacySection />
    </Suspense>
  );
}
