import { firstVisitChoosesPassword } from "../../lib/webAuthStore.server";
// Intelligence page section - the settings form and privacy card share one
// boundary (the form needs both reads before it can render its initial state).

import { IntelligenceSettings } from "../IntelligenceSettings";
import { safeIntelligence, safePrivacy, safeTimeBasis } from "../../lib/load";

export async function IntelligenceSection() {
  const [intelligence, privacy, basis] = await Promise.all([safeIntelligence(), safePrivacy(), safeTimeBasis()]);
  return <IntelligenceSettings oneFile={firstVisitChoosesPassword()} initial={intelligence} privacy={privacy} basis={basis} />;
}
