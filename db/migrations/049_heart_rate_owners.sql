-- hr_hourly has no owner. Remember contributors even after a deletion or drop_chunks.
-- Install the trigger before taking inventory so no writer can fall between the two.
BEGIN;

CREATE TABLE IF NOT EXISTS heart_rate_owners (
    owner_id uuid PRIMARY KEY
);

CREATE OR REPLACE FUNCTION remember_heart_rate_owner() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO heart_rate_owners VALUES (NEW.owner_id) ON CONFLICT DO NOTHING;
    RETURN NULL;
END
$$;

DROP TRIGGER IF EXISTS remember_heart_rate_owner ON heart_rate;
CREATE TRIGGER remember_heart_rate_owner
AFTER INSERT OR UPDATE OF owner_id ON heart_rate
FOR EACH ROW EXECUTE FUNCTION remember_heart_rate_owner();

INSERT INTO heart_rate_owners
SELECT DISTINCT owner_id FROM heart_rate
UNION SELECT DISTINCT owner_id FROM canonical_observations WHERE metric_id = 'vital.heart_rate'
UNION SELECT owner_id FROM phone_uploads WHERE metric = 'heart_rate'
UNION SELECT owner_id FROM phone_deleted_records WHERE metric = 'heart_rate' AND removed
ON CONFLICT DO NOTHING;

-- A later upload must never claim an orphaned hour. On a single-owner upgrade
-- compare each device's saved summary with each surviving store. A mismatch
-- in both leaves the bucket on the raw path. Never refresh or edit hr_hourly.
CREATE TABLE IF NOT EXISTS unattributed_heart_rate_hours (
    bucket timestamptz PRIMARY KEY
);

DO $$
BEGIN
    IF (SELECT count(*) FROM heart_rate_owners) <= 1 THEN
        WITH unmatched AS (
            SELECT bucket, device_id, avg_bpm, min_bpm, max_bpm, samples FROM hr_hourly
            EXCEPT
            SELECT time_bucket('1 hour', time), device_id, avg(bpm)::int,
                   min(bpm), max(bpm), count(*)
            FROM heart_rate GROUP BY 1, device_id
            EXCEPT
            SELECT time_bucket('1 hour', o.interval_start), d.id,
                   round(avg(trunc(o.numeric_value)::numeric)),
                   min(trunc(o.numeric_value)), max(trunc(o.numeric_value)), count(*)
            FROM canonical_observations o
            JOIN source_device_streams s ON s.id = o.stream_id AND s.owner_id = o.owner_id
            JOIN devices d ON d.device_type = s.device_label
            WHERE o.metric_id = 'vital.heart_rate' AND o.numeric_value IS NOT NULL
            GROUP BY 1, d.id, o.stream_id
        )
        INSERT INTO unattributed_heart_rate_hours
        SELECT DISTINCT bucket FROM unmatched
        ON CONFLICT DO NOTHING;
    END IF;
END
$$;

COMMIT;
