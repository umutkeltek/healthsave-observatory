import { currentOwner, fetchMessagePreview, type MessagePreview } from "../../lib/api";
import { getPageText } from "../../lib/i18n.server";
import { safeMessages } from "../../lib/load";
import { deliveredText, messageTime, problemText } from "../../lib/messages";
import { MessagesSettingsForm } from "../MessagesSettings";

async function safePreview(includeNumbers: boolean): Promise<MessagePreview | null> {
  try {
    return await fetchMessagePreview(includeNumbers);
  } catch {
    return null;
  }
}

export async function MessagesSection() {
  // Messages go to the person who runs this server, so a participant has none.
  if ((await currentOwner()) !== null) return null;
  const tr = await getPageText();
  const [view, plain, withNumbers] = await Promise.all([safeMessages(), safePreview(false), safePreview(true)]);
  if (!view) {
    return (
      <section className="lead" id="messages">
        <article className="card">
          <h2>{tr("Messages")}</h2>
          <p className="empty">{tr("The messages could not be read. Try again in a moment.")}</p>
        </article>
      </section>
    );
  }
  const { problem, next_note_at: next, last_delivered: delivered, time_zone: zone } = view;
  const lines = {
    next: next && tr("Next note: {0}", messageTime(next, zone, tr)),
    delivered: delivered && deliveredText(delivered, zone, tr),
    problem: problem && problemText(problem, tr),
    retry:
      problem &&
      (problem.next_try_at
        ? tr("The server tries again on {0}.", messageTime(problem.next_try_at, zone, tr))
        : tr("The server has stopped trying. Send a test to see whether it works again.")),
  };
  return (
    <section className="lead" id="messages">
      <MessagesSettingsForm view={view} lines={lines} previews={{ plain, withNumbers }} />
    </section>
  );
}
