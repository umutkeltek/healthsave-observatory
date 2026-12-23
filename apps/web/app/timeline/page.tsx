import { getPageText } from "../lib/i18n.server";
import type { Metadata } from "next";
import { Suspense } from "react";

import { MomentForm } from "../components/MomentForm";
import { TimelineView } from "../components/TimelineView";
import { CardSkeleton } from "../components/Skeletons";
import { UTC_TIME_BASIS } from "../lib/analyticalTime";
import { safeAnalyticalTime, safeFindings, safeMoments } from "../lib/load";

export const revalidate = 30;
export async function generateMetadata(): Promise<Metadata> {
  const tr = await getPageText();
  return { title: tr("Timeline · HealthSave Observatory") };
}

async function TimelineSection() {
  const tr = await getPageText();
  const [moments, findings, analyticalTime] = await Promise.all([
    safeMoments(),
    safeFindings(),
    safeAnalyticalTime(),
  ]);
  return (
    <TimelineView
      tr={tr}
      moments={moments ?? []}
      findings={findings ?? []}
      basis={analyticalTime ?? UTC_TIME_BASIS}
    />
  );
}

export default function TimelinePage() {
  return (
    <>
      <Suspense fallback={<CardSkeleton />}>
        <section className="lead">
          <MomentForm />
        </section>
      </Suspense>
      <Suspense fallback={<CardSkeleton />}>
        <section className="lead">
          <TimelineSection />
        </section>
      </Suspense>
    </>
  );
}
