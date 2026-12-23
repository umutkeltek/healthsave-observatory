import Link from "next/link";

import type { MessagesView } from "../lib/api";
import { chosenMessages, serviceName } from "../lib/messages";
import { english } from "../lib/pageText";

// The messages the person asked for: where to, how often, what is in them.
export function MessagesPrivacyCard({ tr = english, view }: { view: MessagesView | null } & { tr?: typeof english }) {
  const where = view?.destination;
  const chosen = view ? chosenMessages(view.settings, tr) : [];
  const on = Boolean(where) && chosen.length > 0;
  return (
    <article className="card privacy">
      <div className="card-head split">
        <div>
          <h2>{tr("Messages to you")}</h2>
          <p className="card-subtitle">
            {!view
              ? tr("The messages could not be read. Try again in a moment.")
              : on
                ? tr("You asked this server to write to you. The service you chose can read what passes through it.")
                : tr("This server sends no messages.")}
          </p>
        </div>
        {view && <span className={`badge ${on ? "waiting" : "ready"}`}>{on ? tr("On") : tr("Off")}</span>}
      </div>
      {on && view && where && (
        <div className="policy-list">
          <Row title={tr("Where to")} text={`${serviceName(where.kind, tr)} ${where.hint}`} />
          <Row title={tr("How often")} text={chosen.join(" · ")} />
          <Row
            title={tr("What is in them")}
            text={
              view.settings.include_numbers
                ? tr("Which measures were outside your usual range and their values, the names of your devices and your habit, and the days on which data arrived.")
                : tr("Which measures were outside your usual range, without their values, and the days on which data arrived. No name you gave a device or a habit.")
            }
          />
        </div>
      )}
      <div className="exp-action">
        <Link className="btn btn-ghost" href="/settings#messages">
          {on ? tr("Change or turn off") : tr("Messages in Settings")}
        </Link>
      </div>
    </article>
  );
}

function Row({ title, text }: { title: string; text: string }) {
  return (
    <div className="policy-row">
      <strong>{title}</strong>
      <p>{text}</p>
    </div>
  );
}
