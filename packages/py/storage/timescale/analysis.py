"""TimescaleDB-backed analysis SQL.

Phase 5F lifted every ``import sqlalchemy`` line out of
``packages/py/analysis/engine.py``,
``packages/py/analysis/statistical/aggregator.py``,
``packages/py/analysis/statistical/anomaly.py``, and
``packages/py/analysis/statistical/trends.py`` into this module. The
analysis classes (``AnalysisEngine``, ``DataAggregator``,
``AnomalyDetector``, ``TrendAnalyzer``) keep their orchestration and
business logic in the ``analysis`` package; they now import these
functions to talk to TimescaleDB. After 5F the storage zone invariant
(``tests/contract/test_storage_invariant.py``) is enforced — only
files inside ``packages/py/storage/`` may ``import sqlalchemy``.

Functions in this module take a SQLAlchemy ``AsyncSession`` (or any
duck-typed equivalent — the test suite passes ``AsyncMock`` instances)
and return Python primitives or row-lists. They never raise from a
missing-table or empty-result; the analysis layer is responsible for
"nothing detected" semantics.

Cycle note: this module imports nothing from ``analysis.*`` or
``server.*``. Earlier phases (5C, 5E) needed lazy imports because
``storage.timescale.measurements`` reaches into ``server.ingestion``
helpers; the analysis SQL surface has no such cross-package coupling,
so eager imports are safe here.
"""

from __future__ import annotations

import json
import zlib
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from contracts._base import DEFAULT_OWNER_ID, DEFAULT_WORKSPACE_ID
from contracts.analytical_time import CALENDAR_DAY_METRICS, day_boundary_for
from normalization import identity
from normalization.fusion import (
    AggregationScope,
    daily_total_metric_ids,
    preferred_read_scope,
)
from sqlalchemy import text

from .history import rows_by_span, whole_history
from .observatory_settings import saved_analytical_time

if TYPE_CHECKING:
    from uuid import UUID

# ──────────────────────────────────────────────────────────────────
#  Shared helpers
# ──────────────────────────────────────────────────────────────────


def _fetchall(result) -> list[Any]:
    """Materialise a SQLAlchemy result into a list (test-friendly).

    Real ``sqlalchemy.engine.Result`` exposes ``.fetchall()``. Some
    test fakes only support iteration — fall back to ``list(result)``.
    """
    fetchall = getattr(result, "fetchall", None)
    if callable(fetchall):
        rows = fetchall()
        return list(rows) if rows is not None else []
    try:
        return list(result)
    except TypeError:
        return []


# ──────────────────────────────────────────────────────────────────
#  analysis_runs lifecycle  (was: analysis.engine internals)
# ──────────────────────────────────────────────────────────────────


# First key of the run-type advisory locks. PostgreSQL keeps the two-int4 key
# space apart from the single-bigint one (the migration runner's lock).
_RUN_LOCK_NAMESPACE = 0x48534152  # "HSAR"


def _run_type_lock_key(run_type: str) -> int:
    """Stable signed int4 for ``run_type`` (crc32), the second lock key."""
    key = zlib.crc32(run_type.encode("utf-8"))
    return key - (1 << 32) if key >= (1 << 31) else key


async def try_lock_run_type(session, run_type: str) -> bool:
    """Take the advisory lock that lets one ``run_type`` run at a time.

    Transaction-scoped and non-blocking: True when this transaction now
    holds it (until its commit or rollback), False when another transaction
    holds it, from this process or any other. Take it before the run reads
    anything, in the transaction that writes the run: a run's 'running' row
    and findings are invisible to other sessions until it commits, so this
    lock is the only thing another run of the same type can see.
    """
    result = await session.execute(
        text(
            """
            SELECT pg_try_advisory_xact_lock(
                CAST(:namespace AS integer), CAST(:key AS integer)
            ) AS locked
            """
        ),
        {"namespace": _RUN_LOCK_NAMESPACE, "key": _run_type_lock_key(run_type)},
    )
    row = result.fetchone()
    return bool(row is not None and row.locked)


async def wait_for_run_type_lock(session, run_type: str) -> None:
    """Take the same lock as :func:`try_lock_run_type`, waiting while it is held.

    For a run a caller asked for and waits on (a trigger route): it runs after
    the run in progress commits, so it sees that run's rows, instead of being
    turned away.
    """
    await session.execute(
        text(
            """
            SELECT pg_advisory_xact_lock(
                CAST(:namespace AS integer), CAST(:key AS integer)
            )
            """
        ),
        {"namespace": _RUN_LOCK_NAMESPACE, "key": _run_type_lock_key(run_type)},
    )


async def begin_run(session, run_type: str) -> int | None:
    """Insert ``analysis_runs`` row with ``status='running'`` and return its id."""
    result = await session.execute(
        text(
            """
            INSERT INTO analysis_runs (run_type, status, started_at)
            VALUES (:run_type, 'running', :now)
            RETURNING id
            """
        ),
        {"run_type": run_type, "now": datetime.now(tz=UTC)},
    )
    row = result.fetchone()
    return row.id if row is not None else None


async def mark_run_skipped(session, run_id: int | None) -> None:
    await session.execute(
        text(
            """
            UPDATE analysis_runs
               SET status = 'skipped',
                   completed_at = :now
             WHERE id = :id
            """
        ),
        {"now": datetime.now(tz=UTC), "id": run_id},
    )


