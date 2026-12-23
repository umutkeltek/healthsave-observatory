import { cookies } from "next/headers";
import Link from "next/link";

import { currentOwner } from "../lib/api";
import { FIRST_ZONE_COOKIE } from "../lib/firstZone";
import { getPageText } from "../lib/i18n.server";
import { safeAnalyticalTime } from "../lib/load";
import { SaveBrowserZone } from "./SaveBrowserZone";

// Revision 0 means that nobody ever saved a time zone here. A saved UTC has a
// revision, so it stays. A participant's view cannot change settings.
export async function FirstTimeZone() {
  const [saved, participant] = await Promise.all([safeAnalyticalTime(), currentOwner()]);
  return saved?.revision === 0 && participant === null ? <SaveBrowserZone /> : null;
}

// One line on Today, in the browser that saved the zone and only while that
// zone is still the setting.
export async function FirstTimeZoneNote() {
  const zone = (await cookies()).get(FIRST_ZONE_COOKIE)?.value;
  if (!zone) return null;
  const saved = await safeAnalyticalTime();
  if (saved?.time_zone !== zone || saved.day_boundary_minutes !== 0) return null;
  const tr = await getPageText();
  return (
    <p className="first-zone" role="status">
      {tr("Days now start at midnight in {0}.", zone)}{" "}
      <Link href="/settings">{tr("Change it in Settings.")}</Link>
    </p>
  );
}
