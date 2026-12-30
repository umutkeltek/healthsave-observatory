# Backups & migrations

TimescaleDB is the only stateful piece of the stack, so backups and schema upgrades both center on the database volume. This page covers updating an existing install, the continuous aggregates that derive metrics, and what to back up.

## Backups

The simplest backup is one command:

```bash
healthsave backup                      # writes ./backups/healthsave-backup-<time>.tar
healthsave backup --out /mnt/nas/hs    # or somewhere already in your backup rotation
```

The file holds a `pg_dump` of the database plus copies of `.env` and `config.yaml`, so it is everything you need to bring the Observatory back, on this machine or a new one. It is written with owner-only permissions and is **not encrypted**: it contains your health data and the secrets in `.env`. Encrypt it before it leaves the machine, for example `gpg -c backups/healthsave-backup-<time>.tar`.

To restore:

```bash
healthsave restore backups/healthsave-backup-<time>.tar
```

Restore first saves the current database as `backups/healthsave-pre-restore-<time>.tar`, so a wrong file can be undone with `healthsave restore` on that file. It stops the services that use the database, rebuilds it with TimescaleDB's `timescaledb_pre_restore()` / `timescaledb_post_restore()`, checks the migration count against the backup, and starts the services again. It refuses a backup made with a different TimescaleDB version: set `TIMESCALE_IMAGE` to the matching version, restore, then upgrade. `.env` and `config.yaml` are never overwritten; when moving to a new machine, take them from the archive with `tar -xf <file> env config.yaml` and rename `env` to `.env`.

You can also back up the TimescaleDB Docker volume (`db_data`) directly. It holds every observation you've captured; everything else in the stack is stateless and rebuilds from the image and `.env`.

- History grows slowly — roughly megabytes per month for one person — so the volume stays light and snapshots are cheap.
- If you run on a VM or NAS, point the volume at a disk that's already in your backup rotation (a ZFS dataset you snapshot, a backed-up directory, etc.).
- For a logical backup, `pg_dump` against the database also works and is portable across TimescaleDB versions.

If you would rather have backups done for you, [Observatory Care](https://healthsave.app/pricing/?utm_source=observatory_backup#care) ($99 a year or $9 a month) adds encrypted backups with a passphrase that stays in your `.env`, off-site copies through rclone to storage you choose, scheduled backups, and restore drills that prove a backup restores. The backups go only to that storage, never to HealthSave. Restoring an encrypted backup never needs a licence, and if you stop paying, everything on this page above keeps working. [What Care adds](observatory-care.md).

## Updating existing installs

Fresh installs load `db/schema.sql` automatically. Existing Docker volumes keep their original schema, so the Compose stack runs the migration service **before** the API, worker, agents, or Home Assistant bridge start:

```bash
docker compose up -d --build
```

To run the same migration pass explicitly:

```bash
docker compose run --rm migrate
```

The runner records applied files in `schema_migrations`, with the sha256 of each file as it was applied, so re-runs are safe. If an applied file is edited later, the runner logs an error naming the file on every run and carries on; restore the file and put the change in a new migration. Migration files live in `db/migrations/` for review and manual recovery. The current set starts at `db/migrations/001_audit_hardening.sql` and includes later additive upgrades such as `db/migrations/002_analysis_tables.sql` and `db/migrations/008_oauth_tokens.sql`; files apply in filename order.

> Take a backup before a major upgrade. Migrations are additive and re-runnable, but a volume snapshot is your fast rollback path if a deploy goes sideways.

## Derived metrics (continuous aggregates)

The schema includes TimescaleDB continuous aggregates for common derived metrics:

- `hr_hourly` — hourly avg/min/max heart rate
- `sleep_daily` — daily sleep stage breakdown

These keep dashboards responsive at scale by precomputing rollups. Add your own the same way:

```sql
-- Example: weekly HRV trend
CREATE MATERIALIZED VIEW hrv_weekly
WITH (timescaledb.continuous) AS
SELECT
    time_bucket('1 week', time) AS bucket,
    device_id,
    avg(value_ms) AS avg_hrv,
    min(value_ms) AS min_hrv,
    max(value_ms) AS max_hrv
FROM hrv
GROUP BY bucket, device_id
WITH NO DATA;
```

## See also

- [Deployment](deployment.md) — placing the volume on a disk you back up
- [Reverse proxy](reverse-proxy.md) — production posture, including deliberate image upgrades

## Heart-rate history on shared servers

Migration 049 records the IDs of people who have contributed heart rate. The IDs
stay after their readings expire. The hourly job groups devices across people.
Once two people have contributed, trends, unusual-rate checks and briefings use
only the requested person's active readings. History outside retention can
therefore have gaps. Do not use `hr_hourly` directly for a person's dashboard.

During upgrade the database scans heart-rate history and can briefly delay
uploads. It leaves the saved hours intact. For a sole contributor, an old hour
must match the count, average and extremes of the readings or original records
for that hour. If neither store accounts for it, the readers omit its saved
values and can still use surviving readings. To check the number of such hours,
run `SELECT count(*) FROM unattributed_heart_rate_hours;`.

For rollback, stop the services that write and read the database. The previous
version can use the database with the new tables and trigger in place. Keeping
them preserves ownership history. **Older readers can mix people again.** Keep
analysis off on shared servers until the fixed reader is back. If the trigger
itself must be removed, run this while stopped and before starting the old version.

```sql
BEGIN;
DROP TRIGGER IF EXISTS remember_heart_rate_owner ON heart_rate;
DROP FUNCTION IF EXISTS remember_heart_rate_owner();
DELETE FROM schema_migrations WHERE filename = '049_heart_rate_owners.sql';
COMMIT;
```

Leave both tables in place. Run the normal migration service before returning
to the new version. This takes inventory again and reinstalls the trigger.