async def mark_run_completed(
    session,
    run_id: int | None,
    *,
    llm_provider: str | None = None,
    llm_tokens_in: int | None = None,
    llm_tokens_out: int | None = None,
) -> None:
    await session.execute(
        text(
            """
            UPDATE analysis_runs
               SET status = 'completed',
                   completed_at = :now,
                   llm_provider = :provider,
                   llm_tokens_in = :tokens_in,
                   llm_tokens_out = :tokens_out
             WHERE id = :id
            """
        ),
        {
            "now": datetime.now(tz=UTC),
            "provider": llm_provider,
            "tokens_in": llm_tokens_in,
            "tokens_out": llm_tokens_out,
            "id": run_id,
        },
    )


async def mark_run_failed(session, run_id: int, error_message: str) -> None:
    """Best-effort ``status='failed'`` UPDATE.

    Caller is responsible for swallowing secondary errors so the
    ORIGINAL exception propagates. Runs in, and commits, the run's own
    transaction (with whatever the run already wrote); when a database
    error has aborted that transaction this fails, and the caller rolls
    back and uses :func:`record_failed_run` instead.
    """
    await session.execute(
        text(
            """
            UPDATE analysis_runs
               SET status = 'failed',
                   completed_at = :now,
                   error_message = :error
             WHERE id = :id
            """
        ),
        {"now": datetime.now(tz=UTC), "error": error_message, "id": run_id},
    )
    await session.commit()


async def record_failed_run(
    session,
    *,
    run_id: int,
    run_type: str,
    started_at: datetime,
    error_message: str,
) -> None:
    """Write run ``run_id`` as ``failed`` after its transaction rolled back.

    A database error aborts the run's transaction, so :func:`mark_run_failed`
    cannot run in it, and the rollback takes the 'running' row with it. This
    inserts the run again under the same id (a sequence value is never handed
    out twice) and commits, so the failure is still on record.
    """
    await session.execute(
        text(
            """
            INSERT INTO analysis_runs
                (id, run_type, status, started_at, completed_at, error_message)
            VALUES (:id, :run_type, 'failed', :started_at, :now, :error)
            """
        ),
        {
            "id": run_id,
            "run_type": run_type,
            "started_at": started_at,
            "now": datetime.now(tz=UTC),
            "error": error_message,
        },
    )
    await session.commit()


async def insert_finding(
    session,
    *,
    run_id: int | None,
    finding_type: str,
    metric: str | None,
    severity: str,
    structured_data: dict[str, Any],
    card: dict[str, Any] | None = None,
) -> int | None:
    """Persist one finding row and return its id.

    ``card`` is the finding's :class:`~contracts.findings.FindingCard` payload
    (already ``model_dump``-ed to JSON-safe primitives), or ``None`` for a
    finding the pure builder couldn't describe — a NULL card is served as
    ``schema_version 0`` by the read API.
    """
    result = await session.execute(
        text(
            """
            INSERT INTO analysis_findings
                (run_id, finding_type, metric, severity, structured_data, card)
            VALUES (:run_id, :finding_type, :metric, :severity, :structured_data, :card)
            RETURNING id
            """
        ),
        {
            "run_id": run_id,
            "finding_type": finding_type,
            "metric": metric,
            "severity": severity,
            "structured_data": json.dumps(structured_data, default=str),
            "card": json.dumps(card, default=str) if card is not None else None,
        },
    )
    row = result.fetchone()
    return row.id if row is not None else None


async def insert_insight(
    session,
    *,
    run_id: int | None,
    insight_type: str,
    narrative: str,
    findings_used: list[int],
) -> None:
    """Persist a narrative insight produced by the LLM narrator."""
    await session.execute(
        text(
            """
            INSERT INTO analysis_insights
                (run_id, insight_type, narrative, findings_used)
            VALUES (:run_id, :insight_type, :narrative, :findings_used)
            """
        ),
        {
            "run_id": run_id,
            "insight_type": insight_type,
            "narrative": narrative,
            "findings_used": findings_used,
        },
    )


async def within_cooldown(session, run_type: str, cooldown_minutes: int) -> bool:
    """True when a recent ``analysis_runs`` row makes another ad-hoc run redundant."""
    if cooldown_minutes <= 0:
        return False
    since = datetime.now(tz=UTC) - timedelta(minutes=cooldown_minutes)
    result = await session.execute(
        text(
            """
            SELECT id
            FROM analysis_runs
            WHERE run_type = :run_type
              AND started_at >= :since
              AND status IN ('running', 'completed', 'skipped')
            ORDER BY started_at DESC
            LIMIT 1
            """
        ),
        {"run_type": run_type, "since": since},
    )
    row = result.fetchone()
    return row is not None


async def fetch_recent_anomaly_findings(session, since: datetime) -> list[tuple[str | None, Any]]:
    """Return ``(metric, structured_data)`` pairs for recent anomaly findings.

    Used by the engine to suppress duplicate anomalies already
    persisted by an earlier rolling check. Returns raw row tuples;
    parsing structured_data into the dedup key is a Python concern
    that lives in the analysis layer.
    """
    result = await session.execute(
        text(
            """
            SELECT metric, structured_data
            FROM analysis_findings
            WHERE finding_type = 'anomaly'
              AND created_at >= :since
            """
        ),
        {"since": since},
    )
    return [(row.metric, row.structured_data) for row in _fetchall(result)]


# ──────────────────────────────────────────────────────────────────
#  Period summaries  (was: analysis.statistical.aggregator)
# ──────────────────────────────────────────────────────────────────


async def hr_summary_from_hourly(session, start: datetime, end: datetime) -> dict[str, Any]:
    """Aggregate ``hr_hourly`` over ``[start, end)`` into avg/min/max/count."""
    result = await session.execute(
        text(
            """
            SELECT avg(avg_bpm)::float AS avg_v,
                   min(min_bpm) AS min_v,
                   max(max_bpm) AS max_v,
                   sum(samples) AS count_v
            FROM hr_hourly
            WHERE bucket >= :start AND bucket < :end
            """
        ),
        {"start": start, "end": end},
    )
    row = result.fetchone()
    if row is None:
        return {"avg": None, "min": None, "max": None, "count": 0}
    return {
        "avg": row.avg_v,
        "min": row.min_v,
        "max": row.max_v,
        "count": row.count_v or 0,
    }


