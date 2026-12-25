# Connect HealthSave

The easiest way to push Apple Health data into HealthSave Observatory is the [**HealthSave** iOS app](https://apps.apple.com/app/id6759843047).

HealthSave expects a **base server URL** and appends API paths itself.

On Android, sending to a server needs HealthSave Pro and an https:// address; setup and the connection test are free: [Android Health Connect](capture/android-health-connect.md). The steps below are for the iPhone.

## Pair The App

With the QR code:

1. On the server, run `./healthsave pair` from the Observatory checkout. It prints the server URL, the API key and a QR code. The dashboard shows the same code under **Settings → Pair a phone with this server**.
2. Scan the QR code with the iPhone Camera. HealthSave opens **Server Sync** with the URL and key filled in.
3. Tap **Sync Latest Changes** to send the last 7 days. To send your whole history, tap **Backfill Past Data** (needs Pro).

By typing it in:

1. Open **HealthSave → Settings → Server Sync**.
2. Set **Server URL** to the backend URL printed by `./healthsave pair`, for example `http://<server-lan-ip>:8000`.
3. Set the **API key** that `./healthsave pair` prints. Setup generates one, and the server refuses requests without it.
4. Tap **Sync Latest Changes**.

Use the backend's LAN IP when syncing from the phone. Running `./healthsave doctor` from the checkout prints the exact URL to paste into the app.

## If Test Connection Fails

| What the app shows | What to do |
|---|---|
| `Server reached, but /api/health didn't return JSON.` | The Server URL leads to the web dashboard, not the API. The dashboard answers `/api/health` with plain text `ok`; the API answers `{"status":"ok"}`. Use the API address instead: `http://<server-lan-ip>:8000` at home, or `https://healthsave-observatory.<tailnet>.ts.net:8443` with [Tailscale](operations/remote-access.md) (the address without `:8443` is the dashboard). On the TrueNAS app, use the **API Port** (default 30662), not the WebUI Port (default 30661). Behind your own [reverse proxy](operations/reverse-proxy.md), send the hostname to the API. Or run `./healthsave pair` and scan the code. |

## Free and Pro

Observatory is free. In the HealthSave app, HealthSave Pro is a one-time purchase, [$24.99 in the US](https://healthsave.app/pricing/?utm_source=github-observatory), with no subscription.

| In the app | Without Pro | With Pro |
|---|---|---|
| Send the last 7 days by hand (**Sync Latest Changes**) | Yes, any time | Yes, any time |
| Send your whole history (**Backfill Past Data**) | No. The button shows the Pro offer | Yes, any time |
| Open **Settings → Server Sync** and change the address or key | Yes | Yes |
| Automatic sync: in the background, and each time you open the app | No | Yes. iOS decides when background work runs, so it can be hours late |
| Sync alerts when sending stops | No | Yes |
| Home Assistant sensors from the app | No | Yes |
| What is sent | Your Data Scope choice, same as Pro | Your Data Scope choice |

Is **Settings → Server Sync** closed to you without Pro? Update the app: it opens for everyone from HealthSave 1.9.10 (November 2026).

### Keep every day without Pro

A send carries today and the 6 days before it. Today is not over yet, so a day is complete on your server only when you send again after it ended. **Send at least every 6 days and no day goes missing.**

An example. You send on Monday evening:

| Your next send | What it carries | Result |
|---|---|---|
| Sunday, 6 days later | Monday to Sunday | The rest of Monday comes too. Nothing is missing. |
| The next Monday, 7 days later | Tuesday to Monday | The first Monday stays as it was when you sent it: what came after is missing. |

Sending more often does no harm, because the server keeps each reading once. One fixed day a week is a day too long; two fixed days, such as Sunday and Wednesday, are safe.

Installed HealthSave before version 1.9.8? Sending by hand works as it did for you: the screen the QR code opens also sends your whole history without Pro.

## Building Another Client?

The batch ingest endpoint is:

```text
http://<server-lan-ip>:8000/api/apple/batch
```

This is the **frozen v1 compatibility contract**. Match it exactly or the existing app compatibility path will break. The full request/response contract, including the exact `/api/apple/status` shape the iOS app parses directly, is documented in [v1 Apple contract](api/v1-apple-contract.md).
