-- 043_day_totals_by_local_date.sql
--
-- A day's total is filed under the phone's own date.
--
-- `daily_activity` took the UTC date of the phone's midnight. East of UTC that is
-- the day before, and after a flight two days could meet on one date, where the
-- later upload replaced a right value. HealthSave names the day itself in every
-- upload since 1.8.0 of the app, and the uploads are kept in `raw_ingestion_log`.
-- So the server can look up which day each stored value belongs to.
--
-- `refile_day_totals()` moves a stored value only when an upload for that date is
-- still there, holds the same number and names the day. Everything else stays as it
-- is. In `canonical_observations`, of two totals one phone sent for
-- the same day only the last one stays active.
--
-- Nothing is lost: `day_total_moves` keeps every changed row as it was, and
-- `undo_day_total_moves()` puts those rows back. A row that a later upload has
-- changed since is left alone.
--
-- Safe to run again: a second run moves nothing. After the way back, or after some
-- time on an older version, it finds the days that stand on their old dates again.
BEGIN;

-- The day a stored day total belongs to: the date the phone gave it, or the date of
-- its midnight at the phone's own offset. NULL when the row holds neither.
CREATE OR REPLACE FUNCTION day_total_date(starts TIMESTAMPTZ, provenance JSONB)
RETURNS DATE
LANGUAGE sql STABLE
AS $$
    SELECT COALESCE(
        CASE WHEN pg_input_is_valid(provenance->>'local_date', 'date')
             THEN (provenance->>'local_date')::date END,
        CASE WHEN pg_input_is_valid(provenance->>'tz_offset_minutes', 'integer')
             THEN (starts AT TIME ZONE 'UTC'
                   + (provenance->>'tz_offset_minutes')::integer * interval '1 minute')::date END
    )
$$;