async def hr_summary_from_raw(session, start: datetime, end: datetime) -> dict[str, Any]:
    """Aggregate raw ``heart_rate`` rows when ``hr_hourly`` has not refreshed."""
    result = await session.execute(
        text(
            """
            SELECT avg(bpm)::float AS avg_v,
                   min(bpm) AS min_v,
                   max(bpm) AS max_v,
                   count(*) AS count_v
            FROM heart_rate
            WHERE time >= :start AND time < :end
              AND status = 'active'
            """
        ),
        {"start": start, "end": end},
    )
    row = result.fetchone()
    if row is None:
        return {"avg": None, "min": None, "max": None, "count": 0}
    return {
        "avg": row.avg_v,
        "min": row.min_v,
        "max": row.max_v,
        "count": row.count_v or 0,
    }


async def hrv_summary(session, start: datetime, end: datetime) -> dict[str, Any]:
    """Aggregate raw ``hrv`` rows over ``[start, end)`` into avg/min/max/count.

    HRV has no continuous aggregate (Apple Watch records 5-30 samples
    per day) — aggregating the raw hypertable directly is fast enough
    for MVP windows.
    """
    result = await session.execute(
        text(
            """
            SELECT avg(value_ms)::float AS avg_v,
                   min(value_ms) AS min_v,
                   max(value_ms) AS max_v,
                   count(*) AS count_v
            FROM hrv
            WHERE time >= :start AND time < :end
              AND status = 'active'
            """
        ),
        {"start": start, "end": end},
    )
    row = result.fetchone()
    if row is None:
        return {"avg": None, "min": None, "max": None, "count": 0}
    return {
        "avg": row.avg_v,
        "min": row.min_v,
        "max": row.max_v,
        "count": row.count_v or 0,
    }


# ──────────────────────────────────────────────────────────────────
#  Anomaly observation fetches  (was: analysis.statistical.anomaly)
# ──────────────────────────────────────────────────────────────────


async def _heart_rate_is_single_owner(session, owner_id: UUID) -> bool:
    """True when every ``heart_rate`` row belongs to ``owner_id``.

    ``hr_hourly`` groups by ``(bucket, device_id)`` only and ``devices`` is
    global, so once a second person (a participant key, or an
    ``ALLOW_MULTI_USER`` household) has heart-rate rows the aggregate mixes
    them. Readers use it only while this holds; otherwise they bucket the raw
    table filtered by owner. Two index range probes on migration 025's
    ``(owner_id, time DESC)`` index — no scan of a single-owner table.
    """
    result = await session.execute(
        text(
            """
            SELECT NOT (
                EXISTS (SELECT 1 FROM heart_rate WHERE owner_id < CAST(:owner_id AS UUID))
                OR EXISTS (SELECT 1 FROM heart_rate WHERE owner_id > CAST(:owner_id AS UUID))
            ) AS single_owner
            """
        ),
        {"owner_id": str(owner_id)},
    )
    row = result.fetchone()
    return bool(row.single_owner) if row is not None else True


# What ``hr_hourly`` holds, counted again without the readings that are switched off (deleted
# or replaced on the phone). The aggregate itself counts them: to leave them out it would have
# to be built again from every reading. As there, the running hour is not in it.
_HOURS_WITHOUT_REPLACED = """(
                SELECT time_bucket('1 hour', time) AS bucket, avg(bpm)::int AS avg_bpm,
                       count(*) AS samples
                FROM heart_rate
                WHERE owner_id = CAST(:owner_id AS UUID) AND status = 'active'
                  AND time >= :start AND time < CAST(:end AS timestamptz) + interval '1 hour'
                  AND time < date_trunc('hour', now())
                GROUP BY time_bucket('1 hour', time), device_id
            ) AS active_hours"""


def _with_late_hours(source: str) -> str:
    """Fill missing device-hours in the same snapshot as the saved rows.

    With no saved result, leave the exact raw fallback to the caller.
    After another person's last reading is removed, their saved hour
    can remain. Do not combine that window with newly found hours.
    """
    return f"""(
        WITH saved AS (
            SELECT bucket, device_id, avg_bpm, samples FROM {source}
            WHERE bucket >= :start AND bucket < :end
        )
        SELECT bucket, avg_bpm, samples FROM saved
        UNION ALL
        SELECT time_bucket('1 hour', r.time), avg(r.bpm)::int, count(*)
        FROM heart_rate r
        WHERE r.owner_id = CAST(:owner_id AS UUID) AND r.status = 'active'
          AND r.time >= :start AND r.time < CAST(:end AS timestamptz) + interval '1 hour'
          AND r.time < date_trunc('hour', now())
          AND EXISTS (SELECT FROM saved)
          AND NOT EXISTS (
              SELECT FROM canonical_observations o
              WHERE (o.owner_id < CAST(:owner_id AS uuid) OR o.owner_id > CAST(:owner_id AS uuid))
                AND o.metric_id = 'vital.heart_rate'
                AND o.interval_start >= :start
                AND o.interval_start < CAST(:end AS timestamptz) + interval '1 hour'
                AND time_bucket('1 hour', o.interval_start) IN (SELECT bucket FROM saved))
          AND NOT EXISTS (
              SELECT FROM saved s
              WHERE s.bucket = time_bucket('1 hour', r.time)
                AND s.device_id IS NOT DISTINCT FROM r.device_id)
        GROUP BY time_bucket('1 hour', r.time), r.device_id
    ) AS complete_hours"""


