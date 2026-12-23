# Apple Health without a cloud

Yes, you can take your Apple Health data out without giving it to a company. Choose by what you want to do with it.

| You want | Use | Where your data goes |
|---|---|---|
| **One complete copy, now and then** | Apple's own export: in the Health app, tap your picture, then **Export All Health Data** | A ZIP file with one large XML file, where you save it |
| **Files you can open in a spreadsheet** | The [HealthSave](https://apps.apple.com/app/apple-store/id6759843047?pt=127599056&ct=github-observatory&mt=8) app on the iPhone: CSV or JSON, up to 7 days at a time for free, longer with Pro | A file on your phone, or where you save it |
| **All of it in one place, with charts, kept up to date** | HealthSave and Observatory, this repository | From your phone to a computer you own |

HealthSave has no account, and the iPhone app collects nothing about you ([privacy policy](https://healthsave.app/privacy.html?utm_source=github-observatory)). Apple's XML file is hard to read by itself; [this converter](https://healthsave.app/tools/health-export-to-csv/?utm_source=github-observatory) turns it into CSV inside your browser, without uploading it.

## Your own server

You need a computer that stays on, with Docker. A small one is enough: 2 processor cores and 4 GB of memory.

```bash
curl -fsSL https://raw.githubusercontent.com/umutkeltek/healthsave-observatory/main/install.sh | bash -s -- --basic --lan
```

Scan the QR code it prints with the iPhone and tap **Sync Latest Changes**. The last 7 days go from the phone to that computer over your own Wi-Fi. This is free. Your whole history and automatic sending need Pro, one payment of [$24.99 in the US](https://healthsave.app/pricing/?utm_source=github-observatory).

You can then look at it in the [web dashboard](../surfaces/observatory-web.md), in [Grafana](apple-health-grafana.md), in [Home Assistant](apple-health-home-assistant.md), or from [your own program](apple-health-api-webhook.md).

## What the server contacts by itself

Nothing. With the settings of a new install it opens no connection to the internet: no usage reports, no update check, no licence check. It uses the internet only when you ask it to:

| When you | It contacts |
|---|---|
| install or update | GitHub, for the program |
| connect a wearable that has its own cloud, such as Whoop | that company |
| add genetic data | the public ClinVar files. Your data is not sent |
| choose a cloud AI for the written brief | that AI provider, with findings only, never raw readings. Off until you agree |
| switch on [messages](../messages.md) | the service you chose for them, such as ntfy or your mail account. No health numbers unless you ask for them |
| set up Tailscale, off-site backups or another route | the service you chose |

You can check this yourself: after the install, block the computer's internet access in your router. The dashboard, the findings and the sending from your phone at home keep working.

## Away from home

Do not open a port on your router. The [Tailscale layer](../operations/remote-access.md) gives your phone a private, encrypted way to the server. Without it, readings wait on the phone until you are home again, and nothing is lost.

## Keep a copy

If only you have the data, only you can lose it. `./healthsave backup` writes the database and the settings into one file. Copy that file to a second disk. See [Backup and migrations](../operations/backup-and-migrations.md).

More: [Privacy and what can leave the server](../concepts/privacy-and-egress.md) · [Security](../operations/security.md)
