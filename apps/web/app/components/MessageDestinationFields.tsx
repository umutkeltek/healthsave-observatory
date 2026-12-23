"use client";
import type { PageText } from "../lib/pageText";
import { serviceName } from "../lib/messages";

export const MESSAGE_KINDS = ["ntfy", "telegram", "email", "home_assistant", "discord", "other"];

type Fields = Record<string, string>;
type Props = { kind: string; fields: Fields; set: (name: string, value: string) => void; tr: PageText };

// A name nobody can guess: on a public ntfy server it is the only lock.
export function newTopic(): string {
  const letters = "abcdefghjkmnpqrstuvwxyz23456789";
  const random = crypto.getRandomValues(new Uint8Array(14));
  return `observatory-${Array.from(random, (byte) => letters[byte % letters.length]).join("")}`;
}

export function KindChoice({ kind, choose, tr }: { kind: string; choose: (kind: string) => void; tr: PageText }) {
  const blurbs: Record<string, string> = {
    ntfy: tr("A free app for your phone. No account."),
    telegram: tr("A bot of your own writes to you."),
    email: tr("Through the mail server you already use."),
    home_assistant: tr("To the Home Assistant app on your phone."),
    discord: tr("To a channel of your own server."),
    other: tr("Gotify, Matrix, Signal, Slack, Pushover and more."),
  };
  return (
    <div className="mode-grid message-kinds" role="group" aria-label={tr("Where messages go")}>
      {MESSAGE_KINDS.map((name) => (
        <button
          key={name}
          type="button"
          className={`mode-card ${name === kind ? "sel" : ""}`}
          aria-pressed={name === kind}
          onClick={() => choose(name)}
        >
          <span className="mode-card-title">{serviceName(name, tr)}</span>
          <span className="mode-card-blurb">{blurbs[name]}</span>
        </button>
      ))}
    </div>
  );
}

function TextField({ name, label, hint, example, secret = false, required = false, fields, set }: {
  name: string;
  label: string;
  hint?: string;
  example?: string;
  secret?: boolean;
  required?: boolean;
} & Pick<Props, "fields" | "set">) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      <input
        className="field-input"
        name={`message-${name}`}
        type={secret ? "password" : "text"}
        autoComplete={secret ? "new-password" : "off"}
        autoCapitalize="none"
        autoCorrect="off"
        spellCheck={false}
        placeholder={example}
        required={required}
        value={fields[name] ?? ""}
        onChange={(event) => set(name, event.target.value)}
      />
      {hint && <span className="field-hint">{hint}</span>}
    </label>
  );
}

export function DestinationFields({ kind, fields, set, tr }: Props) {
  const at = { fields, set };
  switch (kind) {
    case "ntfy":
      return (
        <>
          <p className="set-hint">
            {tr("Install the ntfy app on your phone and subscribe to this topic there. Whoever knows the topic can read the messages, so keep a name nobody can guess.")}
          </p>
          <div className="field-grid">
            <TextField {...at} name="topic" label={tr("Topic")} required />
            <TextField {...at} name="server" label={tr("Server")} example="https://ntfy.sh" hint={tr("Empty: the public server ntfy.sh.")} />
            <TextField {...at} name="token" label={tr("Access token (optional)")} secret hint={tr("Only for a topic that is locked.")} />
          </div>
        </>
      );
    case "telegram":
      return (
        <>
          <p className="set-hint">
            {tr("In Telegram, write /newbot to @BotFather and copy the token it gives you. Then write your new bot one message, so that it may answer you.")}
          </p>
          <div className="field-grid">
            <TextField {...at} name="token" label={tr("Bot token")} secret required />
            <TextField {...at} name="chat" label={tr("Chat number")} example="123456789" required hint={tr("The guide below shows where to read it.")} />
          </div>
        </>
      );
    case "email":
      return (
        <>
          <p className="set-hint">
            {tr("These are the settings for outgoing mail (SMTP) of your mail provider. Gmail and iCloud want an app password here, not your usual one.")}
          </p>
          <div className="field-grid">
            <TextField {...at} name="to" label={tr("Send to")} example="name@example.org" required />
            <TextField {...at} name="server" label={tr("Mail server")} example="smtp.example.org" required />
            <label className="field">
              <span className="field-label">{tr("Encryption")}</span>
              <select
                className="field-input"
                value={fields.security || "starttls"}
                onChange={(event) => set("security", event.target.value)}
              >
                <option value="starttls">{tr("STARTTLS, port 587")}</option>
                <option value="ssl">{tr("TLS, port 465")}</option>
                <option value="none">{tr("None, port 25 (no password)")}</option>
              </select>
            </label>
            <TextField {...at} name="port" label={tr("Port (optional)")} hint={tr("Only if yours is a different one.")} />
            <TextField {...at} name="user" label={tr("User name")} />
            <TextField {...at} name="password" label={tr("Password")} secret />
            <TextField {...at} name="from" label={tr("Sender (optional)")} hint={tr("Empty: the address it goes to.")} />
          </div>
        </>
      );
    case "home_assistant":
      return (
        <>
          <p className="set-hint">
            {tr("In Home Assistant, open your profile, then Security, and create a long-lived access token.")}
          </p>
          <div className="field-grid">
            <TextField {...at} name="server" label={tr("Address of Home Assistant")} example="http://192.168.1.20:8123" required hint={tr("Its number in your network. localhost does not work here.")} />
            <TextField {...at} name="token" label={tr("Access token")} secret required />
            <TextField {...at} name="service" label={tr("Action (optional)")} example="notify.mobile_app_my_phone" hint={tr("Sends to that phone. Empty: the message appears inside Home Assistant.")} />
          </div>
        </>
      );
    case "discord":
      return (
        <>
          <p className="set-hint">
            {tr("In Discord, open the settings of a channel only you can see, then Integrations, Webhooks, New webhook, and copy its URL.")}
          </p>
          <TextField {...at} name="webhook" label={tr("Webhook URL")} secret required />
        </>
      );
    case "other":
      return (
        <>
          <p className="set-hint">
            {tr("One line that holds the service, its server and your password for it. The guide below shows how to write it.")}
          </p>
          <TextField {...at} name="address" label={tr("Address")} secret required />
        </>
      );
    default:
      return null;
  }
}
