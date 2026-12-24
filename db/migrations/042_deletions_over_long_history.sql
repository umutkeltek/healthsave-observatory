-- 042_deletions_over_long_history.sql
--
-- An upload with deletions no longer fails on a server with years of history.
--
-- The big tables are kept in one part per week, and PostgreSQL holds a lock on
-- every part a transaction has touched, and on each of its indexes, until that
-- transaction ends. A deletion names only the sample, not its time, so all weeks
-- had to be read; and a change to the whole table locks all weeks as well. With
-- years of history that was more than the server has room for, and the upload
-- ended with "out of shared memory".
--
-- Now half a year is read at a time, in a block that is rolled back, which gives
-- its locks back. Then only the weeks that hold a deleted sample are changed,
-- each by its own name. What is removed or put back is the same as before.
-- A week the owner has compressed can only be changed through the whole table.
--
-- Additive only: no table, index or row changes, so this needs no lock on the
-- history either. An older version keeps working on this schema.
BEGIN;

-- The time the given tables cover, cut where their weekly parts begin.
CREATE OR REPLACE FUNCTION history_parts(target_tables TEXT[], parts_each INTEGER)
RETURNS TABLE (starts TIMESTAMPTZ, ends TIMESTAMPTZ)
LANGUAGE sql STABLE
SET search_path TO public, pg_temp
AS $$
    WITH chunks AS MATERIALIZED (
        SELECT chunk.range_start, chunk.range_end
        FROM timescaledb_information.chunks AS chunk
        WHERE chunk.hypertable_schema = 'public' AND chunk.hypertable_name = ANY(target_tables)
    ), cuts AS (
        SELECT range_start AS cut FROM chunks UNION SELECT range_end FROM chunks
    ), spans AS (
        SELECT cut AS span_start, lead(cut) OVER (ORDER BY cut) AS span_end,
               (row_number() OVER (ORDER BY cut) - 1) / parts_each AS part_group
        FROM cuts
    )
    SELECT min(span_start), max(span_end)
    FROM spans
    WHERE span_end IS NOT NULL
    GROUP BY part_group
    ORDER BY 1
$$;

DO $$
BEGIN
    IF to_regtype('public.quantity_reading') IS NULL THEN
        CREATE TYPE public.quantity_reading AS (
            slot_time TIMESTAMPTZ, workspace_id UUID, metric_id TEXT, stream_id UUID, id UUID,
            status TEXT, uuid TEXT, numeric_value DOUBLE PRECISION, canonical_unit TEXT,
            recorded_at TIMESTAMPTZ, plugin_id TEXT, raw_id BIGINT
        );
    END IF;
    IF to_regtype('public.quantity_slot') IS NULL THEN
        CREATE TYPE public.quantity_slot AS (
            "time" TIMESTAMPTZ, device_id INTEGER, value DOUBLE PRECISION, unit TEXT,
            source_id TEXT, source_uuid TEXT, device_type TEXT, part TEXT
        );
    END IF;
END $$;

-- The function of migration 040. What it decides is unchanged; the rows it
-- decides on are read half a year at a time.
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
    part RECORD;
    changed_part TEXT;
    compressed_here BOOLEAN;
    first_time TIMESTAMPTZ;
    last_time TIMESTAMPTZ;
    times_here TIMESTAMPTZ[];
    readings_here quantity_reading[];
    slots_here quantity_slot[];
    slot_times TIMESTAMPTZ[] := '{}';
    all_readings quantity_reading[] := '{}';
    all_slots quantity_slot[] := '{}';
    put_back_slots quantity_slot[];
    removed_slots quantity_slot[];
