import type { Metadata } from "next";

import { currentOwner, fetchHealthAgeTimeZone } from "../lib/api";
import { HealthAgeForm } from "./HealthAgeForm";

export const metadata: Metadata = { title: "Health Age · HealthSave Observatory" };
export const dynamic = "force-dynamic";

export default async function HealthAgePage() {
  const [owner, settings] = await Promise.all([currentOwner(), fetchHealthAgeTimeZone().catch(() => null)]);
  return <HealthAgeForm key={owner ?? "primary"} owner={owner} savedZone={settings?.time_zone} />;
}
