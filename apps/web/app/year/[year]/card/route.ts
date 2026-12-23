import { getPageText } from "../../../lib/i18n.server";
// The Year in Health share card as SVG, drawn on this server from the year's
// API summary. Opt-ins (numbers=1, devices=1) come from the page; without them
// the card carries the shape of the year and the year itself, nothing else.

import { yearAtHome } from "../../../lib/analyticalTime";
import { loadYear, safeTimeBasis } from "../../../lib/load";
import { parseYearParam } from "../../../lib/year";
import { parseCardOptions, renderYearCard } from "../../../lib/yearCard";

export const dynamic = "force-dynamic";

export async function GET(request: Request, { params }: { params: Promise<{ year: string }> }): Promise<Response> {
  const tr = await getPageText();
  const { year: raw } = await params;
  const year = parseYearParam(raw, yearAtHome(await safeTimeBasis()));
  if (year === null) return Response.json({ detail: tr("unknown year") }, { status: 404 });
  const { summary, notStarted } = await loadYear(year);
  if (notStarted) return Response.json({ detail: "year_not_started" }, { status: 404 });
  if (!summary) return Response.json({ detail: "year_unavailable" }, { status: 502 });
  const url = new URL(request.url);
  const headers: Record<string, string> = {
    "Content-Type": "image/svg+xml; charset=utf-8",
    // One person's card: never shared through a cache.
    "Cache-Control": "private, no-store",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
  };
  if (url.searchParams.get("download") === "1") {
    headers["Content-Disposition"] = `attachment; filename="year-in-health-${year}.svg"`;
  }
  return new Response(renderYearCard(summary, parseCardOptions(url.searchParams), tr), { headers });
}
