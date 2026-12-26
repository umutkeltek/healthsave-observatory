from datetime import datetime
from uuid import UUID

from contracts._base import DEFAULT_WORKSPACE_ID
from normalization.identity import resolve_apple_origin
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_HEALTH_AGE_SAMPLES = text(
    """
    WITH apple AS NOT MATERIALIZED (
        -- An Android phone's readings carry its record id and do not count here. One that the
        -- iPhone had sent as well, without an id, still does, under the iPhone's own name.
        SELECT o.metric_id, o.interval_start, o.interval_end, o.numeric_value, o.code,
               COALESCE(shared.sender->'provenance', o.provenance) AS provenance,
               o.aggregation_scope, o.recorded_at, o.status, o.source_record_uid,
               COALESCE(CAST(shared.sender->>'stream_id' AS uuid), o.stream_id) AS stream_id
        FROM canonical_observations o
        LEFT JOIN phone_shared_values shared
          ON o.provenance ? 'phone_record_id'
         AND shared.owner_id = o.owner_id
         AND shared.dedup_key = o.dedup_key
         AND shared.interval_start = o.interval_start
        WHERE o.owner_id = :owner_id
          AND o.workspace_id = :workspace_id
          AND o.normalizer_id = 'apple_health'
          AND o.interval_start >= :start_at
          AND o.interval_start < :now
          AND ((o.provenance ? 'phone_record_id') IS NOT TRUE OR shared.sender IS NOT NULL)
    ), cardio AS NOT MATERIALIZED (
        SELECT a.*
        FROM apple a
        WHERE a.metric_id IN ('workout.session', 'vital.heart_rate')
          AND a.status = 'active'
          AND (a.source_record_uid IS NOT NULL OR NOT EXISTS (
              SELECT 1 FROM apple known
              WHERE known.metric_id = a.metric_id
                AND known.source_record_uid IS NOT NULL
                AND known.stream_id = a.stream_id
                AND known.interval_start = a.interval_start
                AND known.interval_end = a.interval_end
                AND known.code IS NOT DISTINCT FROM a.code
                AND known.numeric_value IS NOT DISTINCT FROM a.numeric_value
          ))
    ), workouts AS (
        SELECT unnest(range_agg(tstzrange(
            interval_start, LEAST(interval_end, :complete_end), '[)'
        ))) AS window
        FROM cardio
        WHERE metric_id = 'workout.session'
          AND interval_start >= :complete_start
          AND interval_start < :complete_end
          AND interval_end > interval_start
    ), samples AS (
        SELECT a.metric_id AS metric, a.interval_start AS start, a.interval_end AS "end",
               a.numeric_value AS number, a.code, a.provenance->>'writer_bundle_id' AS writer,
               COALESCE(legacy.matches, 0) AS legacy_writer_matches,
               NULLIF(a.stream_id, :unnamed_stream)::text AS name_key, a.recorded_at
        FROM apple a
        LEFT JOIN LATERAL (
            SELECT count(DISTINCT COALESCE(known.provenance->>'writer_bundle_id', '')) AS matches
            FROM apple known
            WHERE a.metric_id IN ('sleep.stage', 'vital.resting_heart_rate')
              AND a.source_record_uid IS NULL
              AND a.provenance->>'writer_bundle_id' IS NULL
              AND known.metric_id = a.metric_id
              AND known.source_record_uid IS NOT NULL
              AND known.interval_start = a.interval_start
              AND (known.interval_end = a.interval_end
                   OR (a.metric_id = 'vital.resting_heart_rate'
                       AND a.interval_end = a.interval_start))
              AND known.code IS NOT DISTINCT FROM a.code
              AND known.numeric_value IS NOT DISTINCT FROM a.numeric_value
              AND known.stream_id = a.stream_id
        ) legacy ON true
        WHERE a.status = 'active' AND (
            a.metric_id IN ('vital.resting_heart_rate', 'sleep.stage')
            OR (a.metric_id IN ('activity.steps', 'activity.exercise_minutes')
                AND a.aggregation_scope = 'owner_all_source_day_total')
        )
        UNION ALL
        SELECT 'vital.heart_rate', date_trunc('minute', hr.interval_start, 'UTC'),
               date_trunc('minute', hr.interval_start, 'UTC'), avg(hr.numeric_value), NULL, NULL,
               0, NULL, max(hr.recorded_at)
        FROM cardio hr
        JOIN workouts
          ON hr.interval_start >= date_trunc('minute', lower(workouts.window), 'UTC')
         AND hr.interval_start < upper(workouts.window)
         AND GREATEST(hr.interval_start, hr.interval_end) >= lower(workouts.window)
        WHERE hr.metric_id = 'vital.heart_rate'
          AND hr.numeric_value > 0
        GROUP BY workouts.window, date_trunc('minute', hr.interval_start, 'UTC')
    )
    SELECT metric, start, "end", number, code, writer, legacy_writer_matches, name_key
    FROM samples
    ORDER BY recorded_at, start
    """
)

_CARDIO_SYNC_PLAN = text(
    """
    SELECT metrics_checked
      FROM healthsave_sync_run_summaries
     WHERE owner_id = :owner_id
       AND client_platform = 'ios'
       AND outcome = 'completed'
       AND intent IN ('latest_changes', 'backfill')
       AND metrics_checked && ARRAY['sleep_analysis', 'activity_summaries', 'workouts', 'ecg']
  ORDER BY COALESCE(client_completed_at, received_at) DESC, received_at DESC
     LIMIT 1
    """
)


async def cardio_sync_plan(session: AsyncSession, owner_id: UUID) -> list[str] | None:
    result = await session.execute(_CARDIO_SYNC_PLAN, {"owner_id": str(owner_id)})
    return result.scalar_one_or_none()


async def apple_health_age_samples(
    session: AsyncSession,
    *,
    owner_id: UUID,
    start_at: datetime,
    complete_start: datetime,
    complete_end: datetime,
    now: datetime,
) -> list[dict]:
    result = await session.execute(
        _HEALTH_AGE_SAMPLES,
        {
            "owner_id": str(owner_id),
            "workspace_id": str(DEFAULT_WORKSPACE_ID),
            "unnamed_stream": resolve_apple_origin(owner_id, "HealthSave").stream_id,
            "start_at": start_at,
            "complete_start": complete_start,
            "complete_end": complete_end,
            "now": now,
        },
    )
    return [dict(row) for row in result.mappings()]
