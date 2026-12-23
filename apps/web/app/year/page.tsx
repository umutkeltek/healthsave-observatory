import { getPageText } from "../lib/i18n.server";
import type { Metadata } from "next";

import { YearView } from "../components/YearView";
import { yearAtHome } from "../lib/analyticalTime";
import { loadYear, safeTimeBasis } from "../lib/load";
import { parseCardOptions } from "../lib/yearCard";

// /year shows the person's current year in place. When the saved time zone
// cannot be read the clock used here may be ahead of the person's day, so a
// year that has not started falls back to the one before instead of looking
// like an outage.
export async function generateMetadata(): Promise<Metadata> {
  const tr = await getPageText();
  return { title: tr("Year in Health · HealthSave Observatory") };
}
export const dynamic = "force-dynamic";

export default async function YearIndex({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const tr = await getPageText();
  const sp = await searchParams;
  const thisYear = yearAtHome(await safeTimeBasis());
  let year = thisYear;
  let loaded = await loadYear(year);
  if (loaded.notStarted) {
    year -= 1;
    loaded = await loadYear(year);
  }
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(sp)) {
    const first = Array.isArray(value) ? value[0] : value;
    if (first !== undefined) params.set(key, first);
  }
  return <YearView tr={tr} year={year} thisYear={thisYear} summary={loaded.summary} notStarted={loaded.notStarted} options={parseCardOptions(params)} />;
}
