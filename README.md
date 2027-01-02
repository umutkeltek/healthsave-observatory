<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/github/hero-dark.png">
    <img src="docs/assets/github/hero-light.png" alt="HealthSave Observatory: Apple Health data on your own server" width="760">
  </picture>
</p>

<h3 align="center">Your Apple Health data, on a server you own.</h3>

<p align="center">
  HealthSave Observatory receives Apple Health data from the <a href="https://apps.apple.com/app/apple-store/id6759843047?pt=127599056&amp;ct=github-observatory&amp;mt=8">HealthSave</a> iPhone app and stores it in PostgreSQL on your own server.<br>
  You get a web dashboard, a REST API, Grafana dashboards and MQTT sensors for Home Assistant.<br>
  No HealthSave account. Nothing leaves your server unless you choose.
</p>

<p align="center">
  <b>Guides:</b>
  <a href="docs/guides/apple-health-home-assistant.md">Apple Health in Home Assistant</a> &nbsp;·&nbsp;
  <a href="docs/guides/apple-health-grafana.md">Apple Health in Grafana or InfluxDB</a> &nbsp;·&nbsp;
  <a href="docs/guides/apple-health-api-webhook.md">Apple Health API and webhook</a> &nbsp;·&nbsp;
  <a href="docs/guides/apple-health-without-a-cloud.md">Apple Health without a cloud</a>
</p>

<p align="center">
  On Android? HealthSave for Android reads Health Connect and is in a closed test on Google Play that anyone can join, in two steps: <a href="https://groups.google.com/g/healthsave-test">join the test group</a> with your Google Play account, then <a href="https://play.google.com/apps/testing/com.healthsave.android">tap “Become a tester”</a>. Pro is a separate purchase on each store.
</p>

<p align="center">
  <a href="https://github.com/umutkeltek/healthsave-observatory/releases/latest"><img src="https://img.shields.io/github/v/release/umutkeltek/healthsave-observatory?style=for-the-badge&label=Release&color=111318" alt="Latest release"></a>
  <a href="https://github.com/umutkeltek/healthsave-observatory/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/umutkeltek/healthsave-observatory/ci.yml?style=for-the-badge&label=CI&logo=githubactions&logoColor=white&color=111318" alt="CI"></a>
  <a href="LICENSING.md"><img src="https://img.shields.io/badge/License-Elastic%202.0-111318?style=for-the-badge" alt="License: Elastic 2.0"></a>
  <a href="docs/operations/deployment.md"><img src="https://img.shields.io/badge/Docker-amd64%20%C2%B7%20arm64-111318?style=for-the-badge&logo=docker&logoColor=2496ED" alt="Docker images for amd64 and arm64"></a>
  <a href="https://apps.apple.com/app/apple-store/id6759843047?pt=127599056&amp;ct=github-observatory&amp;mt=8"><img src="https://img.shields.io/badge/Download%20on%20the-App%20Store-0D96F6?style=for-the-badge&logo=apple&logoColor=white" alt="Download HealthSave on the App Store"></a>
</p>

<p align="center">
  <a href="#quick-start"><b>Quick start</b></a> &nbsp;·&nbsp;
  <a href="#a-look-around"><b>Tour</b></a> &nbsp;·&nbsp;
  <a href="#whats-inside"><b>What's inside</b></a> &nbsp;·&nbsp;
  <a href="#how-it-works"><b>How it works</b></a> &nbsp;·&nbsp;
  <a href="#privacy"><b>Privacy</b></a> &nbsp;·&nbsp;
  <a href="#setup"><b>Setup</b></a> &nbsp;·&nbsp;
  <a href="#documentation"><b>Docs</b></a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/hero-today-dark.png">
    <img src="docs/assets/readme/hero-today-light.png" alt="The Today screen: a recovery score of 69 marked Steady, and the latest sleep, resting heart rate, HRV, respiratory rate, steps and active energy readings, each with a small chart" width="100%">
  </picture>
</p>

## Why Observatory

