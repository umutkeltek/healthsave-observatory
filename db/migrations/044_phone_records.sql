-- 044_phone_records.sql
--
-- One value per record of Health Connect, the newest one.
--
-- HealthSave for Android sends a corrected record again under the same id. The server
-- did not look at the id, so the older value stayed: 5,000 steps that became 5,200
-- counted as 10,200. From this version on the older value steps back.
--
-- This file only makes room for that. The server itself goes through the uploads it
-- has kept, in the background after it starts (`older_phone_uploads.py`), and writes
-- every row it changes into `phone_record_changes`. An iPhone's rows are not touched: where
-- both kinds of phone use the same device name, everything stays as it is.
--
-- The way back: `SELECT * FROM undo_phone_record_changes();` puts those rows back. A
-- row that a later upload has changed since is left alone. This version, when it
-- starts again, begins at the first upload once more.
BEGIN;

-- Who has sent something from Android: their days are counted from the single records,
-- and are counted again when the time zone changes.
CREATE TABLE IF NOT EXISTS phone_record_owners (
    owner_id UUID PRIMARY KEY
);

-- The device names those uploads used, with the first and the last moment of what other
-- uploads (an iPhone's) sent under the same name: nothing is settled in and around that
-- time (`phone_names.py`). Not `known`: the kept uploads have not been read for it yet.
CREATE TABLE IF NOT EXISTS phone_names (
    owner_id     UUID NOT NULL,
    stream_id    UUID NOT NULL,
    known        BOOLEAN NOT NULL DEFAULT FALSE,
    others_from  TIMESTAMPTZ,
    others_until TIMESTAMPTZ,
    PRIMARY KEY (owner_id, stream_id)
);

-- How far the server has come in `raw_ingestion_log`.
CREATE TABLE IF NOT EXISTS phone_record_progress (
    only_row      BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (only_row),
    settled_until BIGINT NOT NULL DEFAULT 0,
    caught_up     BOOLEAN NOT NULL DEFAULT FALSE
);
INSERT INTO phone_record_progress DEFAULT VALUES ON CONFLICT DO NOTHING;

-- Uploads after that place that were settled when they came.
CREATE TABLE IF NOT EXISTS phone_uploads_settled (
    raw_id BIGINT PRIMARY KEY
);

-- Values that another app has sent as well, without an id, before an upload from Android
-- took them over. `sender` holds the four columns that say whose value it was. When the
-- Android phone corrects its record, the value goes back to that app (`phone_shared.py`).
CREATE TABLE IF NOT EXISTS phone_shared_values (
    owner_id       UUID NOT NULL,
    dedup_key      TEXT NOT NULL,
    interval_start TIMESTAMPTZ NOT NULL,
    sender         JSONB NOT NULL,
    PRIMARY KEY (owner_id, dedup_key, interval_start)
);

CREATE TABLE IF NOT EXISTS phone_record_changes (
    id         BIGSERIAL PRIMARY KEY,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    undone_at  TIMESTAMPTZ,
    owner_id   UUID NOT NULL,
    raw_id     BIGINT NOT NULL,
    table_name TEXT NOT NULL,
    -- The whole row; of canonical_observations only id, time and status, and whose value
    -- it is when that changed. NULL: there was, or is, no row.
    row_before JSONB,
    row_after  JSONB
);

-- Whose upload was it? Looked up by the upload's number.
CREATE INDEX IF NOT EXISTS idx_healthsave_sync_receipts_raw_log
    ON healthsave_sync_receipts (raw_log_id) WHERE raw_log_id IS NOT NULL;

CREATE OR REPLACE FUNCTION undo_phone_record_changes(
    OUT rows_put_back BIGINT,
    OUT rows_changed_since BIGINT,
    OUT values_put_back BIGINT
)
LANGUAGE plpgsql
SET search_path TO public, pg_temp
SET timezone TO 'UTC'
SET plan_cache_mode TO force_custom_plan
AS $$
DECLARE
    change RECORD;
    known JSONB;
    place JSONB;
    part TEXT;
    here JSONB;
    columns TEXT;
    done BIGINT[] := '{}';
BEGIN
rows_put_back := 0;
rows_changed_since := 0;
-- Uploads from Android wait until the rows are back.
PERFORM pg_advisory_xact_lock(753268);
PERFORM 1 FROM phone_record_progress FOR UPDATE;

-- The last change first: a row that changed twice goes back step by step.
FOR change IN
    SELECT * FROM phone_record_changes
    WHERE undone_at IS NULL AND table_name <> 'canonical_observations'
    ORDER BY id DESC
LOOP
    known := COALESCE(change.row_after, change.row_before);
    place := CASE change.table_name
        WHEN 'daily_activity' THEN jsonb_build_object(
            'date', known->'date', 'device_id', known->'device_id', 'owner_id', known->'owner_id')
        WHEN 'sleep_sessions' THEN jsonb_build_object('id', known->'id')
        WHEN 'workouts' THEN jsonb_build_object('id', known->'id')
        WHEN 'sleep_stages' THEN jsonb_build_object(
            'time', known->'time', 'device_id', known->'device_id',
            'owner_id', known->'owner_id', 'stage', known->'stage')
        WHEN 'quantity_samples' THEN jsonb_build_object(
            'time', known->'time', 'device_id', known->'device_id',
            'owner_id', known->'owner_id', 'metric_name', known->'metric_name')
        ELSE jsonb_build_object(
            'time', known->'time', 'device_id', known->'device_id', 'owner_id', known->'owner_id')
    END;
    here := NULL;
    part := NULL;
    -- The key as constants keeps the weeks without this row out of the statement.
    EXECUTE format('SELECT existing.tableoid::regclass::text, to_jsonb(existing) FROM %I AS existing WHERE %s',
                   change.table_name,
                   (SELECT string_agg(format('existing.%I = %L', key, value), ' AND ')
                    FROM jsonb_each_text(place)))
    INTO part, here;

    IF here IS DISTINCT FROM change.row_after THEN
        rows_changed_since := rows_changed_since + 1;
        CONTINUE;
    END IF;
    IF change.row_after IS NULL THEN
        EXECUTE format('INSERT INTO %1$I SELECT (jsonb_populate_record(NULL::%1$I, $1)).* ON CONFLICT DO NOTHING',
                       change.table_name) USING change.row_before;
    ELSE
        SELECT change.table_name INTO part FROM timescaledb_information.chunks AS chunk
        WHERE chunk.is_compressed AND chunk.hypertable_name = change.table_name
          AND to_regclass(format('%I.%I', chunk.chunk_schema, chunk.chunk_name)) = part::regclass;
        IF NOT FOUND THEN
            EXECUTE format('SELECT existing.tableoid::regclass::text FROM %I AS existing WHERE %s',
                           change.table_name,
                           (SELECT string_agg(format('existing.%I = %L', key, value), ' AND ')
                            FROM jsonb_each_text(place)))
            INTO part;
        END IF;
        IF change.row_before IS NULL THEN
            BEGIN
                EXECUTE format('DELETE FROM %s AS existing WHERE %s', part,
                               (SELECT string_agg(format('existing.%I = %L', key, value), ' AND ')
                                FROM jsonb_each_text(place)));
            EXCEPTION WHEN foreign_key_violation THEN
                -- A later upload has put a sleep stage in this night.
                rows_changed_since := rows_changed_since + 1;
                CONTINUE;
            END;
        ELSE
            SELECT string_agg(quote_ident(key), ', ') INTO columns
            FROM jsonb_object_keys(change.row_before) AS key;
            BEGIN
                EXECUTE format('UPDATE %1$s AS existing SET (%2$s) = '
                               '(SELECT %2$s FROM jsonb_populate_record(NULL::%3$I, $1)) WHERE %4$s',
                               part, columns, change.table_name,
                               (SELECT string_agg(format('existing.%I = %L', key, value), ' AND ')
                                FROM jsonb_each_text(place)))
                USING change.row_before;
            EXCEPTION WHEN unique_violation THEN
                -- A night that begins at the same moment has been stored since.
                rows_changed_since := rows_changed_since + 1;
                CONTINUE;
            END;
        END IF;
    END IF;
    rows_put_back := rows_put_back + 1;
    done := done || change.id;
END LOOP;

-- A value that went back to another app is the Android phone's again, as it was.
FOR change IN
    SELECT * FROM phone_record_changes
    WHERE undone_at IS NULL AND table_name = 'canonical_observations' AND row_before ? 'provenance'
    ORDER BY id DESC
LOOP
    EXECUTE format('UPDATE canonical_observations SET stream_id = %L, device_id = %L, '
                   'source_id = %L, provenance = %L '
                   'WHERE id = %L AND interval_start = %L AND provenance = %L',
                   change.row_before->>'stream_id', change.row_before->>'device_id',
                   change.row_before->>'source_id', change.row_before->'provenance',
                   change.row_before->>'id', change.row_before->>'interval_start',
                   change.row_after->'provenance');
END LOOP;

SELECT set_observation_status(
           array_agg((row_before->>'id')::uuid),
           array_agg((row_before->>'interval_start')::timestamptz), 'active')
INTO values_put_back
FROM phone_record_changes
WHERE undone_at IS NULL AND table_name = 'canonical_observations';

UPDATE phone_record_changes SET undone_at = now()
WHERE undone_at IS NULL AND (table_name = 'canonical_observations' OR id = ANY(done));
DELETE FROM phone_uploads_settled;
UPDATE phone_record_progress SET settled_until = 0, caught_up = FALSE;
END;
$$;

COMMIT;
