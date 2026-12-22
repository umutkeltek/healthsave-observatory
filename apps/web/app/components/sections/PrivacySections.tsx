// Privacy page section - one card, one boundary.

import { getPageText } from "../../lib/i18n.server";
import { PrivacyCard } from "../PrivacyCard";
import { safePrivacy } from "../../lib/load";

export async function PrivacySection() {
  const privacy = await safePrivacy();
  return <PrivacyCard tr={await getPageText()} privacy={privacy} />;
}
