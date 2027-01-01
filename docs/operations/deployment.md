# Deployment

HealthSave Observatory is a Docker Compose stack. It can run on a laptop, NUC, Mac mini, Synology NAS, Proxmox VM, or small Linux server as long as Docker Compose v2 works.

## Supported Platforms

- macOS: Docker Desktop.
- Linux: Docker Engine or Docker Desktop.
- WSL2: Docker Desktop WSL integration enabled.
- Native Windows: use WSL2 today.
- Termux: not supported because Docker Compose is required.

## Guided Setup

Recommended, for Basic setup without questions:

```bash
curl -fsSL https://raw.githubusercontent.com/umutkeltek/healthsave-observatory/main/install.sh | bash -s -- --basic --lan
```

`--lan` opens the dashboard to your home network, behind its password. Leave the options out for a menu. Other ways to install are in the [README](../../README.md#install).

From your Observatory checkout, `./healthsave onboard` opens the control center for setup, stack up/down, optional layer toggles, doctor/status, logs, verification, and local CLI installation.

## Default Stack

Basic setup starts:

- TimescaleDB on port 5432.
- FastAPI Observatory API on port 8000.
- Worker jobs for findings, summaries, and recovery.
- Observatory web on port 4173.
- Grafana on port 3000 with login `admin` and your `GRAFANA_PASSWORD`.

Advanced setup adds guided choices for database password, Grafana password, API key, and local AI/Ollama.

## Manual Checkout

```bash
git clone https://github.com/umutkeltek/healthsave-observatory.git
cd healthsave-observatory
./healthsave onboard
```

`./setup.sh` remains a compatibility wrapper. Public docs and agent instructions should use `healthsave onboard` for humans and named `healthsave ...` commands for automation.

## Manual Compose

If you do not want guided setup:

```bash
cp .env.example .env
cp config.yaml.example config.yaml
```

Edit `.env` first and set at least `DB_PASSWORD` and `GRAFANA_PASSWORD`. HealthSave does not ship guessable production default secrets.

Start the stack after secrets are set:

```bash
docker compose up -d
```

Compose pulls the release's pre-built images for `linux/amd64` and `linux/arm64` from GitHub Container Registry: `ghcr.io/umutkeltek/healthsave-observatory` (API, migrations, worker) and `ghcr.io/umutkeltek/healthsave-observatory-web`. Their tag follows the release you checked out, so `git checkout vX.Y.Z` and then `docker compose up -d` moves you to that release's images. To build from your checkout instead (development, an unreleased branch, or a host that cannot reach `ghcr.io`):

```bash
docker compose -f docker-compose.yml -f docker-compose.build.override.yml up -d --build
```

To make building the default for this checkout, `healthsave` commands included, add `COMPOSE_FILE=docker-compose.yml:docker-compose.build.override.yml` to `.env`.

The database, Grafana and Observatory web answer only on the server itself until you open them. To use the dashboard from other devices at home:

```bash
./healthsave lan on      # opens it and prints the address; ./healthsave lan off closes it
```

It sets `WEB_BIND=0.0.0.0` in `.env` and makes sure the dashboard asks for a password. For Grafana, set `GRAFANA_BIND=0.0.0.0` in `.env` and run `./healthsave up`. On Linux, Docker opens these ports past a firewall such as `ufw`.

Do not expose plain HTTP directly to the internet. For remote access without opening a port, use the optional Tailscale profile; see [Remote access without opening ports](remote-access.md). Otherwise put the API, Observatory web, and Grafana behind HTTPS with deliberate auth; see [Reverse proxy](reverse-proxy.md).

## Optional Local AI

Use Advanced setup from the control center, or run:

```bash
healthsave setup advanced
```

Manual path:

```bash
cp docker-compose.override.yml.example docker-compose.override.yml
```

Then edit `.env` and `config.yaml` for `OLLAMA_MODEL` and analysis settings. See [Local LLM](local-llm.md) for model sizing by RAM/GPU.

## Proxmox, NAS, Homelab

For a first install, use a small Debian 12 or Ubuntu 22.04+ VM. A reasonable baseline is 2 vCPU, 4 GB RAM and 10 GB of disk for ingest, TimescaleDB, API, web, and Grafana: they use about 620 MB of memory after an hour, and 3.3 to 4.8 GB of disk depending on the Docker version. Add RAM/GPU only if you want local AI briefing.

Docker-capable LXC can work, but Docker-in-LXC often needs privileged container settings. A VM is simpler for most users.

TimescaleDB is the stateful piece. Put Docker volumes on reliable storage and follow [Backups & migrations](backup-and-migrations.md).

### Backups

Backups are free and take one command each:

```bash
healthsave backup                     # one file: database, .env and config.yaml
healthsave backup --out /mnt/nas/hs   # or straight into a folder you already back up
healthsave restore FILE               # takes a safety backup of the current database first
```

The file is not encrypted and holds health data and the secrets in `.env`, so encrypt it before it leaves the machine, for example with `gpg -c FILE`. `healthsave update` takes a backup before it changes anything, if the database is running. Details: [Backups & migrations](backup-and-migrations.md).

If you would rather have this done for you, [Observatory Care](https://healthsave.app/pricing/?utm_source=observatory_deploy#care) ($99 a year or $9 a month) encrypts each backup with a passphrase that stays in your `.env`, copies it on a schedule to storage you choose through rclone, test-restores a backup into a throwaway database to prove it opens, and rolls back an update in one command. The backups go only to that storage, never to HealthSave. If you stop paying, Care commands stop 14 days after the licence ends; the server, plain backups and restoring your encrypted backups keep working. [What Care adds](observatory-care.md).

## Connect iOS App

From your Observatory checkout, run `./healthsave pair` and scan its QR code with the iPhone Camera. HealthSave opens Server Sync with the address and key filled in. You can send the last 7 days without Pro, as often as you like. To enter the settings by hand, open **Settings → Server Sync** in the app and use the LAN URL printed by `./healthsave doctor`, for example:

```text
http://<server-lan-ip>:8000
```

Do not use `localhost` from the phone. Set the API key if you configured one, then tap **Sync Latest Changes**. Automatic sync needs Pro; see [Connect HealthSave](../connect-healthsave.md#free-and-pro).

## Remove It

The commands, and what stays on your machine, are in the [README](../../README.md#remove-it).

## See Also

- [Zero To Ready](../zero-to-ready.md) - clean-machine install guide.
- [Reverse proxy](reverse-proxy.md) - HTTPS production posture.
- [Backups & migrations](backup-and-migrations.md) - database backups and upgrades.
- [Local LLM](local-llm.md) - optional Ollama briefing model.
