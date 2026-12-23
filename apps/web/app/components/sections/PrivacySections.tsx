// Privacy page section - what the AI part may send, and the messages the
// person asked for.

import { currentOwner } from "../../lib/api";
import { getPageText } from "../../lib/i18n.server";
import { MessagesPrivacyCard } from "../MessagesPrivacyCard";
import { PrivacyCard } from "../PrivacyCard";
import { messagesLeave, safeMessages, safePrivacy, sendsMessages } from "../../lib/load";

export async function PrivacySection() {
  const tr = await getPageText();
  const [privacy, messages, participant] = await Promise.all([safePrivacy(), safeMessages(), currentOwner()]);
  // Both cards speak from one read: messagesLeave() may be a minute old.
  const leave = messages ? sendsMessages(messages) : await messagesLeave();
  return (
    <>
      <section className="lead">
        <PrivacyCard tr={tr} privacy={privacy} messages={leave} />
      </section>
      {participant === null && (
        <section className="lead">
          <MessagesPrivacyCard tr={tr} view={messages} />
        </section>
      )}
    </>
  );
}
