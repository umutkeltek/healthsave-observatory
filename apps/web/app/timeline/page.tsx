import { getPageText } from "../lib/i18n.server";
import type { Metadata } from "next";
import { Suspense } from "react";

import { ReplaySection } from "./ReplaySection";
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

async function TimelineSection({ events }: { events: ReturnType<typeof safeMoments> }) {
  const tr = await getPageText();
  const [moments, findings, analyticalTime] = await Promise.all([
    events,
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

export default async function TimelinePage({ searchParams }: { searchParams: Promise<{ range?: string }> }) {
  const {range} = await searchParams;
  const window = range === "1y" || range === "all" ? range : "90d";
  const events = safeMoments();
  return (
    <>
      <Suspense fallback={<CardSkeleton />}>
        <section className="lead">
          <ReplaySection range={window} moments={events} />
        </section>
      </Suspense>
      <Suspense fallback={<CardSkeleton />}>
        <section className="lead">
          <MomentForm />
        </section>
      </Suspense>
      <Suspense fallback={<CardSkeleton />}>
        <section className="lead">
          <TimelineSection events={events} />
        </section>
      </Suspense>
    </>
  );
}