# What ``hr_hourly`` holds, with the hours that lost a reading to a deletion on an Android
# phone counted again. That deletion takes the row out of ``heart_rate``, and the job only
# counts the last three days again. Such an hour is read from the rows that are left, and
# from the phone's own record where the row has left by age. Nothing is written: a saved
# hour can hold readings that are in no other place. Every lookup names its hour and the
# window, or the database opens each week of the history once for each hour. Missing hours
# are filled separately, from active readings only.
_HOURS_WITHOUT_DELETED = """(
    WITH changed AS (
        SELECT DISTINCT time_bucket('1 hour', o.interval_start) AS bucket,
               one.stream_id, one.device_id
        FROM canonical_observations o
        JOIN jsonb_to_recordset(CAST(:devices AS jsonb)) AS one(stream_id uuid, device_id int)
          ON one.stream_id = o.stream_id
        WHERE o.owner_id = CAST(:owner_id AS uuid)
          AND o.workspace_id = CAST(:workspace_id AS uuid)
          AND o.metric_id = 'vital.heart_rate'
          AND o.interval_start >= :start
          AND o.interval_start < CAST(:end AS timestamptz) + interval '1 hour'
          AND o.interval_start < date_trunc('hour', now())
          AND EXISTS (
              SELECT FROM phone_deleted_records d
              WHERE d.owner_id = o.owner_id AND d.metric = 'heart_rate' AND d.removed
                AND d.record_id
                    = regexp_replace(o.provenance->>'phone_record_id', '#[0-9]+$', ''))
    )
    SELECT h.bucket, h.device_id, h.avg_bpm, h.samples FROM hr_hourly h
    WHERE NOT EXISTS (
        SELECT FROM changed c WHERE c.bucket = h.bucket AND c.device_id = h.device_id)
    UNION ALL
    SELECT c.bucket, c.device_id, avg(left_there.bpm)::int, count(*)
    FROM changed c
    CROSS JOIN LATERAL (
        SELECT r.bpm::int AS bpm FROM heart_rate r
        WHERE r.owner_id = CAST(:owner_id AS uuid) AND r.device_id = c.device_id
          AND r.status = 'active'
          AND r.time >= c.bucket AND r.time < c.bucket + interval '1 hour'
          AND r.time >= :start AND r.time < CAST(:end AS timestamptz) + interval '1 hour'
        UNION ALL
        (SELECT DISTINCT ON (o.interval_start) trunc(o.numeric_value)::int
         FROM canonical_observations o
         WHERE o.owner_id = CAST(:owner_id AS uuid)
           AND o.workspace_id = CAST(:workspace_id AS uuid)
           AND o.stream_id = c.stream_id AND o.metric_id = 'vital.heart_rate'
           AND o.status = 'active' AND o.numeric_value IS NOT NULL
           AND o.provenance->>'phone_record_id' IS NOT NULL
           AND o.interval_start >= c.bucket AND o.interval_start < c.bucket + interval '1 hour'
           AND o.interval_start >= :start
           AND o.interval_start < CAST(:end AS timestamptz) + interval '1 hour'
           AND NOT EXISTS (
               SELECT FROM heart_rate r
               WHERE r.owner_id = o.owner_id AND r.device_id = c.device_id
                 AND r.time = o.interval_start
                 AND r.time >= c.bucket AND r.time < c.bucket + interval '1 hour'
                 AND r.time >= :start
                 AND r.time < CAST(:end AS timestamptz) + interval '1 hour')
         ORDER BY o.interval_start, o.created_at DESC, o.id)
    ) AS left_there
    WHERE EXISTS (
        SELECT FROM hr_hourly h
        WHERE h.bucket = c.bucket AND h.device_id = c.device_id
          AND h.bucket >= :start AND h.bucket < :end)
    GROUP BY c.bucket, c.device_id
) AS hours_without_deleted"""


async def _only_device_rows(session, owner_id: UUID) -> list[dict[str, Any]]:
    """Each phone name of this person that has one row in ``devices``, with that row.

    A name in two spellings has two rows, and a deletion takes a reading out under the
    lower one only. Which readings under the other are still true, the tables do not say.
    Those hours stay as they are saved.
    """
    rows = await session.execute(text("SELECT id, device_type FROM devices"))
    found: dict[str, list[int]] = {}
    for device_id, name in rows.all():
        stream_id = str(identity.resolve_apple_origin(owner_id, name).stream_id)
        found.setdefault(stream_id, []).append(device_id)
    return [
        {"stream_id": stream_id, "device_id": ids[0]}
        for stream_id, ids in found.items()
        if len(ids) == 1
    ]


async def _hours_of(
    session, owner_id: UUID, start: datetime, end: datetime
) -> tuple[str | None, dict[str, Any]]:
    """Where one person's heart rate by the hour is read, and what that query needs.

    The place is None when only raw rows can say.
    """
    if not await _heart_rate_is_single_owner(session, owner_id):
        return None, {}
    who = {"owner_id": str(owner_id)}
    result = await session.execute(
        text(
            """
            SELECT EXISTS (
                SELECT 1 FROM heart_rate
                WHERE status <> 'active'
                  AND time >= :start AND time < CAST(:end AS timestamptz) + interval '1 hour'
            ) AS replaced, EXISTS (
                SELECT 1 FROM phone_deleted_records
                WHERE owner_id = CAST(:owner_id AS UUID) AND metric = 'heart_rate' AND removed
            ) AS deleted
            """
        ),
        {"start": start, "end": end, **who},
    )
    row = result.fetchone()
    if row is not None and row.replaced:
        return _HOURS_WITHOUT_REPLACED, who
    if row is not None and row.deleted:
        devices = await _only_device_rows(session, owner_id)
        if devices:
            # A plan kept for any window reads the phone's records one by one, in the order
            # of their time. With the window known, whole weeks are read at once.
            await session.execute(text("SET LOCAL plan_cache_mode = force_custom_plan"))
            return _with_late_hours(_HOURS_WITHOUT_DELETED), {
                **who,
                "workspace_id": str(DEFAULT_WORKSPACE_ID),
                "devices": json.dumps(devices),
            }
    return _with_late_hours("hr_hourly"), who


