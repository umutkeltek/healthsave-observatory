# Messages from your server

Your Observatory can write to you, so you do not have to remember to open it. It
sends three things, and each has its own switch:

- **One note a week**, on the day and hour you pick (Sunday 18:00 at the start).
  How many days arrived, which device sent less than it usually does, how many
  things left your usual range, and where a running habit test stands. Twelve
  lines at most, written by fixed rules. No AI.
- **A reminder when your phone stops sending.** Once each time it stops, while
  the missing days can still be sent. It watches the app that sent last: HealthSave
  or [Health Auto Export](capture/health-auto-export.md).
- **A line on the day a habit test changes sides**, so you know what to do today.

Nothing else is ever sent, and nothing at all until you choose where it goes.

A note looks like this:

```text
Your week, Dec 14 to 20
All 7 days arrived.
2 things left your usual range this week.
Your dashboard: http://192.168.1.20:4173
```

## What is in a message

A message passes through the service you choose, and that service can read it.
So **Include numbers** is off at the start. A message then says how many things
left your usual range, but not which ones, and it leaves out the names you gave a
device or a habit. Switch it on and the note names each finding with its
value.

The preview in Settings shows the note as it would go out today, with and
without numbers, before you set anything up.

Messages are written in English for now.

## Turn it on

1. Open **Settings → Messages** in the web dashboard.
2. Choose a service and fill in its fields. The steps for each one are below.
3. Press **Save and send a test**. If the service refuses the test, the card
   shows the service's answer.

### If the card asks for a key first

Your password or token is stored locked, and the server needs a key for that.
New installs have one. An older install gets it once, in the folder of the
installation:

```bash
docker compose exec api python -c "from auth import generate_key; print(generate_key())"
```

Put the line it prints after `HDH_TOKEN_ENC_KEY=` in the `.env` file, then run:

```bash
docker compose up -d
```

If you installed in another way, such as an app catalog on a NAS, set
`HDH_TOKEN_ENC_KEY` as an environment variable for both the `api` and the
`worker` container.

Keep the key. If it changes, the server can no longer open what it stored, and
the card asks you to set up the destination again.

## Services

"Server" below always means the address as seen from your Observatory server.
`localhost` does not work, because inside the container it means the container
itself. Names that end in `.local` often do not work either. Use the number of
the machine in your network, like `192.168.1.20`.

### ntfy

A free app that shows messages on your phone. It needs no account.

1. Install the **ntfy** app on your phone.
2. In Settings → Messages choose **ntfy**. A topic with a random name is already
   filled in.
3. In the app, press **+** and subscribe to exactly that topic.
4. Press **Save and send a test**.

On the public server `ntfy.sh`, whoever knows the topic can read it. Keep a name
nobody can guess. If you run your own ntfy server, type its address under
**Server**, and an access token if the topic is locked.

### Telegram

A bot of your own writes to you.

1. In Telegram, open a chat with **@BotFather** and send `/newbot`. Choose a
   name. It answers with a token like `123456789:AA…`.
2. Open the chat with your new bot and send it any message. A bot may not write
   to you before you write to it.
3. Open this address in a browser, with your token in it:
   `https://api.telegram.org/bot<token>/getUpdates`. In the answer, find
   `"chat":{"id":` and copy the number after it.
4. In Settings → Messages choose **Telegram**, paste the token and the chat
   number, and press **Save and send a test**.

### E-mail

Your server sends through the mail account you already have.

1. Find the settings for outgoing mail (SMTP) of your provider.

   | Provider | Mail server | Encryption | User name |
   |---|---|---|---|
   | Gmail | `smtp.gmail.com` | STARTTLS, port 587 | your Gmail address |
   | iCloud Mail | `smtp.mail.me.com` | STARTTLS, port 587 | your iCloud Mail address |

2. Gmail and iCloud do not take your usual password here. Create an **app
   password** in the security settings of the account and use that one.
3. In Settings → Messages choose **E-mail**, fill in the fields, and press
   **Save and send a test**.

A password is only sent over an encrypted connection. A mail server in your own
network that needs no password can use **None, port 25**.

### Home Assistant

The message appears on the phone that has the Home Assistant app.

1. In Home Assistant, open your profile (your name, bottom left), then
   **Security**, and under **Long-lived access tokens** create a token. It is
   shown only once.
2. Find the name of your phone's action: **Developer tools → Actions**, type
   `notify.mobile_app` and copy the one with your phone's name.
3. In Settings → Messages choose **Home Assistant**, type its address, like
   `http://192.168.1.20:8123`, and paste the token and the action.
4. Press **Save and send a test**.

Leave the action empty and the message appears inside Home Assistant, under
Notifications.

### Discord

1. Make a channel that only you can see. Open its settings, then
   **Integrations → Webhooks → New webhook**, and copy the webhook URL.
2. In Settings → Messages choose **Discord**, paste the URL, and press **Save
   and send a test**.

### Another address

For other services you write one line, in the form the
[Apprise](https://github.com/caronc/apprise/wiki) project uses:

| Service | Address |
|---|---|
| Gotify | `gotifys://gotify.example.org/<token>` |
| Pushover | `pover://<user key>@<app token>` |
| Slack | `slack://<token A>/<token B>/<token C>` |
| Matrix | `matrixs://<user>:<password>@matrix.example.org/!<room>:example.org` |
| Signal, through your own signal-cli-rest-api | `signal://192.168.1.20:8080/<from number>/<to number>` |
| Your own program, as JSON | `json://192.168.1.20:8080/<path>` |

Also accepted: `bark`, `gchat`, `mmost`, `nctalk`, `pbul`, `rocket`, `threema`,
`workflows` and `zulip`, and the form Apprise uses for the five services above.
A name that ends in `s`, like `gotifys` or `jsons`, uses HTTPS. Other kinds of
address are refused: some of them can run programs or read files.

Inside a password or a name, write these signs as codes: space `%20`, `#` `%23`,
`/` `%2F`, `;` `%3B`, `?` `%3F`, `@` `%40`, `\` `%5C`.

## When a message does not arrive

When the service refuses the message or cannot be reached, the server tries five
times within a day. Between the tries it waits 10 minutes, 1 hour, 4 hours and 12
hours. After that it stops, and Today and Settings → Messages say so, with the
answer the service gave. The next weekly note goes out as usual. The habit line is
only tried on its own day.

A message that may have arrived is not sent again. That is so when the service
may have taken it but gave no answer in time, when only some of several places took
it, and when your server was stopped while it was sending. If the server was off at
the hour of the note, the note goes out when it starts again, up to a day later.

The answer of a habit test does not get lost with a note. If it comes after the
hour of the note, or if no note could deliver it, the next weekly note tells it,
up to 30 days after the test ended. An answer that a note delivered is not told
again. Only when a note may have arrived and the service did not confirm it, the
next note tells the answer once more.

## Turn it off

- **One kind of message:** switch it off in Settings → Messages and press
  **Save**.
- **Everything:** press **Remove** next to the destination. The server deletes
  the stored address, password and token, and sends nothing more.

The service may keep the messages it already delivered. Delete those there, and
delete the bot, webhook or token you made for the server.

## See also

- [Privacy & egress](concepts/privacy-and-egress.md)
- [Security model](operations/security.md)
- [Home Assistant & MQTT](integrations/home-assistant.md), to publish readings as
  sensors
