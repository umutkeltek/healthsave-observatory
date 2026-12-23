-- 041_remove_deleted_quantity_samples.sql
--
-- Takes out the values that were deleted in Apple Health before migration 040
-- and are still in `quantity_samples`.
--
-- First the metrics the server also keeps in `canonical_observations`, where
-- the deletion was recorded at the time. Then ECG heart rates, which are only
-- known from the stored uploads. A value whose reading is not marked as deleted
-- is not touched.
--
-- Safe to run again: a second run finds nothing to do.
BEGIN;

-- A container has little shared memory for parallel workers.
SET LOCAL max_parallel_workers_per_gather = 0;

CREATE TEMP TABLE deleted_readings ON COMMIT DROP AS
SELECT c.owner_id, c.interval_start AS slot_time, c.workspace_id, c.metric_id, c.stream_id,
       c.id, lower(c.source_record_uid) AS uuid, c.numeric_value, c.canonical_unit,
       c.provenance->>'source_plugin_id' AS plugin_id, c.recorded_at,
       CASE WHEN pg_input_is_valid(c.provenance->>'raw_payload_ref', 'bigint')
            THEN (c.provenance->>'raw_payload_ref')::bigint END AS raw_id
FROM canonical_observations AS c
WHERE c.normalizer_id = 'apple_health'
  AND c.status = 'superseded'
  AND c.value_type = 'quantity'
  AND c.source_record_uid IS NOT NULL
  AND EXISTS (SELECT 1 FROM quantity_samples AS q
              WHERE q.owner_id = c.owner_id AND q.time = c.interval_start
                AND q.source_uuid IS NULL);
ANALYZE deleted_readings;

-- What is still there for the same time and stream: a deleted value may have
-- covered it.
CREATE TEMP TABLE kept_readings ON COMMIT DROP AS
SELECT c.owner_id, c.interval_start AS slot_time, c.workspace_id, c.metric_id, c.stream_id,
       c.id, c.source_record_uid, c.numeric_value, c.canonical_unit,
       CASE WHEN pg_input_is_valid(c.provenance->>'raw_payload_ref', 'bigint')
            THEN (c.provenance->>'raw_payload_ref')::bigint END AS raw_id
FROM canonical_observations AS c
JOIN (SELECT DISTINCT owner_id, slot_time, workspace_id, metric_id, stream_id
      FROM deleted_readings) AS gone
  ON gone.owner_id = c.owner_id AND gone.slot_time = c.interval_start
 AND gone.workspace_id = c.workspace_id AND gone.metric_id = c.metric_id
 AND gone.stream_id = c.stream_id
WHERE c.normalizer_id = 'apple_health'
  AND c.status = 'active'
  AND c.value_type = 'quantity'
  AND c.numeric_value IS NOT NULL;
ANALYZE kept_readings;

CREATE TEMP TABLE opened_uploads ON COMMIT DROP AS
SELECT raw.id AS raw_id, raw.raw_payload->>'metric' AS metric
FROM raw_ingestion_log AS raw
WHERE raw.id IN (SELECT raw_id FROM deleted_readings UNION SELECT raw_id FROM kept_readings)
  AND raw.source_type = 'healthsave'
  AND raw.processed;
ANALYZE opened_uploads;

CREATE TEMP TABLE sent_samples ON COMMIT DROP AS
SELECT sent.*
FROM (
    SELECT upload.raw_id, upload.metric, item.wire_position,
           lower(item.sample->>'uuid') AS uuid,
           COALESCE(NULLIF(btrim(COALESCE(
               item.sample->>'source', item.sample->>'source_id', item.sample->>'sourceName',
               item.sample->>'device', item.sample->>'deviceName', item.sample->>'device_id'
           )), ''), 'HealthSave') AS device_type,
           COALESCE(item.sample->>'source', '') AS source,
           COALESCE(item.sample->>'unit', '') AS unit,
           CASE WHEN pg_input_is_valid(item.sample->>'qty', 'double precision')
                THEN (item.sample->>'qty')::double precision END AS value,
           CASE WHEN pg_input_is_valid(
                    COALESCE(item.sample->>'startDate', item.sample->>'date'),
                    'timestamp with time zone')
                THEN COALESCE(item.sample->>'startDate', item.sample->>'date')::timestamptz
           END AS sample_time
    FROM opened_uploads AS upload
    JOIN raw_ingestion_log AS raw ON raw.id = upload.raw_id
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE WHEN jsonb_typeof(raw.raw_payload->'samples') = 'array'
             THEN raw.raw_payload->'samples' ELSE '[]'::jsonb END
    ) WITH ORDINALITY AS item(sample, wire_position)
) AS sent
LEFT JOIN (SELECT DISTINCT uuid FROM deleted_readings) AS gone ON gone.uuid = sent.uuid
LEFT JOIN (SELECT DISTINCT slot_time FROM deleted_readings) AS slot
  ON slot.slot_time = sent.sample_time
