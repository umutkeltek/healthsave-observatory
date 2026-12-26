"""TimescaleDB adapter for the canonical Observation store (Decision C).

Persists canonical :class:`contracts.observation.Observation` records into
``canonical_observations`` (migration 012) and reads metric time-series back
out. The value tagged-union is flattened onto typed columns at write time
(numeric_value / code / components / value_json) so hot scalar reads stay on an
indexed column; the read side is what the v2 API and the LLM narrator consume.

Mapping helpers are pure (no session) so they unit-test without a database;
the repository methods take an ``AsyncSession`` the caller owns, per the
storage-port discipline.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from contracts.analytical_time import day_boundary_for
from contracts.observation import Observation
from normalization.fusion import preferred_read_scope
from sqlalchemy import bindparam, text

from storage.ports import SERIES_ROW_LIMIT
from storage.timescale.day_totals import keep_one_total_per_day
from storage.timescale.readings_without_id import count_each_reading_once

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class SeriesPoint:
    """One point on a metric series — scalar or coded, with provenance.

    ``tz_offset_minutes`` / ``motion_context`` are the per-sample capture
    context the v2 ingest stamps into the observation's provenance (Plan
    2026-09-03, Eric's asks #4 + #5). Extracted from the provenance JSONB
    at read time; v1 rows and families without the keys carry None.
    """

    t: datetime
    interval_end: datetime
    value: float | None
    code: str | None
    unit: str | None
    source_id: str
    confidence: float | None
    stream_id: str | None = None
    semantic_key: str | None = None
    aggregation_scope: str = "interval_component"
    is_primary: bool = True
    tz_offset_minutes: int | None = None
    motion_context: str | None = None


@dataclass(frozen=True)
class DailyBucket:
    """Every reading of one local day for one source, device stream, scope and unit.

    Readings are fused first (one row per ``semantic_key``, as the raw series
    reads do), so a sample that reached the server by two paths counts once.
    Buckets of different streams or scopes are never merged: two devices stay
    two buckets, and a phone's day total is never added to its own components.
    """

    day: date
    source_id: str
    stream_id: str | None
    aggregation_scope: str
    unit: str | None
    count: int
    numeric_count: int
    mean: float | None
    min: float | None
    max: float | None
    sum: float | None
    latest: float | None
    first_at: datetime
    last_at: datetime
    phone_total: float | None = None


_ANDROID_ONLY = {"phone_record_id", "phone_app_id"}


def observation_columns(obs: Observation) -> dict[str, Any]:
    """Flatten an Observation onto canonical_observations columns (pure)."""
    numeric_value: float | None = None
    code: str | None = None
    components: str | None = None
    value_json: str | None = None
    canonical_unit: str | None = None

    value = obs.value
    if value.type == "quantity":
        numeric_value = value.canonical_value
        canonical_unit = value.canonical_unit
    elif value.type == "categorical":
        code = value.code
    elif value.type == "boolean":
        numeric_value = 1.0 if value.value else 0.0
    elif value.type == "components":
        components = value.model_dump_json()
    else:  # event / waveform / json
        value_json = value.model_dump_json()

    return {
        "id": str(obs.id),
        "owner_id": str(obs.owner_id),
        "workspace_id": str(obs.workspace_id),
        "metric_id": obs.metric_id,
        "ontology_version": obs.ontology_version,
        "value_type": value.type,
        "numeric_value": numeric_value,
        "canonical_unit": canonical_unit,
        "code": code,
        "components": components,
        "value_json": value_json,
        "interval_start": obs.interval_start,
        "interval_end": obs.interval_end,
        "recorded_at": obs.recorded_at,
        "source_id": str(obs.source_id),
        "device_id": str(obs.device_id) if obs.device_id else None,
        "stream_id": str(obs.stream_id) if obs.stream_id else None,
        "exact_ingest_key": obs.exact_ingest_key,
        "semantic_key": obs.semantic_key,
        "semantic_key_version": obs.semantic_key_version,
        "aggregation_scope": obs.aggregation_scope,
        "is_primary": obs.is_primary,
        "raw_payload_id": str(obs.raw_payload_id) if obs.raw_payload_id else None,
        "source_record_uid": obs.source_record_uid,
        "confidence": obs.confidence,
        "quality_flags": list(obs.quality_flags),
        "provenance": obs.provenance.model_dump_json(
            exclude=None if obs.provenance.phone_record_id else _ANDROID_ONLY
        ),
        "normalizer_id": obs.normalizer_id,
        "normalizer_version": obs.normalizer_version,
        "normalization_run_id": str(obs.normalization_run_id) if obs.normalization_run_id else None,
        "dedup_key": obs.dedup_key,
    }


def row_to_series_point(row: dict[str, Any]) -> SeriesPoint:
    """Map a query row mapping to a SeriesPoint (pure)."""
    stream = row.get("stream_id")
    semantic_key = row.get("semantic_key")
    return SeriesPoint(
        t=row["interval_start"],
        interval_end=row["interval_end"],
        value=row["numeric_value"],
        code=row["code"],
        unit=row["canonical_unit"],
        source_id=str(row["source_id"]),
        confidence=row["confidence"],
        stream_id=str(stream) if stream else None,
        semantic_key=str(semantic_key) if semantic_key else None,
        aggregation_scope=row.get("aggregation_scope") or "interval_component",
        is_primary=bool(row.get("is_primary", True)),
        tz_offset_minutes=row.get("tz_offset_minutes"),
        motion_context=row.get("motion_context"),
    )


_INSERT_SQL = text(
    """
    INSERT INTO canonical_observations (
        id, owner_id, workspace_id, metric_id, ontology_version, value_type,
        numeric_value, canonical_unit, code, components, value_json,
    interval_start, interval_end, recorded_at, source_id, device_id, stream_id,
    exact_ingest_key, semantic_key, semantic_key_version, aggregation_scope, is_primary,
    raw_payload_id, source_record_uid, confidence, quality_flags, provenance,
        normalizer_id, normalizer_version, normalization_run_id, dedup_key
    ) VALUES (
        :id, :owner_id, :workspace_id, :metric_id, :ontology_version, :value_type,
        :numeric_value, :canonical_unit, :code, CAST(:components AS JSONB),
        CAST(:value_json AS JSONB), :interval_start, :interval_end, :recorded_at,
    :source_id, :device_id, :stream_id, :exact_ingest_key, :semantic_key,
    :semantic_key_version, :aggregation_scope, :is_primary,
    :raw_payload_id, :source_record_uid, :confidence,
        :quality_flags, CAST(:provenance AS JSONB), :normalizer_id,
        :normalizer_version, :normalization_run_id, :dedup_key
    )
    ON CONFLICT (owner_id, workspace_id, dedup_key, interval_start) DO UPDATE SET
        ontology_version = EXCLUDED.ontology_version,
        value_type = EXCLUDED.value_type,
        numeric_value = EXCLUDED.numeric_value,
        canonical_unit = EXCLUDED.canonical_unit,
        code = EXCLUDED.code,
        components = EXCLUDED.components,
        value_json = EXCLUDED.value_json,
        interval_end = EXCLUDED.interval_end,
        recorded_at = EXCLUDED.recorded_at,
        device_id = EXCLUDED.device_id,
        stream_id = EXCLUDED.stream_id,
        exact_ingest_key = EXCLUDED.exact_ingest_key,
        -- Fusion owns semantic_key/is_primary once it assigned them (no
        -- normalizer sets them): a re-sent copy of a fused row keeps its
        -- fusion instead of counting twice until nothing re-fuses it.
        semantic_key = COALESCE(EXCLUDED.semantic_key, canonical_observations.semantic_key),
        semantic_key_version = CASE
            WHEN EXCLUDED.semantic_key IS NULL
            THEN canonical_observations.semantic_key_version
            ELSE EXCLUDED.semantic_key_version
        END,
        aggregation_scope = EXCLUDED.aggregation_scope,
        is_primary = CASE
            WHEN EXCLUDED.semantic_key IS NULL
                 AND canonical_observations.semantic_key IS NOT NULL
            THEN canonical_observations.is_primary
            ELSE EXCLUDED.is_primary
        END,
        raw_payload_id = EXCLUDED.raw_payload_id,
        source_record_uid = EXCLUDED.source_record_uid,
        confidence = EXCLUDED.confidence,
        quality_flags = EXCLUDED.quality_flags,
        provenance = CASE
            WHEN EXCLUDED.provenance->>'writer_bundle_id' IS NULL
                 AND canonical_observations.provenance->>'writer_bundle_id' IS NOT NULL
            THEN jsonb_set(
                EXCLUDED.provenance,
                '{writer_bundle_id}',
                canonical_observations.provenance->'writer_bundle_id'
            )
            ELSE EXCLUDED.provenance
        END,
        normalizer_id = EXCLUDED.normalizer_id,
        normalizer_version = EXCLUDED.normalizer_version,
        normalization_run_id = EXCLUDED.normalization_run_id,
        status = 'active'
    WHERE canonical_observations.aggregation_scope = EXCLUDED.aggregation_scope
      AND canonical_observations.normalizer_id = 'apple_health'
      AND EXCLUDED.normalizer_id = 'apple_health'
      -- 'superseded' on an Apple row means deleted, or a day's total that
      -- gave way to a later one of the same day. HKSample.uuid survives
      -- delete-and-reinsert, so the same sample re-added in a LATER request
      -- (the recency ladder below) is active again. A deletion in the same request
      -- still wins: the v2 route writes a batch's samples before its deletions.
      AND canonical_observations.status IN ('active', 'superseded')
      AND CASE
            WHEN pg_input_is_valid(
                    COALESCE(EXCLUDED.provenance->>'raw_payload_ref', ''),
                    'bigint'
                 )
             AND pg_input_is_valid(
                    COALESCE(
                        canonical_observations.provenance->>'raw_payload_ref',
                        ''
                    ),
                    'bigint'
                 )
              THEN (EXCLUDED.provenance->>'raw_payload_ref')::bigint
                   > (canonical_observations.provenance->>'raw_payload_ref')::bigint
            WHEN pg_input_is_valid(
                    COALESCE(EXCLUDED.provenance->>'raw_payload_ref', ''),
                    'bigint'
                 )
              THEN TRUE
            WHEN pg_input_is_valid(
                    COALESCE(
                        canonical_observations.provenance->>'raw_payload_ref',
                        ''
                    ),
                    'bigint'
                 )
              THEN FALSE
            WHEN pg_input_is_valid(
                    COALESCE(EXCLUDED.provenance->>'captured_at', ''),
                    'timestamp with time zone'
                 )
             AND pg_input_is_valid(
                    COALESCE(canonical_observations.provenance->>'captured_at', ''),
                    'timestamp with time zone'
                 )
              THEN (EXCLUDED.provenance->>'captured_at')::timestamptz
                   >= (canonical_observations.provenance->>'captured_at')::timestamptz
            WHEN pg_input_is_valid(
                    COALESCE(EXCLUDED.provenance->>'captured_at', ''),
                    'timestamp with time zone'
                 )
              THEN TRUE
            WHEN pg_input_is_valid(
                    COALESCE(canonical_observations.provenance->>'captured_at', ''),
                    'timestamp with time zone'
                 )
              THEN FALSE
            ELSE EXCLUDED.created_at >= canonical_observations.created_at
          END
    """
)

_ENRICH_APPLE_WRITER = text(
    """
    UPDATE canonical_observations
       SET provenance = jsonb_set(provenance, '{writer_bundle_id}', to_jsonb(CAST(:writer AS text)))
     WHERE owner_id = :owner_id
       AND workspace_id = :workspace_id
       AND dedup_key = :dedup_key
       AND interval_start = :interval_start
       AND source_record_uid = :source_record_uid
       AND normalizer_id = 'apple_health'
       AND provenance->>'writer_bundle_id' IS NULL
    """
)

_SERIES_SQL = text(
    """
    SELECT interval_start, interval_end, numeric_value, code, canonical_unit,
           source_id, stream_id, confidence, semantic_key, aggregation_scope, is_primary,
           (provenance->>'tz_offset_minutes')::int AS tz_offset_minutes,
           provenance->>'motion_context' AS motion_context
    FROM (
      SELECT interval_start, interval_end, numeric_value, code, canonical_unit,
             source_id, stream_id, confidence, semantic_key, aggregation_scope, is_primary,
             provenance
      FROM canonical_observations
      WHERE owner_id = :owner_id
        AND workspace_id = :workspace_id
        AND metric_id = :metric_id
        AND interval_start >= :start
        AND interval_start < :end
        AND status = 'active'
        AND (CAST(:stream_id AS uuid) IS NULL OR stream_id = CAST(:stream_id AS uuid))
        AND (CAST(:aggregation_scope AS text) IS NULL
             OR aggregation_scope = CAST(:aggregation_scope AS text))
      ORDER BY interval_start DESC
      LIMIT :limit
    ) AS recent
    ORDER BY interval_start ASC
    """
)

_FUSED_SERIES_SQL = text(
    """
    WITH ranked AS (
      SELECT
        interval_start, interval_end, numeric_value, code, canonical_unit,
        source_id, stream_id, confidence, semantic_key, aggregation_scope, is_primary,
        provenance,
        ROW_NUMBER() OVER (
          PARTITION BY COALESCE(semantic_key, id::text)
          ORDER BY is_primary DESC, recorded_at DESC NULLS LAST, created_at DESC, id
        ) AS fusion_rank
      FROM canonical_observations
      WHERE owner_id = :owner_id
        AND workspace_id = :workspace_id
        AND metric_id = :metric_id
        AND interval_start >= :start
        AND interval_start < :end
        AND status = 'active'
        AND (CAST(:stream_id AS uuid) IS NULL OR stream_id = CAST(:stream_id AS uuid))
    ),
    recent AS (
      SELECT interval_start, interval_end, numeric_value, code, canonical_unit,
             source_id, stream_id, confidence, semantic_key, aggregation_scope, is_primary,
             provenance
      FROM ranked
      WHERE fusion_rank = 1
      ORDER BY interval_start DESC
      LIMIT :limit
    )
    SELECT interval_start, interval_end, numeric_value, code, canonical_unit,
           source_id, stream_id, confidence, semantic_key, aggregation_scope, is_primary,
           (provenance->>'tz_offset_minutes')::int AS tz_offset_minutes,
           provenance->>'motion_context' AS motion_context
    FROM recent
    ORDER BY interval_start ASC
    """
)

_FUSED_SERIES_MANY_SQL = text(
    """
    WITH ranked AS (
      SELECT
        metric_id, interval_start, interval_end, numeric_value, code, canonical_unit,
        source_id, stream_id, confidence, semantic_key, aggregation_scope, is_primary,
        provenance,
        ROW_NUMBER() OVER (
          PARTITION BY metric_id, COALESCE(semantic_key, id::text)
          ORDER BY is_primary DESC, recorded_at DESC NULLS LAST, created_at DESC, id
        ) AS fusion_rank
      FROM canonical_observations
      WHERE owner_id = :owner_id
        AND workspace_id = :workspace_id
        AND metric_id IN :metric_ids
        AND interval_start >= :start
        AND interval_start < :end
        AND status = 'active'
        AND (CAST(:stream_id AS uuid) IS NULL OR stream_id = CAST(:stream_id AS uuid))
    ),
    fused AS (
      SELECT metric_id, interval_start, interval_end, numeric_value, code, canonical_unit,
             source_id, stream_id, confidence, semantic_key, aggregation_scope, is_primary,
             provenance
      FROM ranked
      WHERE fusion_rank = 1
    ),
    capped AS (
      SELECT metric_id, interval_start, interval_end, numeric_value, code, canonical_unit,
             source_id, stream_id, confidence, semantic_key, aggregation_scope, is_primary,
             provenance,
             ROW_NUMBER() OVER (PARTITION BY metric_id ORDER BY interval_start DESC) AS rn
      FROM fused
    )
    SELECT metric_id, interval_start, interval_end, numeric_value, code, canonical_unit,
           source_id, stream_id, confidence, semantic_key, aggregation_scope, is_primary,
           (provenance->>'tz_offset_minutes')::int AS tz_offset_minutes,
           provenance->>'motion_context' AS motion_context
    FROM capped
    WHERE rn <= :limit
    ORDER BY metric_id, interval_start ASC
    """
).bindparams(bindparam("metric_ids", expanding=True))


_DAILY_BUCKETS_SQL = text(
    """
    WITH ranked AS (
      SELECT
        interval_start, numeric_value, canonical_unit, source_id, stream_id,
        aggregation_scope, recorded_at, created_at,
        (:phone_metric AND provenance ? 'phone_record_id') AS phone_total,
        ROW_NUMBER() OVER (
          PARTITION BY COALESCE(semantic_key, id::text)
          ORDER BY is_primary DESC, recorded_at DESC NULLS LAST, created_at DESC, id
        ) AS fusion_rank
      FROM canonical_observations
      WHERE owner_id = :owner_id
        AND workspace_id = :workspace_id
        AND metric_id = :metric_id
        AND interval_start >= CAST(:start AS timestamptz)
              - make_interval(hours => 12, mins => :day_boundary_minutes)
        AND interval_start < :end
        AND status = 'active'
    ),
    -- A reading that two phones sent is stored once, under one of them. It belongs
    -- to the day of the other one too (`phone_same.py`).
    same_on_another_phone AS (
      SELECT DISTINCT ON (same.dedup_key, same.interval_start, same.stream_id)
        stored.interval_start, stored.numeric_value, stored.canonical_unit, stored.source_id,
        same.stream_id, stored.aggregation_scope, stored.recorded_at, stored.created_at,
        :phone_metric AS phone_total
      FROM phone_same_readings same
      JOIN canonical_observations stored
        ON stored.dedup_key = same.dedup_key
       AND stored.interval_start = same.interval_start
      WHERE same.owner_id = :owner_id
        AND same.metric_id = :metric_id
        AND same.interval_start >= CAST(:start AS timestamptz)
              - make_interval(hours => 12, mins => :day_boundary_minutes)
        AND same.interval_start < :end
        AND stored.owner_id = :owner_id
        AND stored.workspace_id = :workspace_id
        AND stored.interval_start >= CAST(:start AS timestamptz)
              - make_interval(hours => 12, mins => :day_boundary_minutes)
        AND stored.interval_start < :end
        AND stored.status = 'active'
        AND stored.stream_id IS DISTINCT FROM same.stream_id
    ),
    counted AS (
      SELECT interval_start, numeric_value, canonical_unit, source_id, stream_id,
             aggregation_scope, recorded_at, created_at, phone_total
      FROM ranked
      WHERE fusion_rank = 1
      UNION ALL
      SELECT * FROM same_on_another_phone
    ),
    fused AS (
      SELECT interval_start, numeric_value, canonical_unit, source_id, stream_id,
             aggregation_scope, recorded_at, created_at,
             phone_total,
             CASE WHEN phone_total THEN (interval_start AT TIME ZONE :time_zone)::date
                  WHEN aggregation_scope = 'interval_component'
                  THEN ((interval_start AT TIME ZONE :time_zone)
                        - make_interval(mins => :day_boundary_minutes))::date
                  ELSE ((interval_start + interval '12 hours') AT TIME ZONE :time_zone)::date
             END AS day
      FROM counted
    )
    SELECT day, source_id, stream_id, aggregation_scope, canonical_unit AS unit,
           bool_and(phone_total) AS phone_total,
           count(*) AS reading_count,
           count(numeric_value) AS numeric_count,
           avg(numeric_value) AS mean_value,
           min(numeric_value) AS min_value,
           max(numeric_value) AS max_value,
           sum(numeric_value) AS sum_value,
           (array_agg(numeric_value
                      ORDER BY interval_start DESC, recorded_at DESC NULLS LAST, created_at DESC)
              FILTER (WHERE numeric_value IS NOT NULL))[1] AS latest_value,
           min(interval_start) AS first_at,
           max(interval_start) AS last_at
    FROM fused
    WHERE day >= ((CAST(:start AS timestamptz) AT TIME ZONE :time_zone)
                  - make_interval(mins => :day_boundary_minutes))::date
    GROUP BY day, source_id, stream_id, aggregation_scope, canonical_unit
    ORDER BY day, source_id, stream_id NULLS FIRST, aggregation_scope, canonical_unit
    """
)


def _optional_float(value: Any) -> float | None:
    return None if value is None else float(value)


def row_to_daily_bucket(row: dict[str, Any]) -> DailyBucket:
    """Map one daily-bucket query row (pure)."""
    stream = row.get("stream_id")
    return DailyBucket(
        day=row["day"],
        source_id=str(row["source_id"]),
        stream_id=str(stream) if stream else None,
        aggregation_scope=row["aggregation_scope"] or "interval_component",
        unit=row["unit"],
        count=int(row["reading_count"]),
        numeric_count=int(row["numeric_count"]),
        mean=_optional_float(row["mean_value"]),
        min=_optional_float(row["min_value"]),
        max=_optional_float(row["max_value"]),
        sum=_optional_float(row["sum_value"]),
        latest=_optional_float(row["latest_value"]),
        first_at=row["first_at"],
        last_at=row["last_at"],
    )


def _coalesce_conflict_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep the last variant for each canonical unique-index key.

    PostgreSQL rejects one ``INSERT ... ON CONFLICT DO UPDATE`` command that
    would affect the same target row twice. HealthKit normally emits one daily
    total per day, but a deterministic duplicate payload must not become a 500.
    Coalescing all exact conflict keys also preserves the old ``DO NOTHING``
    tolerance for repeated discrete observations.
    """
    by_key: dict[tuple[object, ...], dict[str, Any]] = {}
    for row in rows:
        key = (
            row["owner_id"],
            row["workspace_id"],
            row["dedup_key"],
            row["interval_start"],
        )
        by_key[key] = row
    return list(by_key.values())


