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

If a newer version still says it, write `DB_MAX_LOCKS_PER_TRANSACTION=2048` in `.env` and run `./healthsave up`. Do not edit `docker-compose.yml`: `healthsave update` stops at an edited file. If your own `docker-compose.override.yml` sets a `command:` for `db`, that one is used instead; add `-c max_locks_per_transaction=1024 -c timescaledb.telemetry_level=off` to it.

For your own PostgreSQL server or the one on TrueNAS, run the SQL line below as the database's superuser and restart the database. On TrueNAS: open **Apps**, choose HealthSave Observatory, open the shell of the `postgres` container under **Workloads**, type `psql -U healthsave`, paste the line, and then stop and start the app.

```sql
ALTER SYSTEM SET max_locks_per_transaction = 1024;
```

## A Day's Steps or Rings Stand on the Wrong Day

Before 1.9.5, a day's total from HealthSave was stored under the UTC date of your midnight. East of UTC that is the day before, and after a flight one day could replace another. The update to 1.9.5 moves the stored totals whose upload is still on the server and names the day. All others stay as they are. It writes what it did into its log:

```bash
docker compose logs migrate | grep "Day totals"
```

"Days left as they are" counts two kinds of days. For some, no stored upload proves the date. Others have an upload that proves it, but a day of the first kind stands on the date they belong to. They cannot move without replacing it.

**To take the move back, only when you go back to 1.9.4,** stop the API first, so that no upload comes in between. Run this in your server's folder, then install 1.9.4:

```bash
docker compose stop api
docker compose exec db psql -U healthsave -d healthsave -c "SELECT * FROM undo_day_total_moves();"
```

- Do not stay on 1.9.5 after it. New uploads would go to the right date while the old days stand one day early, and one total could stand on two days.
- It puts the old rows back, except on days that a later upload has changed. If a past day has changed, the total of the day next to it can be missing until the move runs again. Its upload is still on the server.

**Did you go back to 1.9.4 for some time, and then update again?** 1.9.4 stores totals its old way, and the update does not run its move a second time. Run it yourself, also with the API stopped. It finds the days on their old dates, and the missing ones, from the uploads:

```bash
docker compose stop api
docker compose exec db psql -U healthsave -d healthsave -c "SELECT * FROM refile_day_totals();"
docker compose start api
```

Both commands are safe to repeat.

**Is one day empty, where the days before it come from an old version of the app?** HealthSave names the day since 1.8.0. East of UTC, the days before the first named one stay one day early, so one date between them has no total. Nothing is lost: its number stands one day earlier. Backfill Past Data in the app fills it, and can leave one extra day at the very start.

## Numbers From an Android Phone Were Too High

Before 1.9.7, the server kept every version of a record that Health Connect had corrected, and added them up. Since 1.9.7 only the newest version counts. After the update the server goes through the stored uploads from Android once, in the background, and repairs the older numbers. This shows when it is done:

```bash
docker compose logs api | grep "older uploads from Android"
```

1.9.8 goes through them one more time, for a person with two Android phones: when both had sent the same readings, one phone's day or night was too low. The same command shows when that is done.

"Settled" counts the uploads it went through. "Left as they are" counts uploads that it could not read; the log says why.

**To go back to 1.9.6,** run `git checkout v1.9.6` and `./healthsave up` in your server's folder. The repaired numbers stay repaired. New corrections count twice again there, until you update. After the next update the server repairs those too.

**To bring the old rows back as well,** first go back to 1.9.6. Then stop the API and run:

```bash
docker compose stop api
docker compose exec db psql -U healthsave -d healthsave -c "SELECT * FROM undo_phone_record_changes();"
docker compose start api
```

- Do not run it on 1.9.7 or newer: at its next start the server would do the repair again.
- Each row goes back to what it was before the repair. A row that a later upload has changed stays as it is, and so does a night if another one that begins at the same moment has been stored since; `rows_changed_since` counts those.
- With very many corrected records it can take some minutes. The command is safe to repeat: a second run changes nothing. Every changed row stays in the table `phone_record_changes`.
- Records that were deleted in Health Connect can count again after this command, and also after you restore a backup from before the deletion. The app does not send such a deletion a second time.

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
