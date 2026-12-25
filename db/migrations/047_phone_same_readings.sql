-- 047_phone_same_readings.sql
--
-- Two phones of one person can send the same reading, and so can two apps on one phone.
-- The value is stored once, under its last sender. The other phone's day lost it: 650
-- steps showed as 400. From this version on the server also remembers who else holds a
-- reading, and counts it for each of them (`phone_same.py`).
--
-- This file only makes room for that. The server goes through the uploads it has kept
-- once more, in the background after it starts (`older_phone_uploads.py`).
--
-- The way back: an older version does not look at this table. When this version starts
-- after one, it empties the table and begins at the first upload again.
BEGIN;

-- A reading (`dedup_key`, `interval_start`) that a record still holds while the value is
-- stored under another one. `record` is `record_id` without its part, and `sender` holds
-- the four columns that say whose value it is, as in `phone_shared_values`. There is no
-- row for a value that does not count.
CREATE TABLE IF NOT EXISTS phone_same_readings (
    owner_id       UUID NOT NULL,
    dedup_key      TEXT NOT NULL,
    interval_start TIMESTAMPTZ NOT NULL,
    stream_id      UUID NOT NULL,
    record_id      TEXT NOT NULL,
    interval_end   TIMESTAMPTZ NOT NULL,
    metric_id      TEXT NOT NULL,
    record         TEXT NOT NULL,
    app_id         TEXT NOT NULL,
    raw_id         BIGINT NOT NULL,
    sender         JSONB NOT NULL,
    PRIMARY KEY (owner_id, dedup_key, interval_start, stream_id, record_id)
);
CREATE INDEX IF NOT EXISTS idx_phone_same_readings_time
    ON phone_same_readings (owner_id, stream_id, metric_id, interval_start);
CREATE INDEX IF NOT EXISTS idx_phone_same_readings_record
    ON phone_same_readings (owner_id, record);

-- What this version has done itself. An older one leaves these columns as they are, and
-- that is how this one sees that another has worked in between.
ALTER TABLE phone_record_progress ADD COLUMN IF NOT EXISTS same_until BIGINT NOT NULL DEFAULT 0;
ALTER TABLE phone_record_progress ADD COLUMN IF NOT EXISTS same_done BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE phone_uploads_settled ADD COLUMN IF NOT EXISTS same_noted BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE phone_deleted_records ADD COLUMN IF NOT EXISTS same_noted_for BIGINT;

COMMIT;
