import Link from "next/link";

import { getPageText } from "../lib/i18n.server";
import { safeMessages } from "../lib/load";
import { problemText } from "../lib/messages";
import { SendTestMessage } from "./SendTestMessage";

// Today speaks up only once the server has stopped trying: until then there is
// nothing to do, and the card in Settings says when it tries again.
export async function MessageProblemNote() {
  const problem = (await safeMessages())?.problem;
  if (!problem || problem.next_try_at !== null) return null;
  const tr = await getPageText();
  return (
    <div className="message-problem" role="status">
      <p>{problemText(problem, tr)}</p>
      <div className="exp-action">
        <SendTestMessage />
        <Link href="/settings#messages">{tr("Messages in Settings")}</Link>
      </div>
    </div>
  );
}
