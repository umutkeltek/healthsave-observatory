-- 040_quantity_sample_identity.sql
--
-- A reading deleted in Apple Health also leaves `quantity_samples`.
--
-- That table holds one value per time, device and metric, and until now it did
-- not say which Apple Health sample the value came from. A deletion names only
-- the sample, so the deleted value stayed visible in the dashboards, in Home
-- Assistant and in the export.
--
-- `source_uuid` is that sample. Rows stored before this migration read back as
-- NULL; for them `remove_deleted_quantity_samples` looks into the stored
-- upload. The function takes the deleted values out, or puts back the reading
-- each of them had covered when that one is still there.
--
-- Additive only: one new nullable column, one index, one function; no row
-- changes. An older version keeps working on this schema.
BEGIN;

ALTER TABLE quantity_samples ADD COLUMN IF NOT EXISTS source_uuid TEXT;
CREATE INDEX IF NOT EXISTS idx_quantity_samples_owner_uuid
    ON quantity_samples (owner_id, source_uuid) WHERE source_uuid IS NOT NULL;

-- One call for a whole request: the phone can send thousands of deletions at
-- once and waits a minute, so every stored upload is opened only once.
CREATE OR REPLACE FUNCTION remove_deleted_quantity_samples(
    target_owner UUID,
    wire_metric TEXT,
    stored_metric TEXT,
    canonical_metric TEXT,
    deleted_uuids TEXT[]
) RETURNS VOID
LANGUAGE plpgsql
SET search_path TO public, pg_temp
SET max_parallel_workers_per_gather TO 0
SET plan_cache_mode TO force_custom_plan
AS $$
DECLARE
    slot_times TIMESTAMPTZ[];
    earliest TIMESTAMPTZ;
    latest TIMESTAMPTZ;
BEGIN
SELECT array_agg(found.sample_time), min(found.sample_time), max(found.sample_time)
INTO slot_times, earliest, latest
FROM (
    SELECT c.interval_start AS sample_time
    FROM canonical_observations AS c
    JOIN (SELECT DISTINCT unnest(deleted_uuids) AS uuid) AS wanted
      ON wanted.uuid = lower(c.source_record_uid)
    WHERE c.owner_id = target_owner
      AND c.metric_id = canonical_metric
      AND c.normalizer_id = 'apple_health'
      AND c.status IN ('active', 'superseded')
      AND c.value_type = 'quantity'
    UNION
    SELECT q.time
    FROM quantity_samples AS q
    JOIN (SELECT DISTINCT unnest(deleted_uuids) AS uuid) AS wanted ON wanted.uuid = q.source_uuid
    WHERE q.owner_id = target_owner AND q.metric_name = stored_metric
) AS found;

IF slot_times IS NULL THEN
    RETURN;
END IF;