WHERE gone.uuid IS NOT NULL OR slot.slot_time IS NOT NULL;
CREATE INDEX ON sent_samples (raw_id, uuid);
ANALYZE sent_samples;

-- The stored values that are a deleted reading, each with its place.
CREATE TEMP TABLE values_to_settle ON COMMIT DROP AS
SELECT DISTINCT ON (q.owner_id, q.time, q.metric_name, q.device_id)
       q.owner_id, q.time, q.metric_name, q.device_id, q.value, sent.device_type,
       gone.workspace_id, gone.metric_id, gone.stream_id
FROM deleted_readings AS gone
JOIN sent_samples AS sent ON sent.raw_id = gone.raw_id AND sent.uuid = gone.uuid
JOIN devices AS device ON device.device_type = sent.device_type
JOIN quantity_samples AS q
  ON q.owner_id = gone.owner_id AND q.time = gone.slot_time
 AND q.metric_name = sent.metric AND q.device_id = device.id
WHERE q.source_uuid IS NULL
  AND q.source_id IN (gone.plugin_id, sent.source)
  AND ((q.value = gone.numeric_value AND q.unit IS NOT DISTINCT FROM gone.canonical_unit)
       OR (q.value = sent.value AND q.unit = sent.unit))
ORDER BY q.owner_id, q.time, q.metric_name, q.device_id, gone.recorded_at DESC NULLS LAST, gone.id;
ANALYZE values_to_settle;

CREATE TEMP TABLE values_put_back ON COMMIT DROP AS
SELECT DISTINCT ON (slot.owner_id, slot.time, slot.metric_name, slot.device_id)
       slot.owner_id, slot.time, slot.metric_name, slot.device_id, slot.value,
       kept.numeric_value, kept.canonical_unit, lower(kept.source_record_uid) AS uuid
FROM values_to_settle AS slot
JOIN kept_readings AS kept
  ON kept.owner_id = slot.owner_id AND kept.slot_time = slot.time
 AND kept.workspace_id = slot.workspace_id AND kept.metric_id = slot.metric_id
 AND kept.stream_id = slot.stream_id
JOIN sent_samples AS sent
  ON sent.raw_id = kept.raw_id AND sent.sample_time = slot.time
 AND sent.metric = slot.metric_name AND sent.device_type = slot.device_type
 AND sent.uuid IS NOT DISTINCT FROM lower(kept.source_record_uid)
ORDER BY slot.owner_id, slot.time, slot.metric_name, slot.device_id,
         kept.raw_id DESC, sent.wire_position DESC, kept.id;
ANALYZE values_put_back;

-- The older version may still take uploads while this runs: a value it has just
-- replaced is left alone.
UPDATE quantity_samples AS q
SET value = back.numeric_value, unit = back.canonical_unit, source_uuid = back.uuid
FROM values_put_back AS back
WHERE q.owner_id = back.owner_id AND q.time = back.time
  AND q.metric_name = back.metric_name AND q.device_id = back.device_id
  AND q.source_uuid IS NULL AND q.value = back.value;

DELETE FROM quantity_samples AS q
USING values_to_settle AS slot
WHERE q.owner_id = slot.owner_id AND q.time = slot.time
  AND q.metric_name = slot.metric_name AND q.device_id = slot.device_id
  AND q.source_uuid IS NULL AND q.value = slot.value
  AND NOT EXISTS (
      SELECT 1 FROM values_put_back AS back
      WHERE back.owner_id = slot.owner_id AND back.time = slot.time
        AND back.metric_name = slot.metric_name AND back.device_id = slot.device_id
  );