BEGIN
FOR part IN SELECT * FROM history_parts(ARRAY['canonical_observations', 'quantity_samples'], 26) LOOP
    times_here := NULL;
    readings_here := NULL;
    slots_here := NULL;
    BEGIN
        SELECT array_agg(found.sample_time) INTO times_here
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
              AND c.interval_start >= part.starts AND c.interval_start < part.ends
            UNION
            SELECT q.time
            FROM quantity_samples AS q
            JOIN (SELECT DISTINCT unnest(deleted_uuids) AS uuid) AS wanted
              ON wanted.uuid = q.source_uuid
            WHERE q.owner_id = target_owner AND q.metric_name = stored_metric
              AND q.time >= part.starts AND q.time < part.ends
        ) AS found;

        IF times_here IS NOT NULL THEN
            SELECT array_agg(ROW(
                c.interval_start, c.workspace_id, c.metric_id, c.stream_id, c.id, c.status,
                lower(c.source_record_uid), c.numeric_value, c.canonical_unit, c.recorded_at,
                c.provenance->>'source_plugin_id',
                CASE WHEN pg_input_is_valid(c.provenance->>'raw_payload_ref', 'bigint')
                     THEN (c.provenance->>'raw_payload_ref')::bigint END
            )::quantity_reading) INTO readings_here
            FROM canonical_observations AS c
            JOIN unnest(times_here) AS slot_time(at) ON slot_time.at = c.interval_start
            WHERE c.owner_id = target_owner
              AND c.metric_id = canonical_metric
              AND c.normalizer_id = 'apple_health'
              AND c.status IN ('active', 'superseded')
              AND c.value_type = 'quantity'
              AND c.interval_start >= part.starts AND c.interval_start < part.ends;

            SELECT array_agg(ROW(
                q.time, q.device_id, q.value, q.unit, q.source_id, q.source_uuid, d.device_type,
                q.tableoid::regclass::text
            )::quantity_slot) INTO slots_here
            FROM quantity_samples AS q
            JOIN unnest(times_here) AS slot_time(at) ON slot_time.at = q.time
            JOIN devices AS d ON d.id = q.device_id
            WHERE q.owner_id = target_owner AND q.metric_name = stored_metric
              AND q.time >= part.starts AND q.time < part.ends;
        END IF;
        RAISE EXCEPTION USING ERRCODE = 'HS042';
    EXCEPTION WHEN SQLSTATE 'HS042' THEN NULL;
    END;
    slot_times := slot_times || times_here;
    all_readings := all_readings || readings_here;
    all_slots := all_slots || slots_here;
END LOOP;

IF cardinality(all_slots) = 0 THEN
    RETURN;
END IF;

WITH readings AS MATERIALIZED (
    SELECT * FROM unnest(all_readings)
), gone AS MATERIALIZED (
    SELECT * FROM readings WHERE uuid = ANY(deleted_uuids)
), kept AS MATERIALIZED (
    SELECT * FROM readings
    WHERE status = 'active' AND numeric_value IS NOT NULL
      AND (uuid IS NULL OR uuid <> ALL(deleted_uuids))
), slots AS MATERIALIZED (
    SELECT * FROM unnest(all_slots)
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
), removable AS MATERIALIZED (
    SELECT time, device_id FROM victims
    UNION
    SELECT time, device_id FROM slots WHERE source_uuid = ANY(deleted_uuids)
    EXCEPT
    SELECT time, device_id FROM put_back
)
SELECT ARRAY(SELECT ROW(time, device_id, numeric_value, canonical_unit, NULL, uuid, NULL, NULL)::quantity_slot
             FROM put_back),
       ARRAY(SELECT ROW(time, device_id, NULL, NULL, NULL, NULL, NULL, NULL)::quantity_slot
             FROM removable)
INTO put_back_slots, removed_slots;

-- Waits for a compression that is under way, and keeps a new one from starting.
FOR changed_part IN SELECT DISTINCT slot.part FROM unnest(all_slots) AS slot ORDER BY 1 LOOP
    EXECUTE format('LOCK TABLE %s IN ROW EXCLUSIVE MODE', changed_part);
END LOOP;

SELECT EXISTS (
    SELECT 1 FROM timescaledb_information.chunks AS chunk
    WHERE chunk.hypertable_schema = 'public' AND chunk.hypertable_name = 'quantity_samples'
      AND chunk.is_compressed
      AND to_regclass(format('%I.%I', chunk.chunk_schema, chunk.chunk_name))
          IN (SELECT slot.part::regclass FROM unnest(all_slots) AS slot)
) INTO compressed_here;

-- Written into the statement, these keep a compressed week from being unpacked whole.
SELECT min(at), max(at) INTO first_time, last_time FROM unnest(slot_times) AS at;

FOR changed_part IN
    SELECT CASE WHEN compressed_here THEN 'quantity_samples' ELSE slot.part END
    FROM unnest(all_slots) AS slot
    JOIN unnest(put_back_slots || removed_slots) AS changed
      ON changed.time = slot.time AND changed.device_id = slot.device_id
    GROUP BY 1
    ORDER BY min(slot.time)
LOOP
    EXECUTE format($sql$
        UPDATE %s AS q
        SET value = slot.value, unit = slot.unit, source_uuid = slot.source_uuid
        FROM unnest($1) AS slot
        WHERE q.owner_id = $2 AND q.metric_name = $3
          AND q.time = slot.time AND q.device_id = slot.device_id
          AND q.time BETWEEN %L AND %L
    $sql$, changed_part, first_time, last_time) USING put_back_slots, target_owner, stored_metric;
    EXECUTE format($sql$
        DELETE FROM %s AS q
        USING unnest($1) AS slot
        WHERE q.owner_id = $2 AND q.metric_name = $3
          AND q.time = slot.time AND q.device_id = slot.device_id
          AND q.time BETWEEN %L AND %L
    $sql$, changed_part, first_time, last_time) USING removed_slots, target_owner, stored_metric;
END LOOP;
END;
$$;

COMMIT;