class CanonicalObservationRepository:
    """Write + read side of the canonical Observation store."""

    async def insert_many(self, session: AsyncSession, observations: list[Observation]) -> int:
        """Idempotently persist observations. Returns the count submitted."""
        if not observations:
            return 0
        rows = _coalesce_conflict_rows([observation_columns(obs) for obs in observations])
        # Imported here: that module writes its own rows through this one.
        from storage.timescale.health_auto_export import healthsave_writes, healthsave_wrote

        await healthsave_writes(session, observations)
        await session.execute(_INSERT_SQL, rows)
        await keep_one_total_per_day(session, observations)
        await count_each_reading_once(session, observations)
        await healthsave_wrote(session, observations)
        writers = [
            {
                "writer": obs.provenance.writer_bundle_id,
                "owner_id": str(obs.owner_id),
                "workspace_id": str(obs.workspace_id),
                "dedup_key": obs.dedup_key,
                "interval_start": obs.interval_start,
                "source_record_uid": obs.source_record_uid,
            }
            for obs in reversed(observations)
            if obs.normalizer_id == "apple_health"
            and obs.source_record_uid is not None
            and obs.provenance.writer_bundle_id is not None
        ]
        if writers:
            await session.execute(_ENRICH_APPLE_WRITER, writers)
        return len(observations)

    async def supersede_source_records(
        self,
        session: AsyncSession,
        *,
        owner_id: UUID,
        normalizer_id: str,
        source_record_uids: list[str],
    ) -> int:
        """Mark one normalizer's active rows for these upstream record ids superseded.

        For a vendor that reports a deletion by its own record id (a Whoop
        ``workout.deleted`` webhook). Scoped to ``normalizer_id`` so another
        source's identical id is never touched. Idempotent; returns rows changed.
        """
        if not source_record_uids:
            return 0
        result = await session.execute(
            text(
                """
                UPDATE canonical_observations
                   SET status = 'superseded'
                 WHERE owner_id = :owner_id
                   AND normalizer_id = :normalizer_id
                   AND status = 'active'
                   AND source_record_uid = ANY(:uids)
                """
            ),
            {
                "owner_id": str(owner_id),
                "normalizer_id": normalizer_id,
                "uids": list(source_record_uids),
            },
        )
        return result.rowcount or 0

    async def query_series(
        self,
        session: AsyncSession,
        *,
        owner_id: UUID,
        workspace_id: UUID,
        metric_id: str,
        start: datetime,
        end: datetime,
        limit: int = SERIES_ROW_LIMIT,
        stream_id: str | None = None,
        rollup_scope_only: bool = False,
    ) -> list[SeriesPoint]:
        """Read one metric's active series within [start, end).

        ``stream_id`` optionally narrows to a single device stream; ``None``
        returns the fused series across all streams (unchanged behavior).

        ``rollup_scope_only`` is for callers about to AGGREGATE the result
        (mean, sum, count). A metric carrying both an all-source day total and
        its raw components holds both scales as active rows in the same day, and
        averaging across them is meaningless — see
        ``normalization.fusion.can_sum``. Setting this narrows the read to the
        single scope that metric rolls up over. Transport callers (the v2 series
        API) leave it False and receive every scope, each row still labelled
        with its own ``aggregation_scope``.
        """
        result = await session.execute(
            _SERIES_SQL,
            {
                "owner_id": str(owner_id),
                "workspace_id": str(workspace_id),
                "metric_id": metric_id,
                "start": start,
                "end": end,
                "limit": limit,
                "stream_id": str(stream_id) if stream_id else None,
                "aggregation_scope": (
                    str(preferred_read_scope(metric_id)) if rollup_scope_only else None
                ),
            },
        )
        return [row_to_series_point(dict(row)) for row in result.mappings().all()]

    async def query_fused_series(
        self,
        session: AsyncSession,
        *,
        owner_id: UUID,
        workspace_id: UUID,
        metric_id: str,
        start: datetime,
        end: datetime,
        limit: int = SERIES_ROW_LIMIT,
        stream_id: str | None = None,
    ) -> list[SeriesPoint]:
        """Read series collapsed by ``semantic_key`` when fusion metadata exists.

        Rows without a ``semantic_key`` remain independent observations. Rows in
        the same semantic group keep one variant, preferring the row marked
        ``is_primary``.
        """
        result = await session.execute(
            _FUSED_SERIES_SQL,
            {
                "owner_id": str(owner_id),
                "workspace_id": str(workspace_id),
                "metric_id": metric_id,
                "start": start,
                "end": end,
                "limit": limit,
                "stream_id": str(stream_id) if stream_id else None,
            },
        )
        return [row_to_series_point(dict(row)) for row in result.mappings().all()]

    async def query_fused_series_many(
        self,
        session: AsyncSession,
        *,
        owner_id: UUID,
        workspace_id: UUID,
        metric_ids: list[str],
        start: datetime,
        end: datetime,
        limit: int = SERIES_ROW_LIMIT,
        stream_id: str | None = None,
    ) -> dict[str, list[SeriesPoint]]:
        """Read fused series for several metrics in one round trip.

        Same fusion semantics as :meth:`query_fused_series` (collapse rows by
        ``semantic_key`` within a metric, preferring the row marked
        ``is_primary``), batched across ``metric_ids`` so the v2 batch route
        can replace its N sequential per-metric awaits with a single query.
        Fusion partitions by ``(metric_id, COALESCE(semantic_key, id::text))``
        so semantic keys never fuse across metrics, and the per-metric row
        cap is reapplied after fusion so each metric still yields at most
        ``limit`` rows. The cap keeps the newest rows, then presents them
        ascending by ``interval_start`` for chart consumers. Returns a dict keyed
        a metric with no rows in range is simply absent (the caller fills in
        ``[]``). Empty ``metric_ids`` returns ``{}`` without querying.
        """
        if not metric_ids:
            return {}
        result = await session.execute(
            _FUSED_SERIES_MANY_SQL,
            {
                "owner_id": str(owner_id),
                "workspace_id": str(workspace_id),
                "metric_ids": list(metric_ids),
                "start": start,
                "end": end,
                "limit": limit,
                "stream_id": str(stream_id) if stream_id else None,
            },
        )
        grouped: dict[str, list[SeriesPoint]] = {}
        for row in result.mappings().all():
            row = dict(row)
            grouped.setdefault(row["metric_id"], []).append(row_to_series_point(row))
        return grouped

    async def query_phone_days(
        self,
        session: AsyncSession,
        *,
        owner_id: UUID,
        metric_ids: set[str],
        start: datetime,
        end: datetime,
    ) -> dict[str, dict[str, dict[date, float]]]:
        from storage.timescale.observatory_settings import saved_analytical_time
        from storage.timescale.phone_records import PHONE_DAY_COLUMNS, phone_day_totals

        if metric_ids.isdisjoint(PHONE_DAY_COLUMNS):
            return {}
        zone = (await saved_analytical_time(session, owner_id=owner_id)).zone
        return await phone_day_totals(
            session,
            owner_id=owner_id,
            metric_ids=metric_ids,
            first=end.astimezone(zone).date() - (end - start),
            after_last=end.astimezone(zone).date() + timedelta(days=1),
            zone=zone,
        )

    async def sole_phone_source(
        self,
        session: AsyncSession,
        *,
        owner_id: UUID,
        workspace_id: UUID,
        metric_id: str,
        stream_id: str,
        start: datetime,
        end: datetime,
        time_zone: str,
        days: set[date],
    ) -> str | None:
        """Skip a second fusion sort only when one phone covers the entire series.

        Check every active row, including the lead-in for displaced midnight
        totals. A missing date, a second source or a shared reading sends the
        caller through the full daily query.
        """
        since = start.astimezone(UTC) - timedelta(hours=12)
        # A question of its own: inside the one below, TimescaleDB 2.17 can pick a
        # parallel plan it cannot run when there are many readings.
        shared = await session.scalar(
            text(
                """
                SELECT EXISTS (
                  SELECT 1 FROM phone_same_readings
                  WHERE owner_id = :owner AND metric_id = :metric
                    AND interval_start >= :since AND interval_start < :end
                )
                """
            ),
            {"owner": str(owner_id), "metric": metric_id, "since": since, "end": end},
        )
        if shared:
            return None
        rows = await session.execute(
            text(
                """
                SELECT (interval_start AT TIME ZONE :zone)::date AS day, source_id,
                       bool_and((stream_id IS NOT DISTINCT FROM CAST(:stream AS uuid)
                                AND aggregation_scope = 'interval_component'
                                AND provenance ? 'phone_record_id') IS TRUE) AS covered
                FROM canonical_observations
                WHERE owner_id = :owner AND workspace_id = :workspace
                  AND metric_id = :metric AND status = 'active'
                  AND interval_start >= :since AND interval_start < :end
                GROUP BY 1, 2
                """
            ),
            {
                "owner": str(owner_id),
                "workspace": str(workspace_id),
                "stream": stream_id,
                "metric": metric_id,
                "zone": time_zone,
                "since": since,
                "end": end,
            },
        )
        sources, found = set(), set()
        for day, source, covered in rows:
            if not covered:
                return None
            if day >= start.date():
                sources.add(str(source))
                found.add(day)
        return sources.pop() if len(sources) == 1 and found == days else None

    async def query_daily_buckets(
        self,
        session: AsyncSession,
        *,
        owner_id: UUID,
        workspace_id: UUID,
        metric_id: str,
        start: datetime,
        end: datetime,
        time_zone: str,
        day_boundary_minutes: int = 0,
    ) -> list[DailyBucket]:
        """Read one bucket per local day, source, stream, scope and unit in [start, end).

        No row limit: the answer grows with the number of days, not readings.
        A reading belongs to the ``time_zone`` day it starts on; days begin
        ``day_boundary_minutes`` after midnight, at midnight itself for
        ``CALENDAR_DAY_METRICS`` and Android activity days. A day total (any scope but
        ``interval_component``) is stored at its local midnight, so it is read
        at midnight + 12 h and stays on its own day, whatever the phone's UTC
        offset. ``start`` should be the start of a local day: only days from
        its date on are returned, and readings up to 12 h before that day's
        midnight are read so a day total stored a little earlier still lands
        on its day. Ascending by day.
        """
        from storage.timescale.phone_records import PHONE_DAY_COLUMNS, phone_day_totals

        result = await session.execute(
            _DAILY_BUCKETS_SQL,
            {
                "owner_id": str(owner_id),
                "workspace_id": str(workspace_id),
                "metric_id": metric_id,
                "start": start,
                "end": end,
                "phone_metric": metric_id in PHONE_DAY_COLUMNS,
                "time_zone": time_zone,
                "day_boundary_minutes": day_boundary_for(metric_id, day_boundary_minutes),
            },
        )
        rows = result.mappings().all()
        buckets = [row_to_daily_bucket(dict(row)) for row in rows]
        if not any(row.get("phone_total") for row in rows):
            return buckets

        days = await phone_day_totals(
            session,
            metric_ids=[metric_id],
            owner_id=owner_id,
            first=min(b.day for b in buckets),
            after_last=max(b.day for b in buckets) + timedelta(days=1),
        )
        totals = days.get(metric_id, {})
        return [
            replace(bucket, phone_total=totals.get(bucket.stream_id or "", {}).get(bucket.day))
            if row["phone_total"]
            else bucket
            for row, bucket in zip(rows, buckets, strict=True)
        ]


default_repository = CanonicalObservationRepository()