async def fetch_hr_observations(
    session,
    start: datetime,
    end: datetime,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
) -> list[tuple[datetime, float]]:
    """Return ``(bucket, avg_bpm)`` pairs for one owner.

    Reads ``hr_hourly`` while it holds only this owner's rows, with a raw
    fallback when it is empty (keeps the detector usable on fresh installs).
    With more than one owner the hourly aggregate would mix people, so the
    owner-filtered raw buckets are the only source.
    """
    hours, needs = await _hours_of(session, owner_id, start, end)
    if hours is not None:
        result = await session.execute(
            text(
                f"""
                SELECT bucket, avg_bpm::float AS value
                FROM {hours}
                WHERE bucket >= :start AND bucket < :end
                  AND avg_bpm IS NOT NULL
                ORDER BY bucket ASC
                """
            ),
            {"start": start, "end": end} | needs,
        )
        rows = _fetchall(result)
        if rows:
            return [(row.bucket, float(row.value)) for row in rows if row.value is not None]

    result = await session.execute(
        text(
            """
            SELECT date_trunc('hour', time) AS bucket,
                   avg(bpm)::float AS value
            FROM heart_rate
            WHERE time >= :start AND time < :end
              AND status = 'active'
              AND owner_id = CAST(:owner_id AS UUID)
            GROUP BY bucket
            ORDER BY bucket ASC
            """
        ),
        {"start": start, "end": end, "owner_id": str(owner_id)},
    )
    rows = _fetchall(result)
    return [(row.bucket, float(row.value)) for row in rows if row.value is not None]


async def fetch_hrv_observations(
    session,
    start: datetime,
    end: datetime,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
) -> list[tuple[datetime, float]]:
    """Return ``(time, value_ms)`` pairs from the raw ``hrv`` hypertable for one owner."""
    result = await session.execute(
        text(
            """
            SELECT time, value_ms::float AS value
            FROM hrv
            WHERE time >= :start AND time < :end
              AND status = 'active'
              AND owner_id = CAST(:owner_id AS UUID)
            ORDER BY time ASC
            """
        ),
        {"start": start, "end": end, "owner_id": str(owner_id)},
    )
    rows = _fetchall(result)
    return [(row.time, float(row.value)) for row in rows if row.value is not None]


async def fetch_resting_hr_observations(
    session,
    start: datetime,
    end: datetime,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
    workspace_id: UUID = DEFAULT_WORKSPACE_ID,
) -> list[tuple[datetime, float]]:
    """Return ``(time, bpm)`` pairs of the resting heart rate a device reports, about one a day.

    One device only, the one with the most values in the last 60 days: a watch
    and a ring disagree by several beats, which would read as an unusual day.
    """
    metric_id = "vital.resting_heart_rate"
    result = await session.execute(
        text(
            """
            WITH readings AS (
                SELECT interval_start, numeric_value, stream_id
                FROM canonical_observations
                WHERE owner_id = CAST(:owner_id AS UUID)
                  AND workspace_id = CAST(:workspace_id AS UUID)
                  AND metric_id = :metric_id
                  AND numeric_value IS NOT NULL
                  AND status = 'active'
                  AND aggregation_scope = :aggregation_scope
            ), device AS (
                SELECT stream_id
                FROM readings
                GROUP BY stream_id
                ORDER BY count(*) FILTER (
                             WHERE interval_start >= now() - interval '60 days'
                         ) DESC,
                         max(interval_start) DESC,
                         stream_id
                LIMIT 1
            )
            SELECT readings.interval_start AS time, readings.numeric_value::float AS value
            FROM readings
            JOIN device ON readings.stream_id IS NOT DISTINCT FROM device.stream_id
            WHERE readings.interval_start >= :start AND readings.interval_start < :end
            ORDER BY readings.interval_start ASC
            """
        ),
        {
            "start": start,
            "end": end,
            "owner_id": str(owner_id),
            "workspace_id": str(workspace_id),
            "metric_id": metric_id,
            "aggregation_scope": str(preferred_read_scope(metric_id)),
        },
    )
    return [(row.time, float(row.value)) for row in _fetchall(result)]


async def fetch_workouts(
    session,
    start: datetime,
    end: datetime,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
) -> list[dict[str, Any]]:
    """Return ``[{start, end}, ...]`` for one owner's workouts overlapping the window."""
    result = await session.execute(
        text(
            """
            SELECT start_time, end_time
            FROM workouts
            WHERE start_time <= :end AND end_time >= :start
              AND owner_id = CAST(:owner_id AS UUID)
            ORDER BY start_time ASC
            """
        ),
        {"start": start, "end": end, "owner_id": str(owner_id)},
    )
    rows = _fetchall(result)
    return [
        {"start": row.start_time, "end": row.end_time}
        for row in rows
        if row.start_time is not None and row.end_time is not None
    ]


# ──────────────────────────────────────────────────────────────────────
# Trend daily-value fetches (was: analysis.statistical.trends)
# ──────────────────────────────────────────────────────────────────────


