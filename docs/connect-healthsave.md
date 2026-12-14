# Connect HealthSave

The easiest way to push Apple Health data into HealthSave Observatory is the [**HealthSave** iOS app](https://apps.apple.com/app/id6759843047).

HealthSave expects a **base server URL** and appends API paths itself.

## Pair The App

With the QR code (sending the last 7 days works without Pro):

1. On the server, run `./healthsave pair` from the Observatory checkout. It prints the server URL and API key. If a QR code is missing, install `qrencode` on the server and run the command again.
2. Scan the QR code with the iPhone Camera. HealthSave opens **Server Sync** with the URL and key filled in.
3. Tap **Sync Latest Changes** to send the last 7 days. To send your whole history, tap **Backfill Past Data** (needs Pro).

By typing it in (needs Pro):

1. Open **HealthSave -> Settings -> Server Sync**.
2. Set **Server URL** to the backend URL printed by `./healthsave pair`, for example `http://<server-lan-ip>:8000`.
3. Set the **API key** that `./healthsave pair` prints. Setup generates one, and the server refuses requests without it.
4. Tap **Sync Latest Changes**.

Use the backend's LAN IP when syncing from the phone. Running `./healthsave doctor` from the checkout prints the exact URL to paste into the app.

## If Test Connection Fails

| What the app shows | What to do |
|---|---|
| `Server reached, but /api/health didn't return JSON.` | The Server URL leads to the web dashboard, not the API. The dashboard answers `/api/health` with plain text `ok`; the API answers `{"status":"ok"}`. Use the API address instead: `http://<server-lan-ip>:8000` at home, or `https://healthsave-observatory.<tailnet>.ts.net:8443` with [Tailscale](operations/remote-access.md) (the address without `:8443` is the dashboard). On the TrueNAS app, use the **API Port** (default 30662), not the WebUI Port (default 30661). Behind your own [reverse proxy](operations/reverse-proxy.md), send the hostname to the API. Or run `./healthsave pair` and scan the code. |

## Free and Pro

Observatory is free. In the HealthSave app, HealthSave Pro is a one-time purchase (no subscription).

| In the app | Without Pro | With Pro |
|---|---|---|
| Send the last 7 days by hand (**Sync Latest Changes**) | Yes, on the Server Sync screen that opens after you scan the pairing QR code. To send again later, scan the code again | Yes, any time |
| Send your whole history (**Backfill Past Data**) | No. The button shows the Pro offer | Yes, any time |
| Open **Settings -> Server Sync** | Shows the Pro offer | Yes |
| Automatic sync: in the background, and each time you open the app | No | Yes. iOS decides when background work runs, so it can be hours late |
| Sync alerts when sending stops | No | Yes |
| Home Assistant sensors from the app | No | Yes |
| What is sent | Your Data Scope choice, same as Pro | Your Data Scope choice |

Installed HealthSave before version 1.9.8? Sending by hand works as it did for you: the screen the QR code opens also sends your whole history without Pro.

## Building Another Client?

The batch ingest endpoint is:

```text
http://<server-lan-ip>:8000/api/apple/batch
```

This is the **frozen v1 compatibility contract**. Match it exactly or the existing app compatibility path will break. The full request/response contract, including the exact `/api/apple/status` shape the iOS app parses directly, is documented in [v1 Apple contract](api/v1-apple-contract.md).
