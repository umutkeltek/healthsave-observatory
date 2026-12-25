-- 046_phone_deletions.sql
--
-- Room for deletions from HealthSave for Android 1.2.0 and newer. The phone names the
-- records that were deleted in Health Connect, and the server takes their values out of
-- every page. No value is erased: it becomes `superseded` (`phone_deletions.py`).
--
-- Two phones can hold a record of the same id. So the server must know which upload came
-- from which phone before it takes anything away. It reads that once from the uploads it
-- has kept, in the background (`phone_uploads.py`). Until then it answers "not yet" to a
-- deletion, and the phone asks again.
BEGIN;

-- Every upload from Android: whose, from which installed app, and the time its samples
-- cover. Also the heart rate that others sent without ids: the same reading from two
-- senders is one stored value.
CREATE TABLE IF NOT EXISTS phone_uploads (
    raw_id       BIGINT PRIMARY KEY,
    owner_id     UUID NOT NULL,
    metric       TEXT NOT NULL,
    from_android BOOLEAN NOT NULL,
    install_id   TEXT,
    first_at     TIMESTAMPTZ NOT NULL,
    last_at      TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_phone_uploads_metric ON phone_uploads (owner_id, metric, last_at);

-- How far that has come in `raw_ingestion_log`, for each person with an Android phone.
CREATE TABLE IF NOT EXISTS phone_uploads_noted (
    owner_id    UUID PRIMARY KEY,
    noted_until BIGINT NOT NULL
);

-- What a phone has said is deleted, with the number of that message. `removed` is what the
-- server answered: the same message gets the same answer.
CREATE TABLE IF NOT EXISTS phone_deleted_records (
    owner_id   UUID NOT NULL,
    install_id TEXT NOT NULL,
    metric     TEXT NOT NULL,
    record_id  TEXT NOT NULL,
    raw_id     BIGINT NOT NULL,
    only_from  TIMESTAMPTZ NOT NULL,
    removed    BOOLEAN NOT NULL,
    PRIMARY KEY (owner_id, install_id, metric, record_id)
);

COMMIT;