CREATE TABLE IF NOT EXISTS day_total_moves (
    id             BIGSERIAL PRIMARY KEY,
    moved_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    undone_at      TIMESTAMPTZ,
    owner_id       UUID NOT NULL,
    -- A row of daily_activity, before and after. NULL: there was, or is, no row.
    device_id      INT,
    date           DATE,
    row_before     JSONB,
    row_after      JSONB,
    -- Or a total in canonical_observations that gave way to a later one.
    observation_id UUID,
    interval_start TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_day_total_moves_open
    ON day_total_moves (owner_id, device_id, date) WHERE undone_at IS NULL;

-- Sets the status of canonical rows in the weeks that hold them, each week by its
-- own name, so that the other weeks are not locked (see migration 042).
CREATE OR REPLACE FUNCTION set_observation_status(ids UUID[], starts TIMESTAMPTZ[], new_status TEXT)
RETURNS BIGINT
LANGUAGE plpgsql
SET search_path TO public, pg_temp
SET plan_cache_mode TO force_custom_plan
AS $$
DECLARE
    span RECORD;
    week RECORD;
    found_parts JSONB;
    parts JSONB := '[]';
    changed BIGINT;
    total BIGINT := 0;
BEGIN
    IF COALESCE(cardinality(ids), 0) = 0 THEN
        RETURN 0;
    END IF;
    FOR span IN
        SELECT * FROM history_parts(ARRAY['canonical_observations'], 26) AS part
        WHERE EXISTS (SELECT 1 FROM unnest(set_observation_status.starts) AS wanted(at)
                      WHERE wanted.at >= part.starts AND wanted.at < part.ends)
    LOOP
        found_parts := NULL;
        BEGIN
            SELECT jsonb_agg(here) INTO found_parts
            FROM (
                SELECT c.tableoid::regclass::text AS name,
                       min(c.interval_start) AS low, max(c.interval_start) AS high
                FROM canonical_observations AS c
                WHERE c.interval_start >= span.starts AND c.interval_start < span.ends
                  AND c.interval_start = ANY(set_observation_status.starts) AND c.id = ANY(ids)
                GROUP BY 1
            ) AS here;
            RAISE EXCEPTION USING ERRCODE = 'HS042';
        EXCEPTION WHEN SQLSTATE 'HS042' THEN NULL;
        END;
        parts := parts || COALESCE(found_parts, '[]');
    END LOOP;

    -- Waits for a compression that is under way, and keeps a new one from starting.
    FOR week IN SELECT * FROM jsonb_to_recordset(parts) AS p(name TEXT, low TIMESTAMPTZ) ORDER BY low LOOP
        EXECUTE format('LOCK TABLE %s IN ROW EXCLUSIVE MODE', week.name);
    END LOOP;
    -- A week the owner has compressed can only be changed through the whole table. Its
    -- first and last time, written into the statement, keep the other weeks out of it.
    -- One week can hold more rows than TimescaleDB unpacks for one statement by default.
    PERFORM set_config(name, '0', true) FROM pg_settings
    WHERE name = 'timescaledb.max_tuples_decompressed_per_dml_transaction';
    FOR week IN
        SELECT CASE WHEN chunk.is_compressed THEN 'canonical_observations' ELSE p.name END AS name,
               p.low, p.high
        FROM jsonb_to_recordset(parts) AS p(name TEXT, low TIMESTAMPTZ, high TIMESTAMPTZ)
        LEFT JOIN timescaledb_information.chunks AS chunk
          ON chunk.hypertable_schema = 'public' AND chunk.hypertable_name = 'canonical_observations'
         AND to_regclass(format('%I.%I', chunk.chunk_schema, chunk.chunk_name)) = p.name::regclass
        ORDER BY p.low
    LOOP
        EXECUTE format($sql$
            UPDATE %s AS c SET status = $1
            WHERE c.id = ANY($2) AND c.interval_start = ANY($3) AND c.status <> $1
              AND c.interval_start BETWEEN %L AND %L
        $sql$, week.name, week.low, week.high)
        USING new_status, ids, starts;
        GET DIAGNOSTICS changed = ROW_COUNT;
        total := total + changed;
    END LOOP;
    RETURN total;
END;
$$;

CREATE OR REPLACE FUNCTION refile_day_totals(
    OUT days_moved BIGINT,
    OUT days_right BIGINT,
    OUT days_left BIGINT,
    OUT totals_replaced BIGINT
)
LANGUAGE plpgsql
SET search_path TO public, pg_temp
SET timezone TO 'UTC'
SET max_parallel_workers_per_gather TO 0
SET enable_mergejoin TO off
SET client_min_messages TO warning
SET plan_cache_mode TO force_custom_plan
AS $$
DECLARE
    span RECORD;
    low TIMESTAMPTZ;
    high TIMESTAMPTZ;
    found_ids UUID[];
    found_starts TIMESTAMPTZ[];
    found_owners UUID[];
    ids UUID[] := '{}';
    starts TIMESTAMPTZ[] := '{}';
    owners UUID[] := '{}';
BEGIN
LOCK TABLE daily_activity IN SHARE ROW EXCLUSIVE MODE;
DROP TABLE IF EXISTS sent_totals, last_named, stored_cells, day_cells, day_changes;

-- Every value the stored uploads wrote to daily_activity: the date it was filed
-- under, and the day the phone gave it. A later upload has a larger raw_id.
CREATE TEMP TABLE sent_totals AS
WITH uploads AS (
    SELECT DISTINCT raw.id AS raw_id, receipt.metric, raw.raw_payload,
           COALESCE(receipt.owner_id, '00000000-0000-0000-0000-000000000001'::uuid) AS owner_id
    FROM healthsave_sync_receipts AS receipt
    JOIN raw_ingestion_log AS raw ON raw.id = receipt.raw_log_id
    WHERE receipt.status = 'processed'
      AND receipt.metric IN (
          'activity_summaries', 'step_count', 'distance_walking_running', 'flights_climbed',
          'active_energy_burned', 'basal_energy_burned', 'apple_exercise_time')
      AND raw.source_type = 'healthsave' AND raw.processed
      AND jsonb_typeof(raw.raw_payload->'samples') = 'array'
), samples AS (
    SELECT upload.raw_id, upload.metric, upload.owner_id, one.sample, one.place,
           COALESCE(NULLIF(btrim(COALESCE(
               one.sample->>'source', one.sample->>'source_id', one.sample->>'sourceName',
               one.sample->>'device', one.sample->>'deviceName', one.sample->>'device_id'
           )), ''), 'HealthSave') AS device_type,
           CASE WHEN position('T' IN one.sample->>'date') > 0 THEN
                    CASE WHEN pg_input_is_valid(one.sample->>'date', 'timestamp with time zone')
                         THEN (one.sample->>'date')::timestamptz::date END
                WHEN pg_input_is_valid(one.sample->>'date', 'date')
                    THEN (one.sample->>'date')::date
           END AS filed,
           CASE WHEN one.sample->>'localDate' ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
                 AND pg_input_is_valid(one.sample->>'localDate', 'date')
                THEN (one.sample->>'localDate')::date
           END AS named
    FROM uploads AS upload
    CROSS JOIN LATERAL jsonb_array_elements(upload.raw_payload->'samples')
        WITH ORDINALITY AS one(sample, place)
    WHERE jsonb_typeof(one.sample) = 'object'
      AND (upload.metric = 'activity_summaries'
           OR one.sample->>'aggregation' = 'day_total'
           -- What HealthSave up to 1.7.2 sent as a day's total.
           OR (one.sample->>'aggregation' IS NULL
               AND COALESCE(one.sample->>'uuid', one.sample->>'id',
                            one.sample->>'source_record_uid') IS NULL
               AND lower(regexp_replace(btrim(COALESCE(one.sample->>'source', '')), '\s+', ' ', 'g'))
                   = 'healthkit statistics'))
)
SELECT s.owner_id, device.id AS device_id, field.stored AS col, s.filed,
       CASE WHEN s.named - s.filed IN (0, 1) THEN s.named END AS day,
       CASE WHEN field.whole THEN trunc((s.sample->>field.sent)::double precision)
            ELSE (s.sample->>field.sent)::double precision END AS value,
       s.raw_id, s.place * 100 + field.place AS place
FROM samples AS s
JOIN devices AS device ON device.device_type = s.device_type
JOIN (VALUES
    ('activity_summaries', 'steps', 'steps', TRUE, 1),
    ('activity_summaries', 'distance', 'distance_m', FALSE, 2),
    ('activity_summaries', 'flights_climbed', 'floors_climbed', TRUE, 3),
    ('activity_summaries', 'active_energy', 'active_calories', FALSE, 4),
    ('activity_summaries', 'activeEnergyBurned', 'active_calories', FALSE, 5),
    ('activity_summaries', 'basal_energy', 'total_calories', FALSE, 6),
    ('activity_summaries', 'exercise_minutes', 'active_minutes', TRUE, 7),
    ('activity_summaries', 'appleExerciseTime', 'active_minutes', TRUE, 8),
    ('activity_summaries', 'stand_hours', 'stand_hours', TRUE, 9),
    ('activity_summaries', 'appleStandHours', 'stand_hours', TRUE, 10),
    ('step_count', 'qty', 'steps', TRUE, 1),
    ('distance_walking_running', 'qty', 'distance_m', FALSE, 1),
    ('flights_climbed', 'qty', 'floors_climbed', TRUE, 1),
    ('active_energy_burned', 'qty', 'active_calories', FALSE, 1),
    ('basal_energy_burned', 'qty', 'total_calories', FALSE, 1),
    ('apple_exercise_time', 'qty', 'active_minutes', TRUE, 1)
) AS field(metric, sent, stored, whole, place) ON field.metric = s.metric
WHERE s.filed IS NOT NULL
  AND pg_input_is_valid(s.sample->>field.sent, 'double precision')
  AND (s.sample->>field.sent)::double precision >= 0
  AND (s.sample->>field.sent)::double precision < 'infinity';

-- The last total the phone sent for each day.
CREATE TEMP TABLE last_named AS
SELECT DISTINCT ON (owner_id, device_id, col, day) *
FROM sent_totals
WHERE day IS NOT NULL
ORDER BY owner_id, device_id, col, day, raw_id DESC, place DESC;

-- Every stored value of the same phones. `day` is the day it belongs to: the one that
-- the last upload for this date names, when it holds the same number. A value that is
-- already the last one the phone sent for that very day is right.
CREATE TEMP TABLE stored_cells AS
WITH last_filed AS (
    SELECT DISTINCT ON (owner_id, device_id, col, filed) *
    FROM sent_totals
    ORDER BY owner_id, device_id, col, filed, raw_id DESC, place DESC
)
SELECT a.owner_id, a.device_id, cell.col, a.date, cell.value, proof.raw_id, proof.place, proof.day,
       sent.raw_id IS NOT NULL AND sent.day IS NULL AS last_names_no_day
FROM daily_activity AS a
CROSS JOIN LATERAL (VALUES
    ('steps', a.steps::double precision),
    ('distance_m', a.distance_m),
    ('floors_climbed', a.floors_climbed::double precision),
    ('active_calories', a.active_calories),
    ('total_calories', a.total_calories),
    ('active_minutes', a.active_minutes::double precision),
    ('stand_hours', a.stand_hours::double precision),
    ('avg_hr', a.avg_hr),
    ('max_hr', a.max_hr)
) AS cell(col, value)
LEFT JOIN last_filed AS sent
  ON sent.owner_id = a.owner_id AND sent.device_id = a.device_id
 AND sent.col = cell.col AND sent.filed = a.date
LEFT JOIN last_named AS named
  ON named.owner_id = a.owner_id AND named.device_id = a.device_id
 AND named.col = cell.col AND named.day = a.date
LEFT JOIN LATERAL (
    SELECT upload.day, upload.raw_id, upload.place
    FROM (VALUES (1, sent.day, sent.value, sent.raw_id, sent.place),
                 (2, named.day, named.value, named.raw_id, named.place)
         ) AS upload(turn, day, value, raw_id, place)
    WHERE upload.day IS NOT NULL
      AND abs(cell.value - upload.value) <= 1e-9 * greatest(1, abs(cell.value))
    ORDER BY upload.turn LIMIT 1
) AS proof ON TRUE
WHERE cell.value IS NOT NULL
  AND (a.owner_id, a.device_id) IN (SELECT owner_id, device_id FROM sent_totals);

-- A stored number that is not the last one: the way back, or an older version, has put
-- it there again. An older upload proves its day, unless an upload for this date that
-- names no day holds the same number. The statistics keep this to one pass over the uploads.
ANALYZE stored_cells;
UPDATE stored_cells AS cell
SET day = older.day, raw_id = older.raw_id, place = older.place
FROM (
    SELECT DISTINCT ON (owner_id, device_id, col, date) *
    FROM (
        SELECT here.owner_id, here.device_id, here.col, here.date,
               1 AS turn, sent.day, sent.raw_id, sent.place
        FROM stored_cells AS here
        JOIN sent_totals AS sent
          ON sent.owner_id = here.owner_id AND sent.device_id = here.device_id
         AND sent.col = here.col AND sent.filed = here.date
        WHERE here.day IS NULL AND NOT here.last_names_no_day
          AND abs(here.value - sent.value) <= 1e-9 * greatest(1, abs(here.value))
        UNION ALL
        SELECT here.owner_id, here.device_id, here.col, here.date,
               2, sent.day, sent.raw_id, sent.place
        FROM stored_cells AS here
        JOIN sent_totals AS sent
          ON sent.owner_id = here.owner_id AND sent.device_id = here.device_id
         AND sent.col = here.col AND sent.day = here.date
        WHERE here.day IS NULL AND NOT here.last_names_no_day
          AND abs(here.value - sent.value) <= 1e-9 * greatest(1, abs(here.value))
    ) AS same_number
    ORDER BY owner_id, device_id, col, date, day IS NOT NULL, turn, raw_id DESC, place DESC
) AS older
WHERE older.day IS NOT NULL
  AND cell.owner_id = older.owner_id AND cell.device_id = older.device_id
  AND cell.col = older.col AND cell.date = older.date;

-- `day` is still NULL where no upload proves the value: it stays.
CREATE TEMP TABLE day_cells AS
WITH runs AS (
    -- Values that belong one day later, on dates next to each other, move together.
    SELECT *, CASE WHEN day = date + 1 THEN
                  date - (row_number() OVER (
                      PARTITION BY owner_id, device_id, col, day IS NOT DISTINCT FROM date + 1
                      ORDER BY date))::integer
              END AS run
    FROM stored_cells
), ends AS (
    SELECT *, CASE WHEN run IS NOT NULL THEN
                  max(date) OVER (PARTITION BY owner_id, device_id, col, run) END AS last_date
    FROM runs
)
SELECT e.owner_id, e.device_id, e.col, e.date, e.value, e.raw_id, e.place, e.day,
       -- The place after the run holds a value nobody can name a day for: the run stays.
       next_cell.date IS NOT NULL AND next_cell.day IS NULL AS blocked
FROM ends AS e
LEFT JOIN stored_cells AS next_cell
  ON next_cell.owner_id = e.owner_id AND next_cell.device_id = e.device_id
 AND next_cell.col = e.col AND next_cell.date = e.last_date + 1;

-- That last total goes to the date of its day.
CREATE TEMP TABLE day_changes AS
WITH places AS (
    SELECT owner_id, device_id, col, date, value AS old_value
    FROM day_cells
    WHERE day IS NOT NULL AND NOT blocked
    UNION ALL
    SELECT mover.owner_id, mover.device_id, mover.col, mover.date + 1, NULL
    FROM day_cells AS mover
    WHERE mover.day = mover.date + 1 AND NOT mover.blocked
      AND NOT EXISTS (SELECT 1 FROM day_cells AS taken
                      WHERE taken.owner_id = mover.owner_id AND taken.device_id = mover.device_id
                        AND taken.col = mover.col AND taken.date = mover.date + 1)
), filled AS (
    SELECT place.*,
           -- The stored number itself where it only changes its place.
           COALESCE(stored.value, named.value) AS new_value
    FROM places AS place
    LEFT JOIN last_named AS named
      ON named.owner_id = place.owner_id AND named.device_id = place.device_id
     AND named.col = place.col AND named.day = place.date
    LEFT JOIN day_cells AS stored
      ON stored.owner_id = place.owner_id AND stored.device_id = place.device_id
     AND stored.col = place.col AND stored.day = place.date
     AND stored.raw_id = named.raw_id AND stored.place = named.place
)
SELECT owner_id, device_id, date,
       jsonb_object_agg(col, CASE WHEN col IN ('steps', 'floors_climbed', 'active_minutes', 'stand_hours')
                                  THEN to_jsonb(new_value::integer) ELSE to_jsonb(new_value) END) AS changed
FROM filled
WHERE new_value IS DISTINCT FROM old_value
GROUP BY owner_id, device_id, date;

INSERT INTO day_total_moves (owner_id, device_id, date, row_before, row_after)
SELECT after.owner_id, after.device_id, after.date, after.row_before,
       CASE WHEN after.row_after ?| ARRAY['steps', 'distance_m', 'floors_climbed', 'active_calories',
                 'total_calories', 'active_minutes', 'stand_hours', 'avg_hr', 'max_hr']
            THEN after.row_after END
FROM (
    SELECT change.owner_id, change.device_id, change.date,
           CASE WHEN here.date IS NOT NULL THEN jsonb_strip_nulls(to_jsonb(here)) END AS row_before,
           jsonb_strip_nulls(
               CASE WHEN here.date IS NOT NULL THEN to_jsonb(here)
                    ELSE jsonb_build_object('owner_id', change.owner_id, 'device_id', change.device_id,
                                            'date', change.date, 'source_id', day_before.source_id)
               END || change.changed) AS row_after
    FROM day_changes AS change
    LEFT JOIN daily_activity AS here
      ON here.owner_id = change.owner_id AND here.device_id = change.device_id
     AND here.date = change.date
    LEFT JOIN daily_activity AS day_before
      ON day_before.owner_id = change.owner_id AND day_before.device_id = change.device_id
     AND day_before.date = change.date - 1
) AS after;

DELETE FROM daily_activity AS a USING day_changes AS change
WHERE a.owner_id = change.owner_id AND a.device_id = change.device_id AND a.date = change.date;
INSERT INTO daily_activity
SELECT (jsonb_populate_record(NULL::daily_activity, move.row_after)).*
FROM day_total_moves AS move
JOIN day_changes AS change USING (owner_id, device_id, date)
WHERE move.undone_at IS NULL AND move.moved_at = now() AND move.row_after IS NOT NULL;

SELECT count(*) FILTER (WHERE moved), count(*) FILTER (WHERE NOT moved AND NOT unsure),
       count(*) FILTER (WHERE unsure)
INTO days_moved, days_right, days_left
FROM (
    SELECT bool_or(cell.day = cell.date + 1 AND NOT cell.blocked) IS TRUE
               AND EXISTS (SELECT 1 FROM day_changes AS change
                           WHERE change.owner_id = cell.owner_id
                             AND change.device_id = cell.device_id
                             AND change.date IN (cell.date, cell.date + 1)) AS moved,
           bool_or(cell.day IS NULL OR cell.blocked) AS unsure
    FROM day_cells AS cell GROUP BY cell.owner_id, cell.device_id, cell.date
) AS days;
DROP TABLE sent_totals, last_named, stored_cells, day_cells, day_changes;

-- Two totals one phone sent for the same day, from two time zones: the last one
-- counts. Totals of two phone models are two phones, and both stay.
FOR span IN SELECT * FROM history_parts(ARRAY['canonical_observations'], 26) LOOP
    low := span.starts - interval '26 hours';
    high := span.ends + interval '26 hours';
    found_ids := NULL;
    BEGIN
        WITH totals AS MATERIALIZED (
            SELECT c.id, c.interval_start, c.owner_id, c.workspace_id, c.source_id, c.stream_id,
                   c.metric_id, day_total_date(c.interval_start, c.provenance) AS day,
                   CASE WHEN pg_input_is_valid(c.provenance->>'raw_payload_ref', 'bigint')
                        THEN (c.provenance->>'raw_payload_ref')::bigint END AS raw_id
            FROM canonical_observations AS c
            WHERE c.interval_start >= low AND c.interval_start < high
              AND c.status = 'active'
              AND c.normalizer_id = 'apple_health'
              AND c.aggregation_scope = 'owner_all_source_day_total'
        ), counted AS (
            SELECT *, count(*) OVER (
                       PARTITION BY owner_id, workspace_id, source_id, stream_id, metric_id, day
                   ) AS totals_of_day
            FROM totals WHERE day IS NOT NULL
        ), ranked AS (
            SELECT total.*, row_number() OVER (
                       PARTITION BY total.owner_id, total.workspace_id, total.source_id,
                                    total.stream_id, total.metric_id, total.day,
                                    raw.raw_payload->'device'->>'model'
                       ORDER BY COALESCE(total.raw_id, 0) DESC, total.interval_start DESC, total.id DESC
                   ) AS place
            FROM counted AS total
            LEFT JOIN raw_ingestion_log AS raw ON raw.id = total.raw_id
            WHERE total.totals_of_day > 1
        )
        SELECT array_agg(id), array_agg(interval_start), array_agg(owner_id)
        INTO found_ids, found_starts, found_owners
        FROM ranked WHERE place > 1;
        RAISE EXCEPTION USING ERRCODE = 'HS042';
    EXCEPTION WHEN SQLSTATE 'HS042' THEN NULL;
    END;
    IF found_ids IS NOT NULL THEN
        ids := ids || found_ids;
        starts := starts || found_starts;
        owners := owners || found_owners;
    END IF;
END LOOP;
INSERT INTO day_total_moves (owner_id, observation_id, interval_start)
SELECT DISTINCT loser.owner_id, loser.id, loser.at
FROM unnest(owners, ids, starts) AS loser(owner_id, id, at);
totals_replaced := set_observation_status(ids, starts, 'superseded');
END;
$$;

-- The way back. A day that an upload has changed since the move stays as it is now.
CREATE OR REPLACE FUNCTION undo_day_total_moves(
    OUT days_put_back BIGINT,
    OUT days_changed_since BIGINT,
    OUT totals_put_back BIGINT
)
LANGUAGE plpgsql
SET search_path TO public, pg_temp
AS $$
DECLARE
    run TIMESTAMPTZ;
    same BIGINT[];
    put_back BIGINT[] := '{}';
BEGIN
LOCK TABLE daily_activity IN SHARE ROW EXCLUSIVE MODE;
-- The last run first: a day that moved in two runs goes back step by step.
FOR run IN
    SELECT DISTINCT moved_at FROM day_total_moves
    WHERE undone_at IS NULL AND observation_id IS NULL ORDER BY moved_at DESC
LOOP
    SELECT COALESCE(array_agg(move.id), '{}') INTO same
    FROM day_total_moves AS move
    LEFT JOIN daily_activity AS here
      ON here.owner_id = move.owner_id AND here.device_id = move.device_id AND here.date = move.date
    WHERE move.undone_at IS NULL AND move.observation_id IS NULL AND move.moved_at = run
      AND CASE WHEN here.date IS NOT NULL THEN jsonb_strip_nulls(to_jsonb(here)) END
          IS NOT DISTINCT FROM move.row_after;

    DELETE FROM daily_activity AS a USING day_total_moves AS move
    WHERE move.id = ANY(same)
      AND a.owner_id = move.owner_id AND a.device_id = move.device_id AND a.date = move.date;
    INSERT INTO daily_activity
    SELECT (jsonb_populate_record(NULL::daily_activity, move.row_before)).*
    FROM day_total_moves AS move
    WHERE move.id = ANY(same) AND move.row_before IS NOT NULL;
    put_back := put_back || same;
END LOOP;
SELECT count(*) FILTER (WHERE is_back), count(*) FILTER (WHERE NOT is_back)
INTO days_put_back, days_changed_since
FROM (
    SELECT bool_or(id = ANY(put_back)) AS is_back FROM day_total_moves
    WHERE undone_at IS NULL AND observation_id IS NULL
    GROUP BY owner_id, device_id, date
) AS days;

SELECT set_observation_status(array_agg(observation_id), array_agg(interval_start), 'active')
INTO totals_put_back
FROM day_total_moves WHERE undone_at IS NULL AND observation_id IS NOT NULL;

UPDATE day_total_moves SET undone_at = now()
WHERE undone_at IS NULL AND (observation_id IS NOT NULL OR id = ANY(put_back));
END;
$$;

DO $$
DECLARE
    done RECORD;
BEGIN
    SELECT * INTO done FROM refile_day_totals();
    IF done.days_moved + done.days_right + done.days_left + done.totals_replaced > 0 THEN
        RAISE NOTICE 'Day totals: % days moved to the date the phone gave them, % days were right already, % days left as they are, because no stored upload proves their date, or because such a day stands in their way. % second totals of a day no longer count.',
            done.days_moved, done.days_right, done.days_left, done.totals_replaced;
    END IF;
END $$;

COMMIT;