<table>
  <tr>
    <td width="33%" valign="top">
      <b>Yours to keep</b><br><br>
      Your readings live in a database on your own machine: a laptop, a NAS, a mini PC or a home server. There is no HealthSave account and no cloud service in between.
    </td>
    <td width="33%" valign="top">
      <b>Read against you</b><br><br>
      Each number is compared with your own recent history, not with a population average. Every finding shows the data and the calculation behind it.
    </td>
    <td width="33%" valign="top">
      <b>Nothing blended</b><br><br>
      Readings from two devices are never averaged into one number. Days with no data show as gaps instead of being filled in.
    </td>
  </tr>
</table>

## Free, with one optional paid plan

Everything in this repository is free to run, including backup, restore and updates, and nothing free will move behind a licence.

If you want your backups looked after, **Observatory Care** costs $99 a year or $9 a month. It adds encrypted backups on a schedule, copied to storage you choose (a NAS, S3 or Backblaze B2, through rclone), restore drills that prove a backup opens, and a one-command rollback after an update. The backups never reach HealthSave, and the licence is checked on your own server, offline. [See Care](https://healthsave.app/pricing/?utm_source=observatory_readme#care) · [What it adds](docs/operations/observatory-care.md)

## Quick start

**Using a home server dashboard?** [Start from one Compose file](docs/one-file-install.md) on a trusted home network. Open the dashboard immediately to choose the first password and pair your iPhone.

You need a computer that stays on, with [Docker](https://docs.docker.com/get-started/get-docker/) running. macOS, Linux and Windows through WSL2 work. Paste this into its terminal:

```bash
curl -fsSL https://raw.githubusercontent.com/umutkeltek/healthsave-observatory/main/install.sh | bash -s -- --basic --lan
```

It installs the newest release in `~/healthsave-observatory`, makes your passwords and key, and starts everything. The download is about 1.2 GB: under two minutes on a fast line, about five at 50 Mbit/s. When it is done:

1. **Open the dashboard** at the address it prints, on any computer or phone at home, and sign in with the password it prints.
2. **Scan the QR code it prints** with the iPhone Camera. The [HealthSave app](https://apps.apple.com/app/apple-store/id6759843047?pt=127599056&ct=github-observatory&mt=8) (install it first) opens with your server's address and key filled in. `./healthsave pair` in that folder shows the password and the code again.
3. **Tap Sync Latest Changes** in the app. It sends the last 7 days to your server.

**Want to look around first?** You need no iPhone for that. Sign in and choose **Explore demo** on Today, or add `/demo` to the dashboard's address, for example `http://192.168.1.20:4173/demo`. It shows made-up readings and adds nothing to your data.

`--lan` lets the other devices on your home network open the dashboard, behind the password. Leave it out and only the server itself can; [change it any time](#open-the-dashboard-from-another-device). Leave out both options and you get a menu instead. Other ways to install, and what the machine needs, are under [Setup](#setup).

**What it costs.** Observatory is free, and so is sending your data by hand: open **Settings → Server Sync** in the app and tap **Sync Latest Changes** whenever you like. Each send carries today and the 6 days before it, so if you send at least every 6 days, no day goes missing ([example](docs/connect-healthsave.md#keep-every-day-without-pro)). Your whole history and automatic sync need HealthSave Pro, a one-time purchase in the app: [$24.99 in the US](https://healthsave.app/pricing/?utm_source=github-observatory), no subscription.

## A look around

<table>
  <tr>
    <td width="50%" valign="top">
      <b>Sleep</b><br>
      Every night by stage, with consistency, efficiency and sleep debt.<br><br>
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/sleep-dark.png">
        <img src="docs/assets/readme/sleep-light.png" alt="Sleep screen: last night 7 h 27 min by stage, with consistency, sleep debt, efficiency and a 30-day duration trend">
      </picture>
    </td>
    <td width="50%" valign="top">
      <b>Activity</b><br>
      Steps, exercise, energy and walking heart rate next to your 7-day average.<br><br>
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/activity-dark.png">
        <img src="docs/assets/readme/activity-light.png" alt="Activity screen: steps, exercise minutes, active energy, resting and walking heart rate, the gap between the two in percent, and a 30-day steps chart">
      </picture>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <b>Blood tests</b><br>
      Each marker against the range your lab printed and your own past results. Two labs stay side by side.<br><br>
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/labs-dark.png">
        <img src="docs/assets/readme/labs-light.png" alt="Labs screen: ferritin, hemoglobin, HbA1c and CRP results, each with its lab range, and a ferritin history across two labs">
      </picture>
    </td>
    <td width="50%" valign="top">
      <b>Year in Health</b><br>
      A year on one page: which days hold data, and which devices sent it. The share card shows no personal numbers unless you add them.<br><br>
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/year-dark.png">
        <img src="docs/assets/readme/year-light.png" alt="Year in Health screen: 312 of 319 days with data from 4 sources, a month-by-month calendar, and the round 2026 share card">
      </picture>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <b>Findings</b><br>
      Trends, outliers and links between signals, computed from your data, each with its numbers and limits.<br><br>
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/findings-dark.png">
        <img src="docs/assets/readme/findings-light.png" alt="Findings screen: HRV trending up over 30 days with effect size and significance, and steps moving with active energy over 90 days">
      </picture>
    </td>
    <td width="50%" valign="top">
      <b>Privacy</b><br>
      What stays on the server, what may leave it, and why.<br><br>
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/privacy-dark.png">
        <img src="docs/assets/readme/privacy-light.png" alt="Privacy screen: raw observations blocked, cloud egress off, prompt redaction on, and each data class with its rule">
      </picture>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <b>Explore</b><br>
      Build your own panels from any signals, then save the view or pin it to Today.<br><br>
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/explore-dark.png">
        <img src="docs/assets/readme/explore-light.png" alt="Explore screen: four chart panels for HRV, resting heart rate, walking metrics, and steps with exercise minutes">
      </picture>
    </td>
    <td width="50%" valign="top">
      <b>Compare</b><br>
      Two periods, sources or devices side by side, each kept as its own series.<br><br>
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/compare-dark.png">
        <img src="docs/assets/readme/compare-light.png" alt="Compare screen: heart rate for the last 30 days against the 30 days before">
      </picture>
    </td>
  </tr>
</table>

**On your phone, too.** Every screen works at phone width, in light and dark.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/phones-dark.png">
    <img src="docs/assets/readme/phones-light.png" alt="Today, Sleep, Labs and Year in Health on a phone-sized screen" width="100%">
  </picture>
</p>

<sub>All screenshots use a synthetic year made by <code>scripts/seed_synthetic_year.py</code>. None of it is a real person's data.</sub>

## What's inside

### Screens

| Group | Screens |
|---|---|
| **Essentials** | Today · Sleep · Activity · Labs · Findings · Data · Sources · Privacy |
| **Analyze** | Explore · Genetics · Library · Compare · Relationships · Experiments · Timeline · Year in Health · Health Age |
| **Manage** | Integrations · Intelligence (the optional AI brief) · Settings |

Press <kbd>⌘</kbd> <kbd>K</kbd> (<kbd>Ctrl</kbd> <kbd>K</kbd> elsewhere) to jump to a screen or to any of about 190 signals.

### Data in

| Source | How it connects | Status |
|---|---|---|
| **Apple Health**: Apple Watch, iPhone, and apps that write to it, such as Oura, Withings and many Garmin watches | [HealthSave](https://apps.apple.com/app/apple-store/id6759843047?pt=127599056&ct=github-observatory&mt=8) iPhone app | Ready |
| **Apple Health**, sent by the app Health Auto Export | Its REST API automation ([guide](docs/capture/health-auto-export.md)) | Ready |
| **Whoop**, **Amazfit / Zepp** | Direct plugins ([guide](docs/capture/plugins-whoop-amazfit.md)) | Early |
| **Garmin Connect**, **Samsung / Huawei Health** | File importers ([guide](docs/capture/importers-garmin-samsung.md)) | Ready |
| **Polar**, **Google Health** | Direct plugins ([`plugins/sources`](plugins/sources)) | Experimental |
| **Blood tests** | `healthsave labs import FILE.csv` ([guide](docs/capture/labs-csv.md)); CSV and PDF upload with review in the web app | Ready |
| **Genetic evidence**: 23andMe or Ancestry TXT/TSV, VCF | Matched against public ClinVar data on your own server ([guide](docs/capture/genetic-evidence.md)) | Ready |
| **Android Health Connect** | HealthSave for Android; your server needs an https:// address ([guide](docs/capture/android-health-connect.md)) | Closed test, open to join (steps at the top) |
| **Any device, signed webhook** | Generic ingest API ([roadmap](docs/capture/roadmap-android-webhooks.md)) | Planned |

### Data out, only where you send it

- **Your own AI.** In the Observatory folder on your server (`~/healthsave-observatory` if you followed Quick start), `./healthsave mcp` prints one line that connects Claude Code or Claude Desktop to your server, read-only. Ask "how did I sleep this year?" and it answers from your record. See [Give your AI a body](docs/mcp.md). The connector is also listed on [Glama](https://glama.ai/mcp/servers/umutkeltek/healthsave-observatory).
- **Home Assistant and MQTT.** Publish the signals you pick as sensors. See [Apple Health in Home Assistant](docs/guides/apple-health-home-assistant.md).
- **Messages to you.** One note a week, a reminder when your phone stops sending, and a line on the day a habit test changes sides, to ntfy, Telegram, e-mail, Home Assistant or Discord. Off until you choose where they go. See [Messages](docs/messages.md).
- **Grafana.** Bundled, for your own SQL charts, or use the Grafana you already have. See [Apple Health in Grafana](docs/guides/apple-health-grafana.md).
- **API and export.** A read API under `/api/v2`, plus CSV and JSON export. See [API](docs/api/index.md).
- **A weekly brief, if you want one.** A local model (Ollama) can summarize findings that were already computed. A cloud model is used only if you turn it on and agree, and it receives derived findings only. See [Local LLM](docs/operations/local-llm.md).

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/how-it-works-dark.png">
    <img src="docs/assets/readme/how-it-works-light.png" alt="How it works: the HealthSave iPhone app and other wearables and files send data to the API on your server. The API stores it in TimescaleDB, one record with each device kept apart. A worker reads it, computes findings with plain statistics and writes them back; an optional local AI writes the brief. Observatory web and Grafana read the record. Home Assistant or MQTT, your AI client over MCP, and a cloud AI that gets derived findings only with your consent are reached only if you set them up." width="100%">
  </picture>
</p>

The API stores every reading with the device it came from. The worker computes findings with plain statistics: trends, outliers, links between signals, and a recovery score. No AI model is needed for any of it. The web app, Grafana and the routes you add all read from that one record.

## Privacy

| What | Where it goes |
|---|---|
| **Raw readings** | Stay in your database. The AI brief never receives them, local or cloud. |
| **Findings and summaries** | Computed on your server. A cloud model sees them only if you turn cloud narration on and agree, and the prompt is redacted first. The Privacy screen lists what left and why. |
| **Home Assistant, MQTT, exports, MCP** | Only the routes you set up, to the places you choose. |
| **Messages to you** | Only to the service you choose. A message holds no value from your readings unless you switch on "Include numbers". |
| **HealthSave's own servers** | Never receive your health data. Observatory needs no HealthSave account and has no analytics. |

More detail: [Privacy and egress](docs/concepts/privacy-and-egress.md) and [Security](docs/operations/security.md).

The iPhone app also works without Observatory. Its dashboard, trends, and CSV, JSON and PDF export need no server, and it can write Home Assistant sensors directly. See [healthsave.app](https://healthsave.app/?utm_source=github-observatory).

## Setup

### Requirements

- Docker with Compose v2, installed and running. Docker Desktop includes both; on Linux, [Docker Engine](https://docs.docker.com/engine/install/) does.
- macOS, Linux, or Windows through WSL2. On Windows, install Docker Desktop and turn on WSL integration for your Linux distro.
- **Memory:** about 620 MB in use after an hour. A machine with 2 CPU cores and 4 GB is comfortable; only a local AI model needs more.
- **Disk:** plan 10 GB. The programs take 3.3 to 5.2 GB, depending on your Docker version; your data and backups come on top.
- `git`, for `./healthsave update`. The installer works without it.
- No Node.js and no Python.

Pre-built images for `linux/amd64` and `linux/arm64` are signed with cosign. It runs on a laptop, a VM, a NAS, a Proxmox VM or a home server; see [Deployment](docs/operations/deployment.md).

### Install

The command in [Quick start](#quick-start) sets everything up without questions. To choose passwords, a local AI model or optional layers yourself, leave its options out and the installer opens a menu:

```bash
curl -fsSL https://raw.githubusercontent.com/umutkeltek/healthsave-observatory/main/install.sh | bash
```

Windows PowerShell (hands off to WSL2):

```powershell
irm https://raw.githubusercontent.com/umutkeltek/healthsave-observatory/main/install.ps1 | iex
```

With Node.js and git, for Basic setup without questions:

```bash
npx -y healthsave@0.1.5 setup basic --ref v1.11.0 --dir "$HOME/healthsave-observatory" --no-input
```

From a checkout:

```bash
git clone https://github.com/umutkeltek/healthsave-observatory.git
cd healthsave-observatory
./healthsave onboard
```

The shell and PowerShell installers and `./healthsave onboard` open the same control center. Use the arrow keys and Enter for setup, starting and stopping the stack, optional layers, checks, logs, and installing the CLI.

- **Basic setup** (recommended first). Generates passwords and an API key, writes `.env`, creates `config.yaml` with local analysis on (anomalies, trends, correlations and recovery; no AI model needed), and starts the default services.
- **Advanced setup.** Lets you choose the passwords, the API key, a local AI model (Ollama) and the optional layers. It checks your RAM and GPU and suggests a model.

Running setup again keeps your existing `.env` and `config.yaml` values.

### What runs

| Service | What it does | Address |
|---|---|---|
| Observatory web | The dashboard | `http://localhost:4173` |
| API | Receives syncs from the iPhone app; serves the read API | `http://<server>:8000` |
| Database | TimescaleDB, the one record | local only |
| Worker | Computes findings from stored readings | n/a |
| Grafana | Bundled SQL charts | `http://localhost:3000` |

Optional layers stay off until you turn them on: local AI (`healthsave up --ai`), agents (`--agents`), an MQTT broker (`--mqtt`) and the Home Assistant bridge (`--home-assistant`).

### Open the dashboard from another device

The dashboard shows health data, so at first only the server itself can open it, unless you installed with `--lan`. From your Observatory checkout:

```bash
./healthsave lan on      # other devices at home can open it, with the password; prints the address
./healthsave lan off     # only this machine again
./healthsave lan status  # who can open it now
```

At home this is plain HTTP. Never forward port 4173 on your router; for access from outside use [Tailscale](docs/operations/remote-access.md), which opens no port.

### Connect the iPhone app

Run `./healthsave pair` in your Observatory checkout. It shows the server address, the API key, the dashboard password and a QR code.

- **With the QR code:** scan it with the iPhone Camera. HealthSave opens Server Sync with everything filled in.
- **By typing it in:** in HealthSave, open **Settings → Server Sync** and enter the address and the API key.

Then tap **Sync Latest Changes**. Without Pro it sends the last 7 days, as often as you like; your whole history needs Pro. [Free and Pro](docs/connect-healthsave.md#free-and-pro).

Use the server's network address, for example `http://192.168.1.20:8000`. Do not use `localhost` on the phone: there it means the phone itself. The app posts to `POST /api/apple/batch`; give it the base address only. Full guide: [Connect HealthSave](docs/connect-healthsave.md).

### Check, update, back up

From your Observatory checkout:

```bash
./healthsave doctor        # platform, config, services and addresses
./healthsave status        # what is running
./healthsave update        # move to the newest release; backs up a running database first
./healthsave backup        # database, .env and config.yaml in one file
./healthsave restore FILE  # takes a safety backup first
```

Everything above is free. [Observatory Care](docs/operations/observatory-care.md), an optional licence, adds encrypted off-site backups, restore drills and one-command rollback.

With the database stopped, `update` makes no backup. To return to the release you came from, see [Going back](UPGRADING.md#going-back).

To reach the dashboard away from home without opening a port on your router, use the Tailscale layer: [Remote access](docs/operations/remote-access.md). Behind your own proxy: [Reverse proxy](docs/operations/reverse-proxy.md).

### Remove it

`./healthsave down` only stops Observatory, with the optional services, and keeps your data. To remove everything:

```bash
cd ~/healthsave-observatory
./healthsave backup --out ~    # only if you want to keep your data
./healthsave uninstall-cli     # the healthsave command
docker compose --profile "*" down --volumes --rmi all    # the programs and ALL stored health data
cd ~ && rm -rf ~/healthsave-observatory    # the folder, its passwords and the backups inside it
```

This cannot be undone. Docker, the backup file in your home folder, and everything on your iPhone stay. After a new install, `./healthsave restore FILE` brings a backup back; then scan the pairing code again, because a new install has a new key.

<details>
<summary><b>Scripts, CI and the CLI lifecycle</b></summary>

To run the control center from your checkout, use `./healthsave onboard`. Scripts and CI can run named commands from the same folder:

```bash
set -euo pipefail
./healthsave setup basic --no-input
./healthsave doctor --json
```

- The npm command under [Install](#install) installs the checkout. Run pairing and maintenance commands from that folder.
- Put the checkout's command on your PATH with `./healthsave install-cli`, and remove it with `./healthsave uninstall-cli`.
- Uninstalling the npm package removes only the bootstrapper. Your checkout, containers, volumes, config and health data stay.
- Homebrew formula template: `packaging/homebrew/healthsave.rb.template`.
- More: [CLI distribution](docs/operations/cli-distribution.md).

</details>

## Documentation

| Start | Use | Connect | Run |
|---|---|---|---|
| [Overview](docs/overview.md) | [Observatory web](docs/surfaces/observatory-web.md) | [Capture sources](docs/capture/index.md) | [Deployment](docs/operations/deployment.md) |
| [Zero to ready](docs/zero-to-ready.md) | [Findings & Body Briefs](docs/surfaces/findings-and-body-briefs.md) | [Home Assistant & MQTT](docs/integrations/home-assistant.md) | [Backups & migrations](docs/operations/backup-and-migrations.md) |
| [Quick start](docs/quick-start.md) | [Grafana](docs/surfaces/grafana.md) | [Give your AI a body (MCP)](docs/mcp.md) | [Remote access](docs/operations/remote-access.md) |
| [Connect HealthSave](docs/connect-healthsave.md) | [Web vs Grafana](docs/surfaces/web-vs-grafana.md) | [API](docs/api/index.md) | [Participants](docs/operations/participants.md) |
| [Troubleshooting](docs/operations/troubleshooting.md) | [Privacy and egress](docs/concepts/privacy-and-egress.md) | [Local LLM](docs/operations/local-llm.md) | [Development](docs/development/dev-setup.md) |

Guides for the iPhone app, a metric reference and free in-browser tools are at **[healthsave.app](https://healthsave.app/?utm_source=github-observatory)**: [Observatory](https://healthsave.app/observatory/?utm_source=github-observatory) · [export guide](https://healthsave.app/export-health-data.html?utm_source=github-observatory) · [metric reference](https://healthsave.app/metrics/?utm_source=github-observatory) · [Apple Health XML to CSV converter](https://healthsave.app/tools/health-export-to-csv/?utm_source=github-observatory), which runs in your browser.

**Running it for a week, or stopped?** The server reports nothing about you, so please [say what you look at or what made you stop](https://github.com/umutkeltek/healthsave-observatory/issues/new?template=still-running.yml). One sentence is enough, in any language.

Contributing: [CONTRIBUTING.md](CONTRIBUTING.md) · Security reports: [SECURITY.md](SECURITY.md) · Releases: [CHANGELOG.md](CHANGELOG.md)

## License

The core server is licensed under the Elastic License 2.0: you can read, run, modify and self-host it, but not offer it to others as a hosted or managed service. The protocol, contracts and plugin SDK are licensed under Apache-2.0. See [LICENSING.md](LICENSING.md).
