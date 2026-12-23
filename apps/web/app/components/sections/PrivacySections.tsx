// Privacy page section - what the AI part may send, and the messages the
// person asked for.

import { currentOwner } from "../../lib/api";
import { getPageText } from "../../lib/i18n.server";
import { MessagesPrivacyCard } from "../MessagesPrivacyCard";
import { PrivacyCard } from "../PrivacyCard";
import { messagesLeave, safeMessages, safePrivacy } from "../../lib/load";

export async function PrivacySection() {
  const tr = await getPageText();
  const [privacy, messages, leave, participant] = await Promise.all([
    safePrivacy(),
    safeMessages(),
    messagesLeave(),
    currentOwner(),
  ]);
  return (
    <>
      <PrivacyCard tr={tr} privacy={privacy} messages={leave} />
      {participant === null && <MessagesPrivacyCard tr={tr} view={messages} />}
    </>
  );
}