async def fetch_heart_rate_daily_from_hourly(
    session,
    start: datetime,
    end: datetime,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
    time_zone: str = "UTC",
    day_boundary_minutes: int = 0,
) -> list[Any]:
    """Daily heart rate from ``hr_hourly`` — empty once it would mix owners.

    The caller already falls back to :func:`fetch_heart_rate_daily_from_raw`
    on an empty answer, so returning nothing is how a multi-owner install
    reaches the owner-filtered path.
    """
    hours, needs = await _hours_of(session, owner_id, start, end)
    if hours is None:
        return []
    result = await session.execute(
        text(
            f"""
            SELECT ((bucket AT TIME ZONE :time_zone)
                    - make_interval(mins => :day_boundary_minutes))::date AS day,
                   avg(avg_bpm)::float AS value,
                   sum(samples) AS sample_count
            FROM {hours}
            WHERE bucket >= :start AND bucket < :end
              AND avg_bpm IS NOT NULL
            GROUP BY day
            ORDER BY day ASC
            """
        ),
        {
            "start": start,
            "end": end,
            "time_zone": time_zone,
            "day_boundary_minutes": day_boundary_minutes,
        }
        | needs,
    )
    return _fetchall(result)


async def fetch_heart_rate_daily_from_raw(
    session,
    start: datetime,
    end: datetime,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
    time_zone: str = "UTC",
    day_boundary_minutes: int = 0,
) -> list[Any]:
    result = await session.execute(
        text(
            """
            SELECT ((time AT TIME ZONE :time_zone)
                    - make_interval(mins => :day_boundary_minutes))::date AS day,
                   avg(bpm)::float AS value,
                   count(*) AS sample_count
            FROM heart_rate
            WHERE time >= :start AND time < :end
              AND status = 'active'
              AND owner_id = CAST(:owner_id AS UUID)
            GROUP BY day
            ORDER BY day ASC
            """
        ),
        {
            "start": start,
            "end": end,
            "owner_id": str(owner_id),
            "time_zone": time_zone,
            "day_boundary_minutes": day_boundary_minutes,
        },
    )
    return _fetchall(result)


async def fetch_hrv_daily(
    session,
    start: datetime,
    end: datetime,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
    time_zone: str = "UTC",
    day_boundary_minutes: int = 0,
) -> list[Any]:
    result = await session.execute(
        text(
            """
            SELECT ((time AT TIME ZONE :time_zone)
                    - make_interval(mins => :day_boundary_minutes))::date AS day,
                   avg(value_ms)::float AS value,
                   count(*) AS sample_count
            FROM hrv
            WHERE time >= :start AND time < :end
              AND status = 'active'
              AND owner_id = CAST(:owner_id AS UUID)
            GROUP BY day
            ORDER BY day ASC
            """
        ),
        {
            "start": start,
            "end": end,
            "owner_id": str(owner_id),
            "time_zone": time_zone,
            "day_boundary_minutes": day_boundary_minutes,
        },
    )
    return _fetchall(result)


async def summarize_metric_window(
    session,
    metric_id: str,
    start: datetime,
    end: datetime,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
    workspace_id: UUID = DEFAULT_WORKSPACE_ID,
) -> dict[str, Any]:
    """avg / min / max / count of a canonical metric's numeric values over ``[start, end)``.

    The canonical-store analogue of the per-table ``hr_summary`` / ``hrv_summary``
    helpers, generic over any ontology ``metric_id`` — lets the period aggregator
    summarize the whole dual-written metric set, not just HR/HRV. Owner / workspace
    default to the v1 single-tenant sentinel; non-numeric metrics return ``count=0``.
    """
    result = await session.execute(
        text(
            """
            SELECT avg(numeric_value)::float AS avg_v,
                   min(numeric_value)::float AS min_v,
                   max(numeric_value)::float AS max_v,
                   count(numeric_value) AS count_v
            FROM canonical_observations
            WHERE owner_id = :owner_id
              AND workspace_id = :workspace_id
              AND metric_id = :metric_id
              AND interval_start >= :start
              AND interval_start < :end
              AND numeric_value IS NOT NULL
              AND status = 'active'
              AND aggregation_scope = :aggregation_scope
              AND (
                   :aggregation_scope = 'owner_all_source_day_total'
                   OR stream_id IS NOT DISTINCT FROM (
                       -- One device per metric: never average two sources (an
                       -- Apple Watch and a Whoop) into one number. The stream
                       -- with the most readings in the last 60 days, then the
                       -- most recent; fixed per run, so a window and its
                       -- baseline always read the same device.
                       SELECT pick.stream_id
                         FROM canonical_observations AS pick
                        WHERE pick.owner_id = :owner_id
                          AND pick.workspace_id = :workspace_id
                          AND pick.metric_id = :metric_id
                          AND pick.numeric_value IS NOT NULL
                          AND pick.status = 'active'
                          AND pick.aggregation_scope = :aggregation_scope
                        GROUP BY pick.stream_id
                        ORDER BY count(*) FILTER (
                                     WHERE pick.interval_start >= now() - interval '60 days'
                                 ) DESC,
                                 max(pick.interval_start) DESC,
                                 pick.stream_id
                        LIMIT 1
                   )
              )
            """
        ),
        {
            "owner_id": str(owner_id),
            "workspace_id": str(workspace_id),
            "metric_id": metric_id,
            "start": start,
            "end": end,
            "aggregation_scope": str(preferred_read_scope(metric_id)),
        },
    )
    row = result.fetchone()
    if row is None:
        return {"avg": None, "min": None, "max": None, "count": 0}
    return {
        "avg": row.avg_v,
        "min": row.min_v,
        "max": row.max_v,
        "count": row.count_v or 0,
    }


