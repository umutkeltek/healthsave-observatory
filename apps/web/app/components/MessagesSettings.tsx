"use client";
import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import { forgetMessageDestinationAction, saveMessagesAction } from "../lib/actions";
import type { MessagePreview, MessageSettings, MessagesView } from "../lib/api";
import { clockHour, MESSAGES_GUIDE_URL, serviceName, weekdayName } from "../lib/messages";
import { runAction } from "../lib/session";
import { usePageText } from "./I18nProvider";
import { DestinationFields, KindChoice, newTopic } from "./MessageDestinationFields";
import { SendTestMessage, testResult } from "./SendTestMessage";

const KEY_COMMAND = 'docker compose exec api python -c "from auth import generate_key; print(generate_key())"';
const RESTART_COMMAND = "docker compose up -d";

type Props = {
  view: MessagesView;
  // Sentences with a day or an hour in them are written on the server: the
  // browser may write the same moment in another way.
  lines: { next: string | null; delivered: string | null; problem: string | null; retry: string | null };
  previews: { plain: MessagePreview | null; withNumbers: MessagePreview | null };
};

export function MessagesSettingsForm({ view, lines, previews }: Props) {
  const tr = usePageText();
  const router = useRouter();
  const [settings, setSettings] = useState(view.settings);
  const [changing, setChanging] = useState(false);
  const [kind, setKind] = useState("");
  const [fields, setFields] = useState<Record<string, string>>({});
  const [status, setStatus] = useState<{ ok: boolean; text: string } | null>(null);
  const [pending, startTransition] = useTransition();

  const saved = view.destination;
  const asking = changing || !saved?.readable;
  const preview = settings.include_numbers ? previews.withNumbers : previews.plain;
  const set = <K extends keyof MessageSettings>(name: K, value: MessageSettings[K]) =>
    setSettings((before) => ({ ...before, [name]: value }));

  const choose = (next: string) => {
    if (next === kind) return;
    setKind(next);
    setFields(next === "ntfy" ? { topic: newTopic() } : {});
    setStatus(null);
  };
  const closeForm = () => {
    setChanging(false);
    setKind("");
    setFields({});
  };

  const save = () =>
    startTransition(async () => {
      const result = await runAction(() =>
        saveMessagesAction({ ...settings, ...(asking && kind ? { destination: { kind, fields } } : {}) }),
      );
      if (result.saved) {
        closeForm();
        router.refresh();
      }
      if (result.test || !result.ok) setStatus(testResult({ ...result, error: result.error ?? tr("Could not save.") }, tr));
      else setStatus({ ok: true, text: tr("Saved.") });
    });

  const forget = () =>
    startTransition(async () => {
      const result = await runAction(forgetMessageDestinationAction);
      setStatus(
        result.ok
          ? { ok: true, text: tr("Removed. This server sends no more messages.") }
          : { ok: false, text: result.error ?? tr("Could not remove it.") },
      );
      if (result.ok) {
        closeForm();
        router.refresh();
      }
    });

  return (
    <article className="card messages-card">
      <h2>{tr("Messages")}</h2>
      <p className="set-hint">
        {tr("This server can write to you: one note a week, a reminder when your phone stops sending, and a line on the day a habit test changes sides. Nothing else, and nothing until you choose where it goes.")}
      </p>

      {lines.problem && (
        <div className="message-problem" role="status">
          <p>{lines.problem} {lines.retry}</p>
        </div>
      )}

      {preview ? (
        <figure className="message-preview">
          <figcaption className="field-label">{tr("The note as it would go out today")}</figcaption>
          <strong>{preview.title}</strong>
          {preview.lines.map((line, index) => (
            <span key={index}>{line}</span>
          ))}
        </figure>
      ) : (
        <p className="empty">{tr("The example of a note is not available right now.")}</p>
      )}
      {tr.pt && <p className="field-hint">{tr("Messages are written in English for now.")}</p>}

      <form
        onSubmit={(event) => {
          event.preventDefault();
          save();
        }}
      >
        <h3>{tr("Where messages go")}</h3>
        {saved && !saved.readable && (
          <p className="exp-error">
            {tr("This server can no longer open the saved destination ({0}): its key has changed. Set it up again.", `${serviceName(saved.kind, tr)} ${saved.hint}`)}
          </p>
        )}
        {!asking && saved && (
          <>
            <p className="message-destination">
              <strong>{serviceName(saved.kind, tr)}</strong> <span className="mono">{saved.hint}</span>
              <button className="intel-link" type="button" disabled={pending} onClick={() => setChanging(true)}>
                {tr("Change")}
              </button>
              <button className="intel-link" type="button" disabled={pending} onClick={forget}>
                {tr("Remove")}
              </button>
            </p>
            {[lines.next, lines.delivered].filter(Boolean).map((line) => (
              <p className="field-hint" key={line}>{line}</p>
            ))}
          </>
        )}
        {asking &&
          (view.can_store_destination ? (
            <>
              <KindChoice kind={kind} choose={choose} tr={tr} />
              <DestinationFields
                kind={kind}
                fields={fields}
                set={(name, value) => setFields((before) => ({ ...before, [name]: value }))}
                tr={tr}
              />
            </>
          ) : (
            <div className="message-key">
              <p>
                {tr("First this server needs a key, to lock your password or token before it stores it. In the folder of the installation, run:")}
              </p>
              <pre className="mono"><code>{KEY_COMMAND}</code></pre>
              <p>{tr("Put the line it prints after HDH_TOKEN_ENC_KEY= in the .env file, then run:")}</p>
              <pre className="mono"><code>{RESTART_COMMAND}</code></pre>
              <p>{tr("Installed in another way? Set HDH_TOKEN_ENC_KEY for the api and the worker container.")}</p>
            </div>
          ))}
        <p className="field-hint">
          <a href={MESSAGES_GUIDE_URL} target="_blank" rel="noreferrer">{tr("Every service step by step ↗")}</a>
        </p>

        <h3>{tr("What it sends")}</h3>
        <Check on={settings.weekly_note} set={(on) => set("weekly_note", on)} text={tr("A note once a week")} />
        <div className="field-grid message-when">
          <label className="field">
            <span className="field-label">{tr("Day")}</span>
            <select
              className="field-input"
              value={settings.note_weekday}
              onChange={(event) => set("note_weekday", Number(event.target.value))}
            >
              {[0, 1, 2, 3, 4, 5, 6].map((day) => (
                <option key={day} value={day}>{weekdayName(day, tr)}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span className="field-label">{tr("Hour")}</span>
            <select
              className="field-input"
              value={settings.note_hour}
              onChange={(event) => set("note_hour", Number(event.target.value))}
            >
              {Array.from({ length: 24 }, (_, hour) => (
                <option key={hour} value={hour}>{clockHour(hour)}</option>
              ))}
            </select>
            <span className="field-hint">{tr("The clock in {0}.", view.time_zone)}</span>
          </label>
        </div>
        <Check
          on={settings.feed_reminder}
          set={(on) => set("feed_reminder", on)}
          text={tr("A reminder when my phone stops sending")}
          hint={tr("Once each time it stops, while the missing days can still be sent.")}
        />
        <Check on={settings.habit_line} set={(on) => set("habit_line", on)} text={tr("A line on the day a habit test changes sides")} />
        <Check
          on={settings.include_numbers}
          set={(on) => set("include_numbers", on)}
          text={tr("Include numbers")}
          hint={tr("A message passes through the service you choose, and that service can read it. Without numbers it says how many things left your usual range, but not which ones, and it leaves out the names you gave a device or a habit.")}
        />
        <label className="field">
          <span className="field-label">{tr("Address of this dashboard (optional)")}</span>
          <input
            className="field-input"
            type="url"
            pattern="https?://.+"
            title={tr("An address that starts with http:// or https://")}
            autoComplete="off"
            value={settings.dashboard_url ?? ""}
            onChange={(event) => set("dashboard_url", event.target.value || null)}
          />
          <span className="field-hint">{tr("The note then ends with a link to it.")}</span>
        </label>

        <div className="exp-action">
          <button className="btn" type="submit" disabled={pending || (asking && !kind && (changing || !saved))}>
            {pending ? tr("Saving…") : asking && (kind || !saved) ? tr("Save and send a test") : tr("Save")}
          </button>
          {changing && (
            <button className="btn btn-ghost" type="button" disabled={pending} onClick={closeForm}>
              {tr("Cancel")}
            </button>
          )}
          {!asking && <SendTestMessage refresh />}
          {status && (
            <span className={status.ok ? "meta" : "exp-error"} role="status">
              {status.text}
            </span>
          )}
        </div>
      </form>
    </article>
  );
}

function Check({ on, set, text, hint }: { on: boolean; set: (on: boolean) => void; text: string; hint?: string }) {
  return (
    <label className="field field-check">
      <input type="checkbox" checked={on} onChange={(event) => set(event.target.checked)} />
      <span>
        <span className="message-check">{text}</span>
        {hint && <span className="field-hint">{hint}</span>}
      </span>
    </label>
  );
}