-- ECG heart rates: the newest upload for a time and device wrote the value.
CREATE TEMP TABLE ecg_deletions ON COMMIT DROP AS
SELECT DISTINCT receipt.owner_id, raw.id AS raw_id, lower(item.sample->>'uuid') AS uuid
FROM healthsave_sync_receipts AS receipt
JOIN raw_ingestion_log AS raw ON raw.id = receipt.raw_log_id
CROSS JOIN LATERAL jsonb_array_elements(
    CASE WHEN jsonb_typeof(raw.raw_payload->'deletions') = 'array'
         THEN raw.raw_payload->'deletions' ELSE '[]'::jsonb END
) AS item(sample)
WHERE receipt.metric = 'ecg'
  AND receipt.owner_id IS NOT NULL
  AND receipt.status = 'processed'
  AND raw.source_type = 'healthsave'
  AND raw.processed
  AND item.sample->>'uuid' IS NOT NULL;

CREATE TEMP TABLE ecg_values ON COMMIT DROP AS
SELECT DISTINCT ON (sent.owner_id, sent.sample_time, device.id)
       sent.owner_id, sent.sample_time, device.id AS device_id, sent.uuid, sent.value,
       EXISTS (
           SELECT 1 FROM ecg_deletions AS deletion
           WHERE deletion.owner_id = sent.owner_id AND deletion.uuid = sent.uuid
             AND deletion.raw_id >= sent.raw_id
       ) AS deleted
FROM (
    SELECT receipt.owner_id, raw.id AS raw_id, lower(item.sample->>'uuid') AS uuid,
           item.wire_position,
           CASE WHEN pg_input_is_valid(item.sample->>'start', 'timestamp with time zone')
                THEN (item.sample->>'start')::timestamptz END AS sample_time,
           CASE WHEN pg_input_is_valid(item.sample->>'averageHeartRate', 'double precision')
                THEN (item.sample->>'averageHeartRate')::double precision END AS value,
           COALESCE(NULLIF(btrim(COALESCE(
               item.sample->>'source', item.sample->>'source_id', item.sample->>'sourceName',
               item.sample->>'device', item.sample->>'deviceName', item.sample->>'device_id'
           )), ''), 'HealthSave') AS device_type
    FROM healthsave_sync_receipts AS receipt
    JOIN raw_ingestion_log AS raw ON raw.id = receipt.raw_log_id
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE WHEN jsonb_typeof(raw.raw_payload->'samples') = 'array'
             THEN raw.raw_payload->'samples' ELSE '[]'::jsonb END
    ) WITH ORDINALITY AS item(sample, wire_position)
    WHERE receipt.metric = 'ecg'
      AND receipt.owner_id IS NOT NULL
      AND receipt.status = 'processed'
      AND raw.source_type = 'healthsave'
      AND raw.processed
      AND raw.raw_payload->>'metric' = 'ecg'
) AS sent
JOIN devices AS device ON device.device_type = sent.device_type
WHERE sent.sample_time IS NOT NULL AND sent.value IS NOT NULL
ORDER BY sent.owner_id, sent.sample_time, device.id, sent.raw_id DESC, sent.wire_position DESC;

DELETE FROM quantity_samples AS q
USING ecg_values AS ecg
WHERE ecg.deleted
  AND q.owner_id = ecg.owner_id AND q.time = ecg.sample_time AND q.device_id = ecg.device_id
  AND q.metric_name = 'ecg_average_heart_rate'
  AND q.source_uuid IS NULL AND q.value = ecg.value AND q.unit = 'bpm';

-- Nothing else says which ECG a value is, so a later deletion needs the name here.
UPDATE quantity_samples AS q
SET source_uuid = ecg.uuid
FROM ecg_values AS ecg
WHERE NOT ecg.deleted AND ecg.uuid IS NOT NULL
  AND q.owner_id = ecg.owner_id AND q.time = ecg.sample_time AND q.device_id = ecg.device_id
  AND q.metric_name = 'ecg_average_heart_rate'
  AND q.source_uuid IS NULL AND q.value = ecg.value AND q.unit = 'bpm';

COMMIT;
