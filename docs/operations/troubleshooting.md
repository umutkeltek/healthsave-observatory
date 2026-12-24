# Troubleshooting

Most first-time problems are Docker not running, Docker lacking memory, a service failing to start, or the phone using the wrong URL.

Start with:

```bash
./healthsave doctor
./healthsave status
```

Then inspect the failing layer:

```bash
./healthsave logs api
./healthsave logs web
./healthsave logs grafana
```

## Docker Is Not Running

`doctor` reports Docker CLI, daemon, and Compose plugin separately.

- macOS: start Docker Desktop.
- Linux: start Docker Engine or Docker Desktop.
- Windows: run inside WSL2 with Docker Desktop WSL integration enabled.

## A Service Is Not Running

Use layer aliases:

```bash
./healthsave logs database
./healthsave logs api
./healthsave logs worker
./healthsave logs web
./healthsave logs grafana
```

Most first-time failures are Docker memory limits or missing config. If config is missing:

```bash
./healthsave setup basic
```

## Uploads or an Update Fail With "out of shared memory"

`./healthsave logs database` shows `out of shared memory` and `You might need to increase max_locks_per_transaction`. On the iPhone, Server Sync can show "Run Backfill Past Data to recover", or the widget says "Sync failed". This happened before 1.9.4 on servers with about five years of data or more, and readings can be missing on the server since. Run `healthsave update`, then tap **Sync Latest Changes** and **Backfill Past Data** in the iPhone app (Backfill Past Data needs HealthSave Pro if you installed HealthSave with 1.9.7 or later).

Backfill Past Data on the iPhone may not bring back all missing readings. For one kind of data, workouts for example, it can end at an entry that was deleted in Apple Health and still say that it finished. What was saved in Apple Health after that entry is not sent for that kind of data, and a second Backfill ends at the same place. We saw this in our tests on a simulator, not yet on a real iPhone. The readings stay in Apple Health on your iPhone. A repair is being tested for a coming version of the iPhone app.

If a newer version still says it, write `DB_MAX_LOCKS_PER_TRANSACTION=2048` in `.env` and run `./healthsave up`. Do not edit `docker-compose.yml`: `healthsave update` stops at an edited file. If your own `docker-compose.override.yml` sets a `command:` for `db`, that one is used instead; add `-c max_locks_per_transaction=1024` to it.

For your own PostgreSQL server or the one on TrueNAS, run the SQL line below as the database's superuser and restart the database. On TrueNAS: open **Apps**, choose HealthSave Observatory, open the shell of the `postgres` container under **Workloads**, type `psql -U healthsave`, paste the line, and then stop and start the app.

```sql
ALTER SYSTEM SET max_locks_per_transaction = 1024;
```

## A Day's Steps or Rings Stand on the Wrong Day

Before 1.9.5, a day's total from HealthSave was stored under the UTC date of your midnight. East of UTC that is the day before, and after a flight one day could replace another. The update to 1.9.5 moves the stored totals whose upload is still on the server and names the day. All others stay as they are. It writes what it did into its log:

```bash
docker compose logs migrate | grep "Day totals"
```

**To take the move back,** run this in your server's folder. It puts the old rows back, except on days that a later upload has changed:

```bash
docker compose exec db psql -U healthsave -d healthsave -c "SELECT * FROM undo_day_total_moves();"
```

**Did you go back to 1.9.4 for some time, and then update again?** 1.9.4 stores totals its old way, and the update does not run its move a second time. Run it yourself, with the API stopped so that no upload comes in between:

```bash
docker compose stop api
docker compose exec db psql -U healthsave -d healthsave -c "SELECT * FROM refile_day_totals();"
docker compose start api
```

Both commands are safe to repeat.

## App Cannot Reach Server

The HealthSave iOS app syncs to the host's LAN IP on port `8000`, not `localhost`.

Run:

```bash
./healthsave doctor
```

Use the printed iOS app URL, for example:

```text
http://<your-lan-ip>:8000
```

If you use a reverse proxy, use the `https://` hostname with no port. Check that the host firewall allows inbound `8000` on LAN, or `443` through the proxy.

## Observatory Web Or Grafana Is Not Reachable From Another Device

Observatory web and Grafana expose private health data, so they bind loopback by default.

To open the dashboard to your home network:

```bash
./healthsave lan on
```

It prints the address to open. The dashboard asks for its password first; `./healthsave pair` shows it. `./healthsave lan status` says who can open the dashboard now, and `./healthsave lan off` closes it again.

For Grafana, set `GRAFANA_BIND=0.0.0.0` in `.env` and run `./healthsave up`.

For anything beyond LAN, use a reverse proxy with HTTPS instead of binding services directly to the internet.

## Ollama Container Will Not Start

Check:

```bash
./healthsave logs ai
```

Common causes:

- not enough free RAM for the selected model
- another process using port `11434`
- local AI was partially configured manually

Use a smaller model or rerun:

```bash
./healthsave setup advanced
```

## Briefing Is Empty Or Says Not Enough Data

Check two things:

1. Has the phone synced? Open `http://your-server-ip:8000/api/apple/status`.
2. Is there enough history? The statistical engine needs roughly a day of data before useful briefings appear.

New installs usually get better results on day two.

## Change Ollama Model

Edit `OLLAMA_MODEL=` in `.env`, then pull the model and restart the worker:

```bash
docker compose exec ollama ollama pull qwen3:8b &&
  docker compose restart worker
```

See [Local LLM](local-llm.md) for sizing.

## See Also

- [Zero To Ready](../zero-to-ready.md)
- [Deployment](deployment.md)
- [Local LLM](local-llm.md)
- [Metrics](metrics.md)
