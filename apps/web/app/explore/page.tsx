import { getPageText } from "../lib/i18n.server";
import type { Metadata } from "next";
import { Suspense } from "react";

import { ExploreSections } from "../components/sections/ExploreSections";
import { CardSkeleton } from "../components/Skeletons";
import { encodeExploreState, parseExploreState } from "../lib/explore";

export async function generateMetadata(): Promise<Metadata> {
  const tr = await getPageText();
  return { title: tr("Explore · HealthSave") };
}
export const revalidate = 30;

type SearchParams = { [key: string]: string | string[] | undefined };

const one = (value: string | string[] | undefined): string =>
  Array.isArray(value) ? (value[0] ?? "") : (value ?? "");

// The composable dashboard: build your own panels over any signals, choose the
// time bucket + aggregate, and overlay metrics. State lives entirely in the URL,
// so a view is shareable and deep-linkable.
export default async function ExplorePage({
  searchParams,
}: {
  searchParams: Promise<SearchParams>;
}) {
  const sp = await searchParams;
  const state = parseExploreState({
    range: one(sp.range),
    grain: one(sp.grain),
    stat: one(sp.stat),
    from: one(sp.from),
    to: one(sp.to),
    // Absent (the default dashboard) is not the same as empty (every panel removed).
    panels: sp.panels === undefined ? undefined : one(sp.panels),
  });

  return (
    <>
      <Suspense
        key={encodeExploreState(state)}
        fallback={
          <>
            <CardSkeleton />
            <CardSkeleton />
          </>
        }
      >
        <ExploreSections state={state} />
      </Suspense>
    </>
  );
}