async def fetch_metric_daily_series(
    session,
    metric_id: str,
    start: datetime,
    end: datetime,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
    workspace_id: UUID = DEFAULT_WORKSPACE_ID,
    time_zone: str = "UTC",
    day_boundary_minutes: int = 0,
) -> list[Any]:
    """Daily mean of a canonical metric's numeric values over ``[start, end)``.

    Generic over *any* ontology ``metric_id`` — reads the canonical
    Observation store (the ADR-0001 truth), not a per-metric legacy table, so
    the correlation engine isn't limited to the handful of metrics with
    bespoke daily aggregates. Returns rows with ``.day`` (date) and ``.value``
    (float daily mean), ascending; superseded rows are excluded. A reading is
    on the day that starts ``day_boundary_minutes`` after midnight in
    ``time_zone``; a daily total and a once-a-day value are stamped at the
    phone's midnight and keep their own date. Owner / workspace default to
    the v1 single-tenant sentinel.
    """
    result = await session.execute(
        text(
            """
            SELECT CASE WHEN aggregation_scope = 'interval_component'
                        THEN ((interval_start AT TIME ZONE :time_zone)
                              - make_interval(mins => :day_boundary_minutes))::date
                        ELSE ((interval_start + interval '12 hours')
                              AT TIME ZONE :time_zone)::date
                   END AS day,
                   avg(numeric_value)::float AS value,
                   count(*) AS sample_count
            FROM canonical_observations
            WHERE owner_id = :owner_id
              AND workspace_id = :workspace_id
              AND metric_id = :metric_id
              AND interval_start >= :start
              AND interval_start < :end
              AND numeric_value IS NOT NULL
              AND status = 'active'
              AND aggregation_scope = :aggregation_scope
              AND (
                   :aggregation_scope = 'owner_all_source_day_total'
                   OR stream_id IS NOT DISTINCT FROM (
                       -- One device per metric: never average two sources (an
                       -- Apple Watch and a Whoop) into one number. The stream
                       -- with the most readings in the last 60 days, then the
                       -- most recent; fixed per run, so a window and its
                       -- baseline always read the same device.
                       SELECT pick.stream_id
                         FROM canonical_observations AS pick
                        WHERE pick.owner_id = :owner_id
                          AND pick.workspace_id = :workspace_id
                          AND pick.metric_id = :metric_id
                          AND pick.numeric_value IS NOT NULL
                          AND pick.status = 'active'
                          AND pick.aggregation_scope = :aggregation_scope
                        GROUP BY pick.stream_id
                        ORDER BY count(*) FILTER (
                                     WHERE pick.interval_start >= now() - interval '60 days'
                                 ) DESC,
                                 max(pick.interval_start) DESC,
                                 pick.stream_id
                        LIMIT 1
                   )
              )
            GROUP BY day
            ORDER BY day ASC
            """
        ),
        {
            "owner_id": str(owner_id),
            "workspace_id": str(workspace_id),
            "metric_id": metric_id,
            "start": start,
            "end": end,
            "time_zone": time_zone,
            "day_boundary_minutes": day_boundary_for(metric_id, day_boundary_minutes),
            "aggregation_scope": str(preferred_read_scope(metric_id)),
        },
    )
    return _fetchall(result)


# ──────────────────────────────────────────────────────────────────
#  Data-readiness coverage  (Insight Action Loop — card #1)
# ──────────────────────────────────────────────────────────────────


async def fetch_canonical_coverage(
    session,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
    workspace_id: UUID = DEFAULT_WORKSPACE_ID,
    time_zone: str = "UTC",
    day_boundary_minutes: int = 0,
    with_parts: bool = False,
) -> list[dict[str, Any]]:
    """Per-metric coverage over the whole canonical store, one row per metric_id.

    The read behind the data-readiness card: for every metric that has any
    active observation, how much is there (count + distinct days) and over what
    span (first / last observation, last ingest). The analysis layer turns these
    into "analyzable now / needs N more days" via the sufficiency gates. Owner /
    workspace default to the v1 single-tenant sentinel.

    ``with_parts`` also names the metrics whose day total no device sent, only
    parts of a day (single walks). They carry ``only_parts``: a person has these
    readings, the analysis does not read them.

    Read half a year at a time: see ``storage.timescale.history``.
    """
    columns = """
            SELECT metric_id,
                   count(*) AS observation_count,
                   array_agg(DISTINCT
                         CASE WHEN aggregation_scope = 'interval_component'
                              THEN ((interval_start AT TIME ZONE :time_zone)
                                    - make_interval(mins =>
                                        CASE WHEN metric_id = ANY(:calendar_day_metric_ids)
                                             THEN 0 ELSE :day_boundary_minutes END))::date
                              ELSE ((interval_start + interval '12 hours')
                                    AT TIME ZONE :time_zone)::date
                         END) AS days,
                   min(interval_start) AS first_at,
                   max(interval_start) AS last_at,
                   max(created_at) AS last_ingested_at
            FROM canonical_observations
            WHERE owner_id = :owner_id
              AND workspace_id = :workspace_id
              AND status = 'active'
              AND interval_start BETWEEN :span_start AND :span_end
    """
    read = text(
        columns
        + """
              AND aggregation_scope = CASE
                    WHEN metric_id = ANY(:daily_total_metric_ids)
                        THEN :day_total_scope
                        ELSE :component_scope
                  END
            GROUP BY metric_id
        """
    )
    params = {
        "owner_id": str(owner_id),
        "workspace_id": str(workspace_id),
        # Coverage must count what the ANALYSIS will actually read, one scope
        # per metric — otherwise a metric carrying both scales reports an
        # inflated observation_count and every sufficiency gate reads
        # "analyzable now" on days that hold a single real value.
        "daily_total_metric_ids": sorted(daily_total_metric_ids()),
        "day_total_scope": str(AggregationScope.OWNER_ALL_SOURCE_DAY_TOTAL),
        "component_scope": str(AggregationScope.INTERVAL_COMPONENT),
        "calendar_day_metric_ids": sorted(CALENDAR_DAY_METRICS),
        "time_zone": time_zone,
        "day_boundary_minutes": day_boundary_minutes,
    }
    spans = await whole_history(session, "canonical_observations")
    found = await _coverage_rows(session, read, params, spans)
    if with_parts:
        params["daily_total_metric_ids"] = sorted(
            daily_total_metric_ids() - {row["metric_id"] for row in found}
        )
        parts = text(columns + "AND metric_id = ANY(:daily_total_metric_ids) GROUP BY metric_id")
        params.pop("day_total_scope")
        params.pop("component_scope")
        found += [
            {**row, "only_parts": True}
            for row in await _coverage_rows(session, parts, params, spans)
        ]
    return sorted(found, key=lambda row: row["metric_id"])


