-- 038_messages.sql
--
-- Messages from the person's own server: a weekly note, a reminder when the
-- phone stops sending, and a line when a habit test changes sides.
--
--   * message_settings: one row per person. The destination is one sealed text
--     (Fernet, the same keyring as llm_credentials); only its kind and a
--     masked tail are readable without the key.
--   * message_log: one row per message. The unique key is claimed before a
--     message is sent, so two workers, or one that restarts, send it once.
--
-- Additive only: two new tables; no existing table or row changes.
BEGIN;

CREATE TABLE IF NOT EXISTS message_settings (
    owner_id                UUID PRIMARY KEY DEFAULT '00000000-0000-0000-0000-000000000001',
    destination_kind        TEXT
        CHECK (destination_kind IN ('ntfy', 'telegram', 'email', 'home_assistant', 'discord', 'other')),
    destination_sealed      BYTEA,
    destination_key_version TEXT,
    destination_tail        TEXT,
    weekly_note             BOOLEAN NOT NULL DEFAULT TRUE,
    feed_reminder           BOOLEAN NOT NULL DEFAULT TRUE,
    habit_line              BOOLEAN NOT NULL DEFAULT TRUE,
    include_numbers         BOOLEAN NOT NULL DEFAULT FALSE,
    -- 0 is Monday, 6 is Sunday; the hour is on the person's own clock.
    note_weekday            SMALLINT NOT NULL DEFAULT 6 CHECK (note_weekday BETWEEN 0 AND 6),
    note_hour               SMALLINT NOT NULL DEFAULT 18 CHECK (note_hour BETWEEN 0 AND 23),
    dashboard_url           TEXT,
    -- A note whose hour passed before this moment is not sent late.
    active_since            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_test_at            TIMESTAMPTZ,
    last_test_delivered_at  TIMESTAMPTZ,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK ((destination_kind IS NULL) = (destination_sealed IS NULL))
);

CREATE TABLE IF NOT EXISTS message_log (
    id               BIGSERIAL PRIMARY KEY,
    owner_id         UUID NOT NULL DEFAULT '00000000-0000-0000-0000-000000000001',
    kind             TEXT NOT NULL CHECK (kind IN ('weekly', 'gap', 'habit')),
    message_key      TEXT NOT NULL,
    state            TEXT NOT NULL CHECK (state IN ('sending', 'delivered', 'failed', 'gave_up')),
    attempts         SMALLINT NOT NULL DEFAULT 1,
    -- What the service answered, shortened, never with an address or a key.
    error            TEXT,
    due_at           TIMESTAMPTZ NOT NULL,
    first_attempt_at TIMESTAMPTZ NOT NULL,
    last_attempt_at  TIMESTAMPTZ NOT NULL,
    next_attempt_at  TIMESTAMPTZ,
    delivered_at     TIMESTAMPTZ,
    UNIQUE (owner_id, message_key)
);

CREATE INDEX IF NOT EXISTS idx_message_log_owner_time
    ON message_log (owner_id, last_attempt_at DESC);

COMMIT;
