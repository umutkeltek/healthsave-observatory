// How the pages put the state of the messages into words.

import { isReadableZone } from "./analyticalTime";
import type { MessageDelivery, MessageProblem, MessageSettings } from "./api";
import { english, type Message } from "./pageText";

export const MESSAGES_GUIDE_URL = "https://github.com/umutkeltek/healthsave-observatory/blob/main/docs/messages.md";

// The server's own findings about a send, not the other service's words.
const OWN_ANSWERS = [
  "No answer in time.",
  "The server's name was not found.",
  "The server refused the connection.",
  "The server cannot be reached from here.",
  "The server's certificate could not be checked.",
  "The encrypted connection could not be made.",
  "The server closed the connection.",
  "The service did not take the message and gave no reason.",
  "The address is not complete, or the service does not know it.",
  "This server's key cannot open the saved destination. Set it up again in Settings.",
  "The server stopped while it was sending. The message may have arrived.",
] as const satisfies readonly Message[];
const MAY_HAVE_ARRIVED = " The message may have arrived.";

export function serviceName(kind: string, tr = english): string {
  switch (kind) {
    case "ntfy":
      return "ntfy";
    case "telegram":
      return "Telegram";
    case "email":
      return tr("E-mail");
    case "home_assistant":
      return "Home Assistant";
    case "discord":
      return "Discord";
    default:
      return tr("Another address");
  }
}

export function weekdayName(weekday: number, tr = english): string {
  // 1 January 2024 was a Monday.
  return new Intl.DateTimeFormat(tr.locale, { weekday: "long", timeZone: "UTC" }).format(Date.UTC(2024, 0, 1 + weekday));
}

export function clockHour(hour: number): string {
  return `${String(hour).padStart(2, "0")}:00`;
}

export function messageDay(day: string, tr = english): string {
  return new Intl.DateTimeFormat(tr.locale, { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" })
    .format(new Date(`${day}T00:00:00Z`));
}

export function messageTime(iso: string, zone: string, tr = english): string {
  return new Intl.DateTimeFormat(tr.locale, {
    weekday: "long",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZone: isReadableZone(zone) ? zone : "UTC",
  }).format(new Date(iso));
}

export function answerText(answer: string | null, tr = english): string {
  if (!answer) return "";
  if ((OWN_ANSWERS as readonly string[]).includes(answer)) return tr.label(answer);
  if (answer.endsWith(MAY_HAVE_ARRIVED)) {
    return `${answerText(answer.slice(0, -MAY_HAVE_ARRIVED.length), tr)} ${tr("The message may have arrived.")}`;
  }
  return tr("The service answered: {0}", answer);
}

export function problemText(problem: MessageProblem, tr = english): string {
  const day = messageDay(problem.due_on, tr);
  const what =
    problem.kind === "weekly"
      ? tr("Your weekly note could not be sent on {0}.", day)
      : problem.kind === "gap"
        ? tr("The reminder that your phone stopped sending could not be sent on {0}.", day)
        : tr("The line about your habit test could not be sent on {0}.", day);
  return `${what} ${answerText(problem.answer, tr)}`.trim();
}

export function deliveredText({ kind, delivered_at }: MessageDelivery, zone: string, tr = english): string {
  const when = messageTime(delivered_at, zone, tr);
  if (kind === "weekly") return tr("The service took the last weekly note on {0}.", when);
  if (kind === "gap") return tr("The service took the last reminder on {0}.", when);
  if (kind === "habit") return tr("The service took the last line about a habit test on {0}.", when);
  return tr("The service took the last test on {0}.", when);
}

export function chosenMessages(settings: MessageSettings, tr = english): string[] {
  return [
    settings.weekly_note && tr("One note a week: {0}, {1}", weekdayName(settings.note_weekday, tr), clockHour(settings.note_hour)),
    settings.feed_reminder && tr("One reminder each time your phone stops sending"),
    settings.habit_line && tr("One line on the day a habit test changes sides"),
  ].filter((line): line is string => Boolean(line));
}
