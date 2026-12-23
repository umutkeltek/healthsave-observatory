"use client";
import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import { type MessageActionResult, sendTestMessageAction } from "../lib/actions";
import { answerText } from "../lib/messages";
import type { PageText } from "../lib/pageText";
import { runAction } from "../lib/session";
import { usePageText } from "./I18nProvider";

export function testResult(result: MessageActionResult, tr: PageText): { ok: boolean; text: string } {
  if (!result.test) {
    const why = result.error ?? tr("The server did not finish the test.");
    return { ok: false, text: result.saved ? `${tr("Saved.")} ${why}` : why };
  }
  const { delivered, answer } = result.test;
  const text = delivered
    ? tr("The service took the test. Check that it reached you.")
    : `${tr("The test did not go out.")} ${answerText(answer, tr)}`.trim();
  return { ok: delivered, text: result.saved ? `${tr("Saved.")} ${text}` : text };
}

// Without refresh the result stays readable where the notice around the button
// would disappear with the solved problem.
export function SendTestMessage({ refresh = false }: { refresh?: boolean }) {
  const tr = usePageText();
  const router = useRouter();
  const [status, setStatus] = useState<{ ok: boolean; text: string } | null>(null);
  const [pending, startTransition] = useTransition();
  return (
    <>
      <button
        className="btn btn-ghost"
        type="button"
        disabled={pending}
        onClick={() =>
          startTransition(async () => {
            setStatus(testResult(await runAction(sendTestMessageAction), tr));
            if (refresh) router.refresh();
          })
        }
      >
        {pending ? tr("Sending…") : tr("Send a test")}
      </button>
      {status && (
        <span className={status.ok ? "meta" : "exp-error"} role="status">
          {status.text}
        </span>
      )}
    </>
  );
}
