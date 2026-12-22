import { getPageText } from "../lib/i18n.server";
import type { Metadata } from "next";
import { Suspense } from "react";

import { ProvenanceSection } from "../components/sections/SourcesSections";
import { CardSkeleton } from "../components/Skeletons";

export async function generateMetadata(): Promise<Metadata> {
  const tr = await getPageText();
  return { title: tr("Sources · HealthSave") };
}
export const revalidate = 30;

// Data Provenance - where each reading came from, and how fresh it is. The
// intro paints immediately; the identity reads stream in behind it.
export default async function SourcesPage() {
  const tr = await getPageText();
  return (
    <>
      <div className="prov-intro">
        <h2>{tr("Data Provenance")}</h2>
        <p>
          {tr("Ingestion streams are mapped to their hardware origins. Imperfect or conflicting signals are retained as immutable records in the Local Vault. We do not synthesize artificial consensus.")}
        </p>
      </div>

      <Suspense
        fallback={
          <div className="today-grid prov-grid" aria-hidden>
            <div className="col-8 prov-main">
              <CardSkeleton />
            </div>
            <div className="col-4 prov-aside">
              <CardSkeleton />
            </div>
          </div>
        }
      >
        <ProvenanceSection />
      </Suspense>
    </>
  );
}