async def _coverage_rows(session, read, params: dict[str, Any], spans) -> list[dict[str, Any]]:
    totals: dict[str, dict[str, Any]] = {}
    async for rows in rows_by_span(session, read, params, spans):
        for row in rows:
            total = totals.setdefault(
                row.metric_id,
                {"count": 0, "days": set(), "first": [], "last": [], "ingested": []},
            )
            total["count"] += row.observation_count
            total["days"].update(row.days)
            total["first"].append(row.first_at)
            total["last"].append(row.last_at)
            total["ingested"].append(row.last_ingested_at)
    return [
        {
            "metric_id": metric_id,
            "observation_count": total["count"],
            "days_with_data": len(total["days"]),
            "first_observation_at": min(total["first"]),
            "last_observation_at": max(total["last"]),
            "last_ingested_at": max(total["ingested"]),
        }
        for metric_id, total in totals.items()
    ]


async def fetch_last_ingested_at(
    session,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
    workspace_id: UUID = DEFAULT_WORKSPACE_ID,
) -> datetime | None:
    """``max(created_at)`` over active canonical observations — the freshness scalar.

    The change-fingerprint surface only needs "when did data last land", not
    the full per-source attribution aggregate (which walks the whole store and
    parses provenance JSONB per row). This single max is index-assisted by
    migration 018's ``(owner_id, workspace_id, created_at)`` partial index.
    """
    result = await session.execute(
        text(
            """
            SELECT max(created_at) AS last_ingested_at
            FROM canonical_observations
            WHERE owner_id = :owner_id
              AND workspace_id = :workspace_id
              AND status = 'active'
            """
        ),
        {"owner_id": str(owner_id), "workspace_id": str(workspace_id)},
    )
    row = result.fetchone()
    return row.last_ingested_at if row is not None else None


async def fetch_canonical_sources(
    session,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
    workspace_id: UUID = DEFAULT_WORKSPACE_ID,
) -> list[dict[str, Any]]:
    """Source attribution over the canonical store, one row per source plugin.

    Groups active observations by their provenance ``source_plugin_id`` (the
    human-meaningful name like ``apple_healthkit``, not the opaque source UUID)
    so the readiness card can show *where* the data came from and when each
    source last delivered. Read half a year at a time, as the coverage above.
    """
    read = text(
        """
            SELECT provenance->>'source_plugin_id' AS source_plugin_id,
                   count(*) AS observation_count,
                   max(created_at) AS last_ingested_at
            FROM canonical_observations
            WHERE owner_id = :owner_id
              AND workspace_id = :workspace_id
              AND status = 'active'
              AND interval_start BETWEEN :span_start AND :span_end
            GROUP BY 1
        """
    )
    params = {"owner_id": str(owner_id), "workspace_id": str(workspace_id)}
    counts: dict[str | None, int] = {}
    latest: dict[str | None, datetime] = {}
    spans = await whole_history(session, "canonical_observations")
    async for rows in rows_by_span(session, read, params, spans):
        for row in rows:
            name = row.source_plugin_id
            counts[name] = counts.get(name, 0) + row.observation_count
            latest[name] = max(row.last_ingested_at, latest.get(name, row.last_ingested_at))
    return [
        {
            "source_plugin_id": name,
            "observation_count": counts[name],
            "last_ingested_at": latest[name],
        }
        for name in sorted(counts, key=lambda name: (-counts[name], name is None, name or ""))
    ]


class TimescaleReadinessRepository:
    """TimescaleDB-backed :class:`storage.ports.ReadinessRepository`."""

    async def fetch_canonical_coverage(
        self,
        session,
        *,
        owner_id: UUID = DEFAULT_OWNER_ID,
        workspace_id: UUID = DEFAULT_WORKSPACE_ID,
        with_parts: bool = False,
    ) -> list[dict[str, Any]]:
        time_basis = await saved_analytical_time(session, owner_id=owner_id)
        return await fetch_canonical_coverage(
            session,
            owner_id=owner_id,
            workspace_id=workspace_id,
            time_zone=time_basis.time_zone,
            day_boundary_minutes=time_basis.day_boundary_minutes,
            with_parts=with_parts,
        )

    async def fetch_canonical_sources(
        self,
        session,
        *,
        owner_id: UUID = DEFAULT_OWNER_ID,
        workspace_id: UUID = DEFAULT_WORKSPACE_ID,
    ) -> list[dict[str, Any]]:
        return await fetch_canonical_sources(session, owner_id=owner_id, workspace_id=workspace_id)

    async def fetch_last_ingested_at(
        self,
        session,
        *,
        owner_id: UUID = DEFAULT_OWNER_ID,
        workspace_id: UUID = DEFAULT_WORKSPACE_ID,
    ) -> datetime | None:
        return await fetch_last_ingested_at(session, owner_id=owner_id, workspace_id=workspace_id)


default_readiness_repository = TimescaleReadinessRepository()