-- The range keeps the reading to the parts of the tables that hold these times.
WITH slot_time AS MATERIALIZED (
    SELECT unnest(slot_times) AS at
), readings AS MATERIALIZED (
    SELECT c.interval_start AS slot_time, c.workspace_id, c.metric_id, c.stream_id, c.id,
           c.status, lower(c.source_record_uid) AS uuid, c.numeric_value, c.canonical_unit,
           c.recorded_at, c.provenance->>'source_plugin_id' AS plugin_id,
           CASE WHEN pg_input_is_valid(c.provenance->>'raw_payload_ref', 'bigint')
                THEN (c.provenance->>'raw_payload_ref')::bigint END AS raw_id
    FROM canonical_observations AS c
    JOIN slot_time ON slot_time.at = c.interval_start
    WHERE c.owner_id = target_owner
      AND c.metric_id = canonical_metric
      AND c.normalizer_id = 'apple_health'
      AND c.status IN ('active', 'superseded')
      AND c.value_type = 'quantity'
      AND c.interval_start BETWEEN earliest AND latest
), gone AS MATERIALIZED (
    SELECT * FROM readings WHERE uuid = ANY(deleted_uuids)
), kept AS MATERIALIZED (
    SELECT * FROM readings
    WHERE status = 'active' AND numeric_value IS NOT NULL
      AND (uuid IS NULL OR uuid <> ALL(deleted_uuids))
), slots AS MATERIALIZED (
    SELECT q.time, q.device_id, q.value, q.unit, q.source_id, q.source_uuid, d.device_type
    FROM quantity_samples AS q
    JOIN slot_time ON slot_time.at = q.time
    JOIN devices AS d ON d.id = q.device_id
    WHERE q.owner_id = target_owner AND q.metric_name = stored_metric
      AND q.time BETWEEN earliest AND latest
), sent AS MATERIALIZED (
    SELECT item.*
    FROM (
        SELECT raw.id AS raw_id, one.wire_position, lower(one.sample->>'uuid') AS uuid,
               COALESCE(NULLIF(btrim(COALESCE(
                   one.sample->>'source', one.sample->>'source_id', one.sample->>'sourceName',
                   one.sample->>'device', one.sample->>'deviceName', one.sample->>'device_id'
               )), ''), 'HealthSave') AS device_type,
               COALESCE(one.sample->>'source', '') AS source,
               COALESCE(one.sample->>'unit', '') AS unit,
               CASE WHEN pg_input_is_valid(one.sample->>'qty', 'double precision')
                    THEN (one.sample->>'qty')::double precision END AS value,
               CASE WHEN pg_input_is_valid(
                        COALESCE(one.sample->>'startDate', one.sample->>'date'),
                        'timestamp with time zone')
                    THEN COALESCE(one.sample->>'startDate', one.sample->>'date')::timestamptz
               END AS sample_time
        FROM raw_ingestion_log AS raw
        CROSS JOIN LATERAL jsonb_array_elements(
            CASE WHEN jsonb_typeof(raw.raw_payload->'samples') = 'array'
                 THEN raw.raw_payload->'samples' ELSE '[]'::jsonb END
        ) WITH ORDINALITY AS one(sample, wire_position)
        WHERE raw.id = ANY(ARRAY(SELECT raw_id FROM gone UNION SELECT raw_id FROM kept))
          AND raw.source_type = 'healthsave'
          AND raw.processed
          AND raw.raw_payload->>'metric' = wire_metric
    ) AS item
    WHERE item.uuid = ANY(deleted_uuids) OR item.sample_time = ANY(slot_times)
), victims AS MATERIALIZED (
    SELECT DISTINCT ON (slot.time, slot.device_id)
           slot.time, slot.device_id, slot.device_type,
           gone.workspace_id, gone.metric_id, gone.stream_id
    FROM slots AS slot
    JOIN gone ON gone.slot_time = slot.time
    JOIN sent ON sent.raw_id = gone.raw_id AND sent.uuid = gone.uuid
    LEFT JOIN kept AS named ON named.uuid = slot.source_uuid AND named.slot_time = slot.time
                           AND named.numeric_value = slot.value
    WHERE slot.source_uuid = gone.uuid
       OR (sent.device_type = slot.device_type
           AND slot.source_id IN (gone.plugin_id, sent.source)
           AND ((slot.value = gone.numeric_value
                 AND slot.unit IS NOT DISTINCT FROM gone.canonical_unit)
                OR (slot.value = sent.value AND slot.unit = sent.unit))
           -- A version before 1.9.1 changes the value and leaves the old name on it.
           AND named.id IS NULL)
    ORDER BY slot.time, slot.device_id, gone.recorded_at DESC NULLS LAST, gone.id
), put_back AS MATERIALIZED (
    SELECT DISTINCT ON (victim.time, victim.device_id)
           victim.time, victim.device_id, kept.numeric_value, kept.canonical_unit, kept.uuid
    FROM victims AS victim
    JOIN kept ON kept.slot_time = victim.time AND kept.workspace_id = victim.workspace_id
             AND kept.metric_id = victim.metric_id AND kept.stream_id = victim.stream_id
    JOIN sent ON sent.raw_id = kept.raw_id AND sent.sample_time = victim.time
             AND sent.device_type = victim.device_type
             AND sent.uuid IS NOT DISTINCT FROM kept.uuid
    ORDER BY victim.time, victim.device_id, kept.raw_id DESC, sent.wire_position DESC, kept.id
), restored AS (
    UPDATE quantity_samples AS q
    SET value = put_back.numeric_value, unit = put_back.canonical_unit,
        source_uuid = put_back.uuid
    FROM put_back
    WHERE q.owner_id = target_owner AND q.metric_name = stored_metric
      AND q.time = put_back.time AND q.device_id = put_back.device_id
      AND q.time BETWEEN earliest AND latest
), removable AS MATERIALIZED (
    SELECT time, device_id FROM victims
    UNION
    SELECT time, device_id FROM slots WHERE source_uuid = ANY(deleted_uuids)
    EXCEPT
    SELECT time, device_id FROM put_back
)
DELETE FROM quantity_samples AS q
USING removable
WHERE q.owner_id = target_owner AND q.metric_name = stored_metric
  AND q.time = removable.time AND q.device_id = removable.device_id
  AND q.time BETWEEN earliest AND latest;
END;
$$;

COMMIT;
