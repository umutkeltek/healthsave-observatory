# Apple Health on your own server, without a cloud

Yes, you can keep a copy of your Apple Health data without giving it to a company. HealthSave Observatory is a server you run yourself: the HealthSave iPhone app sends the data over your own Wi-Fi, and it stays in a PostgreSQL database on your computer. You need no account.

If you only want a copy now and then, you need no server at all. Choose by what you want to do:

| You want | Use | Where your data goes |
|---|---|---|
| **One complete copy, now and then** | Apple's own export: in the Health app, tap your picture, then **Export All Health Data** | A ZIP file with one large XML file, where you save it |
| **Files you can open in a spreadsheet** | The [HealthSave](https://apps.apple.com/app/apple-store/id6759843047?pt=127599056&ct=github-observatory&mt=8) app on the iPhone: CSV or JSON, up to 7 days at a time for free, longer with Pro | A file on your phone, or where you save it |
| **All of it in one place, with charts, kept up to date** | HealthSave and Observatory, this repository. The last 7 days are free, your whole history needs Pro | From your phone to a computer you own |

HealthSave has no account, and the iPhone app collects nothing about you ([privacy policy](https://healthsave.app/privacy.html?utm_source=github-observatory)). Apple's XML file is hard to read by itself; [this converter](https://healthsave.app/tools/health-export-to-csv/?utm_source=github-observatory) turns it into CSV inside your browser, without uploading it.

## Your own server

You need a computer that stays on, with Docker. A small one is enough: 2 processor cores and 4 GB of memory.

```bash
curl -fsSL https://raw.githubusercontent.com/umutkeltek/healthsave-observatory/main/install.sh | bash -s -- --basic --lan
```

Scan the QR code it prints with the iPhone and tap **Sync Latest Changes**. The last 7 days go from the phone to that computer over your own Wi-Fi. This is free. Your whole history and automatic sending need Pro, one payment of [$24.99 in the US](https://healthsave.app/pricing/?utm_source=github-observatory).

The installer ends with the addresses, a password for the dashboard and the QR code. On our test computer it took four and a half minutes, most of it for the download of about 1.2 GB.

You can then look at it in the [web dashboard](../surfaces/observatory-web.md), in [Grafana](apple-health-grafana.md), in [Home Assistant](apple-health-home-assistant.md), or from [your own program](apple-health-api-webhook.md).

## What the server contacts by itself

From version 1.9.10 on, nothing. With the settings of a new install it opens no connection to the internet: no usage reports, no update check, no licence check. Servers up to 1.9.9 sent technical usage reports to the maker of the database, without any readings; the [changelog](../../CHANGELOG.md) says what was in them. [Security](../operations/security.md#outbound-calls-the-stack-makes-by-itself) lists each part and names one exception, for a new TrueNAS installation.

The server uses the internet only when you ask it to:

| When you | It contacts |
|---|---|
| install or update | GitHub and Docker Hub, for the program |
| connect a wearable that has its own cloud, such as Whoop | that company |
| add genetic data | the public ClinVar files. Your data is not sent |
| choose a cloud AI for the written brief | that AI provider, with findings only, never raw readings. Off until you agree |
| switch on [messages](../messages.md) | the service you chose for them, such as ntfy or your mail account. No health numbers unless you ask for them |
| open the plugin pages in Grafana | grafana.com, for the list of plugins |
| set up Tailscale, off-site backups or another route | the service you chose |

You can check this yourself: after the install, block the computer's internet access in your router. The dashboard, the findings and the sending from your phone at home keep working.

## Away from home

Do not open a port on your router. The [Tailscale layer](../operations/remote-access.md) gives your phone a private, encrypted way to the server. Without it, readings wait on the phone until you are home again, and nothing is lost.

## Keep a copy

If only you have the data, only you can lose it. This writes the database and the settings into one file:

```bash
cd ~/healthsave-observatory
./healthsave backup
```

```text
[OK]   Backup written: backups/healthsave-backup-20261224-025549Z.tar (4.0M)
```

The file is not encrypted, and it holds your health data and your passwords. Encrypt it before you copy it to a second disk, for example with `gpg -c`. See [Backup and migrations](../operations/backup-and-migrations.md).

## If it does not work

| What you see | What to do |
|---|---|
| The installer says Docker is not installed | It has changed nothing yet. Run the commands it prints, then the install line again |
| The phone cannot reach the server | Both must be in the same network. A guest Wi-Fi often keeps devices apart |
| You closed the window with the QR code | Run `./healthsave pair` in the `healthsave-observatory` folder. It prints the code again ([more](../connect-healthsave.md)) |

## Other ways to keep it at home

| Project | What it is | Good to know |
|---|---|---|
| [apple-health-grafana](https://github.com/k0rventen/apple-health-grafana) | Turns Apple's `export.zip` into Grafana charts on your computer | Free. You repeat the export by hand for new data |
| [healthkit-relay](https://github.com/leblancfg/healthkit-relay) | Its own iPhone app sends to your server, which keeps Parquet files | MIT licence. Look on its page whether the app is in the App Store yet |
| [Home Assistant](apple-health-home-assistant.md) | Its iPhone app sends the latest values to your Home Assistant | Free. Enough for daily numbers |

Read from their pages on 24 December 2026.

More: [Privacy and what can leave the server](../concepts/privacy-and-egress.md) · [Security](../operations/security.md)

<sub>The install and the backup were run on 24 December 2026 with v1.9.3 on a fresh Debian computer, with made-up data.</sub>
