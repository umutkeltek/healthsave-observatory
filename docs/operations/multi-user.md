# Multi-user / Household

The Observatory supports more than one person on a single install. Every metric table carries an `owner_id` UUID, so multiple residents can share one backend without their data colliding.

## Single-user installs (default)

Nothing to configure. When the `X-User-Id` header is absent, ingest writes under the sentinel UUID `00000000-0000-0000-0000-000000000001`, and the schema-level default backfills any pre-migration rows to the same value. Existing single-user installs keep working untouched.

## Splitting a household across residents

1. **Pick a UUID per person.** Any v4 UUID works:

   ```bash
   python -c "import uuid; print(uuid.uuid4())"
   ```

2. **Send it as a header.** Configure each HealthSave client / import script to send that UUID as the `X-User-Id` header on every `POST /api/apple/batch` call.

3. **Pick the person in Grafana.** The bundled dashboards have a **Person** list at the top, and
   every panel shows one person. Somebody without a [participant key](participants.md) has no name
   there: the list shows "Person" and the first eight characters of the UUID. In a panel of your
   own, use the same list with `WHERE owner_id = '$person'`.

4. **Point Home Assistant at one person.** The Home Assistant / MQTT bridge reads and publishes a
   single owner, never everyone. By default that is the sentinel owner above (the person your `.env`
   `API_KEY` maps to). To publish someone else, set `HEALTHSAVE_BRIDGE_OWNER=<owner uuid>` in `.env`
   and recreate the `homeassistant-mqtt` service. A malformed value stops the bridge at start.

## How isolation holds

The unique indexes on every metric table include `owner_id`, so two residents can have a sample at the same `(time, device_id)` without collisions, and re-syncing from one client stays idempotent. If you skip step 2, existing single-user installs keep working unchanged.

## Coaches and clinics

For people who each sync from their own phone, use [participant keys](participants.md) instead of `X-User-Id`: the key itself decides whose data a phone writes, so nothing depends on a trusted network or a header the client sets.

## See also

- [Deployment](deployment.md) — pointing each client at the server
- [Backups & migrations](backup-and-migrations.md) — the migration that added `owner_id`
