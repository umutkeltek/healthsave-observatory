"""TimescaleDB-backed measurement writers.

Phase 5E lifted the per-metric SQL out of ``server.ingestion.handlers``
and ``server.ingestion.sleep`` into this module. The original modules
are now thin re-export shims so existing callers (registry, route,
tests, the catch-all server package re-exports) keep working.

ARCH-001: the pure helpers (parsers, mappers, owner sentinel) now live BELOW
this layer — ``normalization.parsers`` / ``normalization.mappers`` and
``contracts._base.DEFAULT_OWNER_ID`` — so storage no longer imports the API
package (``server.*``). ``server.ingestion.{parsers,mappers}`` are thin
re-export shims for the API layer + plugins. This also retires the old
``server.__init__`` import-cycle workaround entirely.
"""

from __future__ import annotations

import re
from datetime import timedelta
from json import dumps
from typing import TYPE_CHECKING
from uuid import UUID

from contracts._base import DEFAULT_OWNER_ID
from normalization.apple import apple_wire_metric
from normalization.fusion import (
    WIRE_AGGREGATION_BY_SCOPE,
    AggregationScope,
    classify_wire_aggregation_scope,
)
from normalization.heartbeat import HEARTBEAT_SERIES_WIRE_METRIC, heartbeat_series_problem
from normalization.identity import normalize_origin
from normalization.mappers import (
    ACTIVITY_FIELDS,
    DAILY_ACTIVITY_QUANTITY_FIELDS,
    DEDICATED_TABLES,
)
from normalization.parsers import (
    day_total_date,
    duration_ms_between,
    first_present,
    parse_ts,
    to_float,
    to_int,
)
from pydantic_core import to_json
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from storage.results import IngestWriteResult, RetryableMeasurementConflict
from storage.timescale.history import parts_holding, searches, spans_of, whole_history

if TYPE_CHECKING:
    from collections.abc import Iterable

    from contracts.observation import Observation


def _sample_source(sample: dict) -> str | None:
    """Extract the source label from a HealthKit-shaped sample.

    HealthSave iOS / Health Sync / Garmin / Whoop normalizers all use
    one of ``source`` / ``sourceName`` / ``source_id`` / ``device`` /
    ``deviceName`` to carry the device-or-app label. Stored as
    ``source_id`` in the metric tables.
    """
    value = first_present(
        sample, "source", "sourceName", "source_id", "device", "deviceName", "device_id"
    )
    if value is None:
        return None
    text_value = str(value).strip()
    return text_value or None


def _bump_rejected(metric: str, reason: str) -> None:
    """Phase 5G: surface silent sample rejections.

    Pre-5G the ``if t is None or v is None: continue`` pattern in
    every ingest helper threw away malformed samples without any
    counter or warning log. iOS shipping a date-format change would
    look like ``records: 0`` to operators — "nothing to insert"
    when the truth was "every sample failed to parse." Lazy import
    of the counter so this module stays usable from CLI scripts that
    don't load the FastAPI app.
    """
    try:
        from observability.metrics import INGEST_REJECTED

        INGEST_REJECTED.labels(metric=metric, reason=reason).inc()
    except Exception:  # pragma: no cover - metrics import optional
        # Failing to bump a counter is never a reason to fail ingest.
        pass


def _inserted_new_flag(result: object) -> bool | None:
    """Read ``RETURNING (xmax = 0) AS inserted_new`` when the session exposes it."""

    mappings = getattr(result, "mappings", None)
    if mappings is None:
        return None
    row = mappings().first()
    if row is None:
        return None
    value = row.get("inserted_new") if hasattr(row, "get") else None
    if value is None:
        return None
    return bool(value)


async def _execute_insert_with_result(
    session: AsyncSession,
    sql: str,
    params: dict,
) -> bool | None:
    result = await session.execute(text(sql), params)
    return _inserted_new_flag(result)


def _dedupe_rows_for_upsert(
    rows: list[dict],
    key_cols: list[str],
    metric: str,
    *,
    merge_non_null: bool = False,
) -> tuple[list[dict], int]:
    """Collapse same-conflict-key rows so one multi-row upsert stays valid.

    Postgres rejects a single ``INSERT ... ON CONFLICT DO UPDATE`` whose VALUES
    touch the same conflict key twice (CardinalityViolationError), and real
    HealthKit exports do produce same-timestamp duplicates in one batch. The
    per-row upsert loop absorbed those as sequential updates; the batched path
    must collapse them first. Last row wins, matching sequential semantics;
    ``merge_non_null`` makes later non-None values override per column instead,
    matching COALESCE-style update sets. An in-batch collision is legitimate
    full-export overlap, NOT a rejection — callers count it as
    ``deduped_in_batch`` so the receipt never calls it "rejected".
    """
    seen: dict[tuple, dict] = {}
    dedup_count = 0
    for row in rows:
        key = tuple(row.get(c) for c in key_cols)
        if key in seen:
            dedup_count += 1
            _bump_rejected(metric, "in_batch_dedupe")
            if merge_non_null:
                merged = dict(seen[key])
                merged.update({k: v for k, v in row.items() if v is not None})
                seen[key] = merged
                continue
        seen[key] = row
    return list(seen.values()), dedup_count


async def _execute_batch_insert_with_flags(
    session: AsyncSession,
    table: str,
    sql_columns: list[str],
    bind_keys: list[str],
    rows: list[dict],
    *,
    conflict_clause: str | None = None,
    update_set: str = "",
    flag_column: str = "inserted_new",
) -> list[bool | None]:
    """PERFORMANCE-001: single-round-trip upsert of N rows; returns per-row flags.

    A multi-row batch is one JSON recordset parameter. PostgreSQL reads each
    field using the destination column's type. This keeps one compiled and
    prepared statement per column set regardless of sample count. Single rows
    retain their named binds; both paths return the same per-row flags.
    """
    if not rows:
        return []
    if not sql_columns or not bind_keys or len(sql_columns) != len(bind_keys):
        return [None] * len(rows)

    insert_prefix = f"INSERT INTO {table} ({', '.join(sql_columns)})"
    if conflict_clause:
        update_clause = (
            f" ON CONFLICT {conflict_clause} DO UPDATE SET {update_set}"
            if update_set
            else f" ON CONFLICT {conflict_clause} DO NOTHING"
        )
    else:
        update_clause = ""
    returning_clause = f" RETURNING (xmax = 0) AS {flag_column}"

    if len(rows) == 1:
        placeholders = ", ".join(f":{key}" for key in bind_keys)
        sql = f"{insert_prefix} VALUES ({placeholders}){update_clause}{returning_clause}"
        params = {key: rows[0].get(key) for key in bind_keys}
        result = await session.execute(text(sql), params)
        mappings = getattr(result, "mappings", None)
        if mappings is None:
            return [None]
        row = mappings().first()
        if row is None:
            return [None]
        value = row.get(flag_column) if hasattr(row, "get") else None
        return [None if value is None else bool(value)]

    records = [
        {column: row.get(key) for column, key in zip(sql_columns, bind_keys, strict=True)}
        for row in rows
    ]
    sql = (
        f"{insert_prefix} SELECT {', '.join(sql_columns)} "
        f"FROM json_populate_recordset(NULL::{table}, CAST(:records AS json)) "
        f"AS incoming{update_clause}{returning_clause}"
    )
    result = await session.execute(
        text(sql), {"records": to_json(records, inf_nan_mode="strings").decode()}
    )
    mappings = getattr(result, "mappings", None)
    flags: list[bool | None] = []
    if mappings is None:
        flags = [None] * len(rows)
    else:
        rows_obj = mappings()
        if hasattr(rows_obj, "all"):
            all_rows = rows_obj.all()
            for row in all_rows:
                value = row.get(flag_column) if hasattr(row, "get") else None
                flags.append(None if value is None else bool(value))
        else:
            for _ in range(len(rows)):
                row = rows_obj.first()
                if row is None:
                    flags.append(None)
                    continue
                value = row.get(flag_column) if hasattr(row, "get") else None
                flags.append(None if value is None else bool(value))
    while len(flags) < len(rows):
        flags.append(None)
    return flags[: len(rows)]


_NEW_DEVICE_LOCK = 753270


async def _get_or_create_device(session: AsyncSession, device_type: str) -> int:
    # Read first: the device almost always exists, and a plain SELECT takes no
    # row lock. The upsert below DOES lock the row until COMMIT — and device
    # resolution opens the ingest transaction that only commits after the whole
    # batch is written (server/api/ingest.py), so upserting unconditionally
    # would make every concurrent batch from the same device queue behind the
    # previous batch's entire write.
    result = await session.execute(
        text("SELECT id FROM devices WHERE device_type = :dt"), {"dt": device_type}
    )
    row = result.first()
    if row:
        return row[0]
    # First sighting: one upload at a time, and look again after the wait. The
    # insert keeps ``devices`` locked until COMMIT, and a table that gets a new
    # chunk needs a stronger lock on it. Two uploads that both inserted would
    # each wait for the other, and the database would refuse one of them.
    await session.execute(text(f"SELECT pg_advisory_xact_lock({_NEW_DEVICE_LOCK})"))
    result = await session.execute(
        text("SELECT id FROM devices WHERE device_type = :dt"), {"dt": device_type}
    )
    row = result.first()
    if row:
        return row[0]
    # DO UPDATE (not DO NOTHING), so that there is a row to RETURN even when
    # something that does not take the lock was quicker.
    result = await session.execute(
        text("""
            INSERT INTO devices (device_type)
            VALUES (:dt)
            ON CONFLICT (device_type) DO UPDATE
            SET device_type = EXCLUDED.device_type
            RETURNING id
        """),
        {"dt": device_type},
    )
    return result.scalar()


async def _log_raw_ingestion(
    session: AsyncSession, device_id: int | None, raw_payload: dict
) -> int | None:
    result = await session.execute(
        text("""
            INSERT INTO raw_ingestion_log
                (device_id, source_type, endpoint, raw_payload, processed)
            VALUES
                (:device_id, :source_type, :endpoint, CAST(:raw_payload AS jsonb), false)
            RETURNING id
        """),
        {
            "device_id": device_id,
            "source_type": "healthsave",
            "endpoint": "/api/apple/batch",
            "raw_payload": dumps(raw_payload),
        },
    )
    return result.scalar()


async def _mark_raw_ingestion_processed(session: AsyncSession, raw_log_id: int | None) -> None:
    if raw_log_id is None:
        return
    await session.execute(
        text("UPDATE raw_ingestion_log SET processed = true WHERE id = :id"),
        {"id": raw_log_id},
    )


# ──────────────────────────────────────────────────────────────────
#  Per-metric ingest dispatch
# ──────────────────────────────────────────────────────────────────


async def _ingest_metric(
    session: AsyncSession,
    device_id: int,
    metric: str,
    samples: list[dict],
    owner_id: UUID = DEFAULT_OWNER_ID,
) -> IngestWriteResult:
    """Route a parsed batch to the correct writer.

    Falls back to ``quantity_samples`` (catch-all) when no dedicated
    path exists for the metric.
    """
    if metric == "activity_summaries":
        return await _ingest_activity(session, device_id, samples, owner_id=owner_id)
    if metric in DAILY_ACTIVITY_QUANTITY_FIELDS:
        return await _ingest_cumulative_by_scope(
            session, device_id, metric, samples, owner_id=owner_id
        )
    if metric == "sleep_analysis":
        return await _ingest_sleep(session, device_id, samples, owner_id=owner_id)
    if metric == "medication_dose_event":
        return await _ingest_medication_dose_events(session, device_id, samples, owner_id=owner_id)
    if metric == "workouts":
        return await _ingest_workouts(session, device_id, samples, owner_id=owner_id)
    if metric == "ecg":
        return await _ingest_ecg(session, device_id, samples, owner_id=owner_id)
    if metric == HEARTBEAT_SERIES_WIRE_METRIC:
        return _count_heartbeat_series(samples)
    if metric in DEDICATED_TABLES:
        return await _ingest_dedicated(session, device_id, metric, samples, owner_id=owner_id)
    return await _ingest_generic(session, device_id, metric, samples, owner_id=owner_id)


_INCOMING_IDENTITY_ROWS = """
    unnest(CAST(:time AS timestamptz[]), CAST(:device_id AS integer[]),
           CAST(:owner_id AS uuid[]), CAST(:source_uuid AS uuid[]))
    AS incoming(time, device_id, owner_id, source_uuid)
"""


# The rows an incoming one meets: its own sample, or the active one in its place.
_MET_BY_INCOMING = f"""
    EXISTS (
        SELECT 1
        FROM {_INCOMING_IDENTITY_ROWS}
        WHERE existing.owner_id = incoming.owner_id
          AND existing.time = incoming.time
          AND (
            existing.source_uuid = incoming.source_uuid
            OR (existing.device_id = incoming.device_id AND existing.status = 'active')
          )
    )
"""


def _column_arrays(rows: list[dict], *keys: str) -> dict[str, list]:
    return {key: [row[key] for row in rows] for key in keys}


async def _promote_legacy_source_uuids(
    session: AsyncSession,
    table: str,
    rows: list[dict],
) -> None:
    """Attach incoming UUID identity to matching active legacy rows.

    Rows written before source_uuid support may already occupy the legacy
    (time, device_id, owner_id) unique slot. Promote those rows before the
    UUID-aware upsert so retries can adopt the existing measurement instead
    of colliding with the legacy unique index. When the incoming sample already
    has a row of its own, that one is used and the legacy row steps aside: two
    rows cannot carry one uuid.
    """
    if not rows:
        return

    identities = _column_arrays(rows, "time", "device_id", "owner_id", "source_uuid")
    await session.execute(
        text(
            f"""
            UPDATE {table} AS existing
               SET status = 'superseded'
              FROM {_INCOMING_IDENTITY_ROWS}
             WHERE existing.time = incoming.time
               AND existing.device_id = incoming.device_id
               AND existing.owner_id = incoming.owner_id
               AND existing.status = 'active'
               AND existing.source_uuid IS NULL
               AND EXISTS (
                 SELECT 1
                 FROM {table} AS known
                 WHERE known.owner_id = incoming.owner_id
                   AND known.source_uuid = incoming.source_uuid
                   AND known.time = incoming.time
               )
            """
        ),
        identities,
    )
    await session.execute(
        text(
            f"""
            UPDATE {table} AS existing
               SET source_uuid = incoming.source_uuid
              FROM {_INCOMING_IDENTITY_ROWS}
             WHERE existing.time = incoming.time
               AND existing.device_id = incoming.device_id
               AND existing.owner_id = incoming.owner_id
               AND existing.status = 'active'
               AND existing.source_uuid IS NULL
            """
        ),
        identities,
    )


async def _supersede_revised_source_uuids(
    session: AsyncSession,
    table: str,
    rows: list[dict],
) -> list[dict]:
    """Retire the active row a revised sample replaces.

    Apple Health revises a sample by deleting it and re-inserting it under a new
    HKSample uuid at the same timestamp. The new uuid misses the
    ``uq_<table>_source_uuid`` arbiter, so the insert would collide with the
    legacy ``(time, device_id, owner_id) WHERE status = 'active'`` index and
    reject the whole batch. Mark the row it replaces ``superseded`` first.

    A superseded uuid never retires anything: an outbox replay can deliver an
    old revision after a new one and must not retire the newer row (the upsert
    never writes ``status``). A known *active* uuid can change source/device
    attribution, though: its identity upsert moves device_id, so it must also
    retire an occupied destination slot before that move.
    """
    if not rows:
        return []

    result = await session.execute(
        text(
            f"""
            UPDATE {table} AS existing
            SET status = 'superseded'
            FROM {_INCOMING_IDENTITY_ROWS}
            WHERE existing.time = incoming.time
              AND existing.device_id = incoming.device_id
              AND existing.owner_id = incoming.owner_id
              AND existing.status = 'active'
              AND existing.source_uuid IS NOT NULL
              AND existing.source_uuid <> incoming.source_uuid
              AND NOT EXISTS (
                SELECT 1
                FROM {table} AS known
                WHERE known.owner_id = incoming.owner_id
                    AND known.source_uuid = incoming.source_uuid
                    AND known.time = incoming.time
                    AND known.status = 'superseded'
              )
            RETURNING incoming.owner_id, incoming.source_uuid, incoming.time
            """
        ),
        _column_arrays(rows, "time", "device_id", "owner_id", "source_uuid"),
    )
    return [dict(row) for row in result.mappings().all()]


async def _reactivate_returned_source_uuids(
    session: AsyncSession,
    table: str,
    rows: list[dict],
) -> None:
    """Show a reading again that comes back after it was deleted.

    A HealthKit sample keeps its uuid when it is deleted and restored, by an iCloud
    re-sync for example. The upsert never writes ``status``, so without this the
    returned reading stayed hidden for ever. While another active reading holds its
    place, the superseded one is an old revision sent again, and stays as it is.
    """
    await session.execute(
        text(
            f"""
            UPDATE {table} AS existing
               SET status = 'active', device_id = incoming.device_id
              FROM {_INCOMING_IDENTITY_ROWS}
             WHERE existing.owner_id = incoming.owner_id
               AND existing.source_uuid = incoming.source_uuid
               AND existing.time = incoming.time
               AND existing.status = 'superseded'
               AND NOT EXISTS (
                 SELECT 1
                 FROM {table} AS held
                 WHERE held.time = incoming.time
                   AND held.device_id = incoming.device_id
                   AND held.owner_id = incoming.owner_id
                   AND held.status = 'active'
               )
            """
        ),
        _column_arrays(rows, "time", "device_id", "owner_id", "source_uuid"),
    )


async def _retired_identity_is_superseded(
    session: AsyncSession,
    table: str,
    identities: list[dict],
) -> bool:
    """Validate replacements after upsert locked identities absent at preflight.

    An uncommitted transaction may insert AND supersede an incoming identity,
    invisible to the earlier lock query. ON CONFLICT then updates that old row
    without a uniqueness error. Roll back every retirement in this savepoint
    if such a row was used to retire a destination. The full arbiter includes
    time and owner, not just UUID.
    """
    if not identities:
        return False
    result = await session.execute(
        text(f"""
            SELECT 1 FROM {table} AS existing
            JOIN unnest(CAST(:owner_id AS uuid[]), CAST(:source_uuid AS uuid[]),
                        CAST(:time AS timestamptz[])) AS incoming(owner_id, source_uuid, time)
              ON existing.owner_id = incoming.owner_id
             AND existing.source_uuid = incoming.source_uuid
             AND existing.time = incoming.time
            WHERE existing.status = 'superseded'
            LIMIT 1
        """),
        _column_arrays(identities, "owner_id", "source_uuid", "time"),
    )
    return result.first() is not None


async def _lock_identity_revision_rows(session: AsyncSession, table: str, rows: list[dict]) -> None:
    """Lock known identities AND destination slots before deciding replacement.

    An identity can become superseded while its upsert waits. Reading that
    status without a lock could retire an unrelated destination and then move
    only a superseded row into it. Lock both sides in a consistent order (not
    incoming-identity order, which deadlocks opposite moves). Missing slots
    remain protected by the bounded uniqueness retry below.
    """
    await session.execute(
        text(
            f"""
            SELECT existing.owner_id, existing.time, existing.source_uuid, existing.device_id
            FROM {table} AS existing
            WHERE {_MET_BY_INCOMING}
            ORDER BY existing.owner_id, existing.time, existing.source_uuid, existing.device_id
            FOR UPDATE OF existing
            """
        ),
        _column_arrays(rows, "time", "device_id", "owner_id", "source_uuid"),
    )


def _is_active_slot_conflict(exc: IntegrityError, table: str) -> bool:
    """Recognize only this writer's legacy active-slot index, including chunks.

    SQLAlchemy wraps asyncpg's error; constraint_name lives on its cause. Do
    not infer contention from all IntegrityErrors or by parsing payload text.
    """
    constraint = _violated_unique_constraint(exc)
    return constraint is not None and bool(
        re.fullmatch(rf"(?:_hyper_\d+_\d+_chunk_)?uq_{re.escape(table)}", constraint)
    )


def _violated_unique_constraint(exc: IntegrityError) -> str | None:
    """The unique constraint a 23505 names, read from asyncpg's wrapped error.

    The SQLAlchemy adapter error carries the sqlstate but not the name; walk
    the cause chain to the asyncpg error that does.
    """
    error = exc.orig
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if getattr(error, "sqlstate", None) == "23505":
            constraint = getattr(error, "constraint_name", None)
            if constraint is not None:
                return constraint
        error = error.__cause__
    return None


async def _upsert_dedicated_identity_rows(
    session: AsyncSession,
    table: str,
    rows: list[dict],
) -> list[bool | None]:
    """Reconcile and insert atomically, retrying only an overlapping slot write.

    A concurrent transaction can replace an active row after UPDATE took its
    snapshot. The identity INSERT then hits the other (active-slot) index.
    Roll back the entire reconcile/insert attempt to a savepoint and retry
    with a fresh READ COMMITTED snapshot. Canonical rows, audit records and
    other projected devices remain in the caller's encompassing transaction.

    Each part of the table that holds an earlier row is reconciled by its own
    name, oldest first, so that only those weeks are locked (see ``history``).
    """
    columns = list(rows[0].keys())
    update_set = ", ".join(
        f"{c} = EXCLUDED.{c}" for c in rows[0] if c not in ("owner_id", "source_uuid", "time")
    )
    identities = _column_arrays(rows, "time", "device_id", "owner_id", "source_uuid")
    spans = spans_of(identities["time"])
    last_conflict = None
    for _ in range(3):
        savepoint = await session.begin_nested()
        try:
            retired_for: dict[str, list[dict]] = {}
            for part in await parts_holding(session, table, _MET_BY_INCOMING, identities, spans):
                await _lock_identity_revision_rows(session, part, rows)
                await _promote_legacy_source_uuids(session, part, rows)
                retired_for[part] = await _supersede_revised_source_uuids(session, part, rows)
                await _reactivate_returned_source_uuids(session, part, rows)
            flags = await _execute_batch_insert_with_flags(
                session,
                table,
                columns,
                columns,
                rows,
                conflict_clause="(owner_id, source_uuid, time) WHERE source_uuid IS NOT NULL",
                update_set=update_set,
            )
            invalid_replacement = False
            for part, identities_there in retired_for.items():
                if await _retired_identity_is_superseded(session, part, identities_there):
                    invalid_replacement = True
                    break
        except IntegrityError as exc:
            await savepoint.rollback()
            if not _is_active_slot_conflict(exc, table):
                raise
            last_conflict = exc
        except BaseException:
            await savepoint.rollback()
            raise
        else:
            if invalid_replacement:
                await savepoint.rollback()
                last_conflict = None
                continue
            await savepoint.commit()
            return flags
    raise RetryableMeasurementConflict(
        f"Concurrent {table} revisions exceeded the retry budget; retry this batch"
    ) from last_conflict


async def _ingest_dedicated(
    session: AsyncSession,
    device_id: int,
    metric: str,
    samples: list,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
) -> IngestWriteResult:
    spec = DEDICATED_TABLES[metric]
    rows = []
    rejected_count = 0
    value_col = list(spec["columns"].values())[1]
    for s in samples:
        row = {"device_id": device_id, "owner_id": str(owner_id)}
        for src_key, dst_col in spec["columns"].items():
            val = s.get(src_key)
            if dst_col == "time":
                val = parse_ts(val)
            if dst_col in spec.get("transforms", {}):
                val = spec["transforms"][dst_col](val)
            row[dst_col] = val
        if "defaults" in spec:
            row.update(spec["defaults"])
        # Identity-aware revision key: HKSample.uuid survives delete-and-reinsert
        # revisions, so a stable source_uuid lets the v1 path detect revisions
        # instead of silently landing two values for the day (Plan 2026-09-03).
        # Optional and additive: legacy rows without uuid keep the existing
        # (time, device_id, owner_id) conflict path; uuid-bearing rows take
        # the new (owner_id, source_uuid) partial unique index.
        sample_uuid = s.get("uuid")
        if sample_uuid is not None:
            row["source_uuid"] = str(sample_uuid)
        if row.get("time") and row.get(value_col) is not None:
            rows.append(row)
        else:
            rejected_count += 1
            _bump_rejected(metric, "missing_time_or_value")

    if not rows:
        return IngestWriteResult(rejected=rejected_count)

    # Identity-aware conflict routing: rows carrying a source_uuid upsert on
    # the partial unique index uq_<table>_source_uuid (covers revision/duplicate
    # detection for Apple HealthKit delete-and-reinsert patterns); rows without
    # uuid keep the original (time, device_id, owner_id) conflict path so
    # legacy shipped clients continue to behave exactly as before.
    identity_rows = [r for r in rows if r.get("source_uuid")]
    legacy_rows = [r for r in rows if not r.get("source_uuid")]

    result = IngestWriteResult()
    dedup_count = 0

    if identity_rows:
        # TimescaleDB hypertables require the partitioning column (``time``)
        # in every unique index, so the identity arbiter is
        # (owner_id, source_uuid, time); the partial predicate must be
        # repeated for Postgres to infer the partial unique index. Same
        # uuid always implies same time (HKSample.startDate is immutable),
        # so including time costs no idempotency. sleep_sessions is a
        # plain table and keeps (owner_id, source_uuid) — see
        # _upsert_sleep_session. Migration 025 carries the matching
        # indexes.
        rows_id, dedup_id = _dedupe_rows_for_upsert(
            identity_rows, ["owner_id", "source_uuid", "time"], metric
        )
        dedup_count += dedup_id
        # Two uuids at one timestamp (a revision and the sample it replaces, in the
        # same export) still share the legacy active-row slot. Last one wins, as it
        # always has for rows without a uuid.
        rows_id, dedup_slot = _dedupe_rows_for_upsert(
            rows_id, list(spec["conflict"]) + ["owner_id"], metric
        )
        dedup_count += dedup_slot

        flags_id = await _upsert_dedicated_identity_rows(session, spec["table"], rows_id)
        for inserted_new in flags_id:
            result = result.with_insert_flag(inserted_new)

    if legacy_rows:
        # Dedup within batch on the legacy (time, device_id, owner_id) tuple.
        legacy_conflict_cols = list(spec["conflict"]) + ["owner_id"]
        rows_leg, dedup_leg = _dedupe_rows_for_upsert(legacy_rows, legacy_conflict_cols, metric)
        dedup_count += dedup_leg
        conflict_sql = ", ".join(legacy_conflict_cols)
        columns = list(rows_leg[0].keys())
        update_set = ", ".join(
            f"{c} = EXCLUDED.{c}" for c in rows_leg[0] if c not in legacy_conflict_cols
        )
        # Migration 025 rebuilt the legacy unique indexes PARTIAL on
        # status='active' (delete-and-reinsert replacements must not hit a
        # superseded row's slot). Postgres needs the predicate repeated to
        # infer the partial arbiter. Rows without a status pre-date the
        # column and default to 'active', so v1 upserts behave unchanged.
        flags_leg = await _execute_batch_insert_with_flags(
            session,
            spec["table"],
            columns,
            columns,
            rows_leg,
            conflict_clause=f"({conflict_sql}) WHERE status = 'active'",
            update_set=update_set,
        )
        for inserted_new in flags_leg:
            result = result.with_insert_flag(inserted_new)

    return result.with_counts(rejected=rejected_count, deduped_in_batch=dedup_count)


async def _ingest_generic(
    session: AsyncSession,
    device_id: int,
    metric: str,
    samples: list,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
) -> IngestWriteResult:
    """Insert into the catch-all quantity_samples table."""
    result = IngestWriteResult()
    rejected_count = 0
    rows: list[dict] = []
    for s in samples:
        t = parse_ts(s.get("date"))
        v = to_float(s.get("qty"))
        if t is None or v is None:
            rejected_count += 1
            _bump_rejected(metric, "missing_or_unparseable_date_or_qty")
            continue
        sample_metric = s.get("metric") if isinstance(s.get("metric"), str) else metric
        rows.append(
            {
                "time": t,
                "device_id": device_id,
                "metric_name": sample_metric,
                "value": v,
                "unit": s.get("unit", ""),
                "source_id": s.get("source", ""),
                "owner_id": str(owner_id),
                "source_uuid": _quantity_uuid(s),
            }
        )

    dedup_count = 0
    if rows:
        rows, dedup_count = _dedupe_rows_for_upsert(
            rows, ["time", "device_id", "metric_name", "owner_id"], metric
        )
        # PERFORMANCE-001: single multi-row VALUES for the whole batch.
        flags = await _upsert_quantity_rows(session, rows)
        for inserted_new in flags:
            result = result.with_insert_flag(inserted_new)

    return result.with_counts(rejected=rejected_count, deduped_in_batch=dedup_count)


def _quantity_uuid(sample: dict) -> str | None:
    value = sample.get("uuid")
    return value.lower() if isinstance(value, str) and value else None


async def _upsert_quantity_rows(session: AsyncSession, rows: list[dict]) -> list[bool | None]:
    columns = [
        "time",
        "device_id",
        "metric_name",
        "value",
        "unit",
        "source_id",
        "owner_id",
        "source_uuid",
    ]
    return await _execute_batch_insert_with_flags(
        session,
        "quantity_samples",
        columns,
        columns,
        rows,
        conflict_clause="(time, device_id, metric_name, owner_id)",
        update_set="""
            value = EXCLUDED.value,
            unit = EXCLUDED.unit,
            source_uuid = CASE
                WHEN EXCLUDED.source_uuid IS NULL
                     AND quantity_samples.value = EXCLUDED.value
                     AND quantity_samples.unit IS NOT DISTINCT FROM EXCLUDED.unit
                THEN quantity_samples.source_uuid
                ELSE EXCLUDED.source_uuid
            END
        """,
    )


def _count_heartbeat_series(samples: list) -> IngestWriteResult:
    """Heartbeat series have no v1 table: canonical_observations keeps them.

    Without this branch the catch-all writer rejects every series (no ``date``, no
    ``qty``) and the receipt reports stored data as rejected. Validate with the same
    rule the canonical normalizer applies and count, so the receipt tells the truth.
    """
    accepted = 0
    rejected = 0
    for sample in samples:
        problem = heartbeat_series_problem(sample) if isinstance(sample, dict) else "not_an_object"
        if problem is None:
            accepted += 1
        else:
            rejected += 1
            _bump_rejected(HEARTBEAT_SERIES_WIRE_METRIC, problem)
    return IngestWriteResult(accepted=accepted, rejected=rejected)


async def _ingest_ecg(
    session: AsyncSession,
    device_id: int,
    samples: list,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
) -> IngestWriteResult:
    """Persist ECG batches as average-HR quantity samples for now.

    Scope decision: capture only ``averageHeartRate`` + timestamp here;
    classification, samplingFrequency, and voltage-trace fields belong in
    a future dedicated ECG table.
    """
    # TODO(ISC-3): persist avgHR-less ECG events (AFib / inconclusive / poor
    # reading). Today an ECG with no averageHeartRate is dropped — those are
    # often the most clinically important readings. For now we at least count
    # them honestly as rejected instead of inflating an aggregate skip number.
    result = IngestWriteResult()
    rejected_count = 0
    rows: list[dict] = []
    for sample in samples:
        start = parse_ts(sample.get("start"))
        average_heart_rate = to_float(sample.get("averageHeartRate"))
        if start is None or average_heart_rate is None:
            rejected_count += 1
            _bump_rejected("ecg", "missing_start_or_average_hr")
            continue
        rows.append(
            {
                "time": start,
                "device_id": device_id,
                "metric_name": "ecg_average_heart_rate",
                "value": average_heart_rate,
                "unit": "bpm",
                "source_id": _sample_source(sample),
                "owner_id": str(owner_id),
                "source_uuid": _quantity_uuid(sample),
            }
        )

    dedup_count = 0
    if rows:
        rows, dedup_count = _dedupe_rows_for_upsert(
            rows, ["time", "device_id", "metric_name", "owner_id"], "ecg"
        )
        # PERFORMANCE-001: single multi-row VALUES for the whole batch.
        flags = await _upsert_quantity_rows(session, rows)
        for inserted_new in flags:
            result = result.with_insert_flag(inserted_new)

    return result.with_counts(rejected=rejected_count, deduped_in_batch=dedup_count)


async def _ingest_medication_dose_events(
    session: AsyncSession,
    device_id: int,
    samples: list,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
) -> IngestWriteResult:
    result = IngestWriteResult()
    rejected_count = 0
    allowed_statuses = {
        "taken",
        "skipped",
        "not_interacted",
        "snoozed",
        "notification_not_sent",
        "not_logged",
        "unknown",
    }
    rows: list[dict] = []
    for s in samples:
        t = parse_ts(s.get("date"))
        status = s.get("status") or s.get("medication_status")
        medication_metric = s.get("medication_metric") or s.get("metric")
        if (
            t is None
            or not isinstance(status, str)
            or status not in allowed_statuses
            or not isinstance(medication_metric, str)
            or not medication_metric
        ):
            rejected_count += 1
            _bump_rejected("medication_dose_event", "missing_or_invalid_time_status_or_metric")
            continue
        rows.append(
            {
                "time": t,
                "scheduled_time": parse_ts(s.get("scheduled_date")),
                "device_id": device_id,
                "medication_metric": medication_metric,
                "medication_name": s.get("medication_name", ""),
                "status": status,
                "scheduled_dose_quantity": to_float(s.get("scheduled_dose_quantity")),
                "dose_quantity": to_float(s.get("dose_quantity")),
                "unit": s.get("medication_unit") or s.get("unit", ""),
                "source_id": s.get("source", ""),
                "medication_concept_id": s.get("medication_concept_id", ""),
                "owner_id": str(owner_id),
            }
        )

    dedup_count = 0
    if rows:
        rows, dedup_count = _dedupe_rows_for_upsert(
            rows,
            ["time", "device_id", "medication_metric", "owner_id"],
            "medication_dose_event",
        )
        # PERFORMANCE-001: single multi-row VALUES for the whole batch.
        flags = await _execute_batch_insert_with_flags(
            session,
            "medication_dose_events",
            [
                "time",
                "scheduled_time",
                "device_id",
                "medication_metric",
                "medication_name",
                "status",
                "scheduled_dose_quantity",
                "dose_quantity",
                "unit",
                "source_id",
                "medication_concept_id",
                "owner_id",
            ],
            [
                "time",
                "scheduled_time",
                "device_id",
                "medication_metric",
                "medication_name",
                "status",
                "scheduled_dose_quantity",
                "dose_quantity",
                "unit",
                "source_id",
                "medication_concept_id",
                "owner_id",
            ],
            rows,
            conflict_clause="(time, device_id, medication_metric, owner_id)",
            update_set=(
                "scheduled_time = EXCLUDED.scheduled_time, "
                "medication_name = EXCLUDED.medication_name, "
                "status = EXCLUDED.status, "
                "scheduled_dose_quantity = EXCLUDED.scheduled_dose_quantity, "
                "dose_quantity = EXCLUDED.dose_quantity, "
                "unit = EXCLUDED.unit, "
                "source_id = EXCLUDED.source_id, "
                "medication_concept_id = EXCLUDED.medication_concept_id"
            ),
        )
        for inserted_new in flags:
            result = result.with_insert_flag(inserted_new)

    return result.with_counts(rejected=rejected_count, deduped_in_batch=dedup_count)


def _activity_summary_field(raw):
    """An activity summary field as stored, or None when it is unusable.

    Every summary field is a day total, so a negative or non-finite value is
    impossible. It becomes None and the COALESCE update keeps the stored
    value; the rest of the summary is kept, as a bad workout field is.
    A value that is not a number passes through unchanged, as it did before.
    """
    if isinstance(raw, bool) or raw is None:
        return raw
    try:
        numeric = float(raw)
    except (TypeError, ValueError):
        return raw
    except OverflowError:
        return None
    return raw if 0 <= numeric < float("inf") else None


async def _ingest_activity(
    session: AsyncSession,
    device_id: int,
    samples: list,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
) -> IngestWriteResult:
    result = IngestWriteResult()
    rejected_count = 0
    rows: list[dict] = []
    all_metric_cols: set[str] = set()
    for s in samples:
        d = day_total_date(s)
        if not d:
            rejected_count += 1
            _bump_rejected("activity_summaries", "missing_or_unparseable_date")
            continue

        row: dict = {"date": d, "device_id": device_id, "owner_id": str(owner_id)}
        for src_key, dst_col in ACTIVITY_FIELDS.items():
            if src_key in s:
                row[dst_col] = _activity_summary_field(s[src_key])
                all_metric_cols.add(dst_col)
        source_id = _sample_source(s)
        if source_id is not None:
            row["source_id"] = source_id
        rows.append(row)

    dedup_count = 0
    if rows:
        # Merge same-day rows column-wise: the update set is COALESCE-style, so
        # sequential upserts let later non-None values win per column.
        rows, dedup_count = _dedupe_rows_for_upsert(
            rows, ["date", "device_id", "owner_id"], "activity_summaries", merge_non_null=True
        )
        # PERFORMANCE-001: single multi-row VALUES for the whole batch.
        # Union of all metric columns across rows; pad missing with NULL so
        # every tuple has the same shape (required by the batch helper).
        fixed_cols = ["date", "device_id", "owner_id", "source_id"]
        metric_cols = sorted(all_metric_cols)
        cols = fixed_cols + metric_cols
        for row in rows:
            for col in metric_cols:
                row.setdefault(col, None)
        updates = ", ".join(
            f"{k} = COALESCE(EXCLUDED.{k}, daily_activity.{k})" for k in metric_cols + ["source_id"]
        )
        # Reorder dicts so columns are in the agreed order.
        ordered_rows = [{c: r.get(c) for c in cols} for r in rows]
        flags = await _execute_batch_insert_with_flags(
            session,
            "daily_activity",
            cols,  # sql_columns
            cols,  # bind_keys — keys already match column names
            ordered_rows,
            conflict_clause="(date, device_id, owner_id)",
            update_set=updates,
        )
        for inserted_new in flags:
            result = result.with_insert_flag(inserted_new)

    return result.with_counts(rejected=rejected_count, deduped_in_batch=dedup_count)


async def _ingest_cumulative_by_scope(
    session: AsyncSession,
    device_id: int,
    metric: str,
    samples: list[dict],
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
) -> IngestWriteResult:
    """Split a cumulative batch by aggregation scope before it hits storage.

    ``daily_activity`` holds ONE row per ``(date, device_id, owner_id)`` and its
    upsert is ``{column} = EXCLUDED.{column}`` — **last write wins, it does not
    sum**. Routing raw per-sample components there would leave
    ``active_calories`` equal to the last sample's few kcal and take the Grafana
    activity dashboard (``deploy/grafana/dashboards/activity.json``) down with it.

    So: all-source day totals project to ``daily_activity``; components go to
    ``quantity_samples``, which is keyed ``(time, device_id, metric_name,
    owner_id)`` and preserves every row.

    This also *aligns* the legacy projection with a verdict the canonical
    normalizer was already reaching. Android's raw Health Connect records
    (origin ``"Pixel 9"``) have always been written to
    ``canonical_observations`` as ``interval_component``, while this projection
    dumped them into ``daily_activity`` anyway — one row per day, last record
    wins. That divergence is the bug this closes, not a new policy.
    """
    day_totals: list[dict] = []
    components: list[dict] = []
    for sample in samples:
        scope = classify_wire_aggregation_scope(
            declared=sample.get("aggregation"),
            has_identity=first_present(sample, "uuid", "id", "source_record_uid") is not None,
            # Membership in DAILY_ACTIVITY_QUANTITY_FIELDS *is* the daily-total
            # assertion — that is what the table stores.
            metric_is_daily_total=True,
            origin_key=normalize_origin(_sample_source(sample)),
        )
        if scope is AggregationScope.OWNER_ALL_SOURCE_DAY_TOTAL:
            day_totals.append(sample)
        else:
            components.append(sample)

    result = IngestWriteResult()
    if day_totals:
        result = result.combine(
            await _ingest_daily_quantity(session, device_id, metric, day_totals, owner_id=owner_id)
        )
    if components:
        result = result.combine(
            await _ingest_generic(session, device_id, metric, components, owner_id=owner_id)
        )
    return result


async def _ingest_daily_quantity(
    session: AsyncSession,
    device_id: int,
    metric: str,
    samples: list,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
) -> IngestWriteResult:
    column, converter = DAILY_ACTIVITY_QUANTITY_FIELDS[metric]
    result = IngestWriteResult()
    rejected_count = 0
    rows: list[dict] = []
    for sample in samples:
        d = day_total_date(sample)
        value = converter(sample.get("qty"))
        if not d or value is None:
            rejected_count += 1
            _bump_rejected(metric, "missing_or_unparseable_date_or_qty")
            continue
        rows.append(
            {
                "date": d,
                "device_id": device_id,
                "owner_id": str(owner_id),
                "source_id": _sample_source(sample),
                column: value,
            }
        )

    dedup_count = 0
    if rows:
        # Merge same-day rows: value column always present (last wins), source_id
        # COALESCE-style (last non-None wins) — merge_non_null matches both.
        rows, dedup_count = _dedupe_rows_for_upsert(
            rows, ["date", "device_id", "owner_id"], metric, merge_non_null=True
        )
        # PERFORMANCE-001: single multi-row VALUES for the whole batch.
        flags = await _execute_batch_insert_with_flags(
            session,
            "daily_activity",
            ["date", "device_id", "owner_id", "source_id", column],  # sql_columns
            ["date", "device_id", "owner_id", "source_id", column],  # bind_keys
            rows,
            conflict_clause="(date, device_id, owner_id)",
            update_set=(
                f"{column} = EXCLUDED.{column}, "
                "source_id = COALESCE(EXCLUDED.source_id, daily_activity.source_id)"
            ),
        )
        for inserted_new in flags:
            result = result.with_insert_flag(inserted_new)

    return result.with_counts(rejected=rejected_count, deduped_in_batch=dedup_count)


def _workout_elevation_gain_m(sample: dict) -> float | None:
    """A workout's total elevation gain in metres, or None.

    ``elevationGain`` rides on a workouts sample only when the device recorded
    one (iPhone app 1.9.4 and later). A value that is not a finite number
    >= 0 is dropped and the workout is kept, as a bad ``distance`` is: one
    unusable field never fails the batch.
    """
    raw = first_present(sample, "elevation_gain_m", "elevationGain")
    if isinstance(raw, bool):
        return None
    value = to_float(raw)
    return value if value is not None and value >= 0 else None


async def _ingest_workouts(
    session: AsyncSession,
    device_id: int,
    samples: list,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
) -> IngestWriteResult:
    result = IngestWriteResult()
    rejected_count = 0
    rows: list[dict] = []
    for s in samples:
        start = parse_ts(first_present(s, "start_date", "startDate", "start", "date"))
        end = parse_ts(first_present(s, "end_date", "endDate", "end"))
        if not start or not end:
            rejected_count += 1
            _bump_rejected("workouts", "missing_or_unparseable_start_or_end")
            continue
        duration_ms = first_present(s, "duration_ms")
        if duration_ms is None:
            duration_seconds = to_float(first_present(s, "duration"))
            duration_ms = int(duration_seconds * 1000) if duration_seconds is not None else None
        else:
            duration_ms = to_int(duration_ms)
        rows.append(
            {
                "device_id": device_id,
                "sport_type": first_present(s, "sport_type", "sportType", "name") or "unknown",
                "start_time": start,
                "end_time": end,
                "duration_ms": duration_ms,
                "avg_hr": to_float(first_present(s, "avg_hr", "avgHeartRate")),
                "max_hr": to_float(first_present(s, "max_hr", "maxHeartRate")),
                "calories": to_float(first_present(s, "calories", "activeEnergy")),
                "distance_m": to_float(first_present(s, "distance_m", "distance")),
                "elevation_gain_m": _workout_elevation_gain_m(s),
                "source_id": _sample_source(s),
                "owner_id": str(owner_id),
            }
        )

    dedup_count = 0
    if rows:
        rows, dedup_count = _dedupe_rows_for_upsert(
            rows, ["device_id", "start_time", "owner_id"], "workouts"
        )
        # PERFORMANCE-001: single multi-row VALUES for the whole batch.
        flags = await _execute_batch_insert_with_flags(
            session,
            "workouts",
            [
                "device_id",
                "sport_type",
                "start_time",
                "end_time",
                "duration_ms",
                "avg_hr",
                "max_hr",
                "calories",
                "distance_m",
                "elevation_gain_m",
                "source_id",
                "owner_id",
            ],
            [
                "device_id",
                "sport_type",
                "start_time",
                "end_time",
                "duration_ms",
                "avg_hr",
                "max_hr",
                "calories",
                "distance_m",
                "elevation_gain_m",
                "source_id",
                "owner_id",
            ],
            rows,
            conflict_clause="(device_id, start_time, owner_id)",
            update_set=(
                "sport_type = EXCLUDED.sport_type, "
                "end_time = EXCLUDED.end_time, "
                "duration_ms = EXCLUDED.duration_ms, "
                "avg_hr = EXCLUDED.avg_hr, "
                "max_hr = EXCLUDED.max_hr, "
                "calories = EXCLUDED.calories, "
                "distance_m = EXCLUDED.distance_m, "
                # Older apps and other sources send no elevation gain; a
                # re-sent workout without one keeps the value already stored.
                "elevation_gain_m = COALESCE(EXCLUDED.elevation_gain_m, "
                "workouts.elevation_gain_m), "
                "source_id = COALESCE(EXCLUDED.source_id, workouts.source_id)"
            ),
        )
        for inserted_new in flags:
            result = result.with_insert_flag(inserted_new)

    return result.with_counts(rejected=rejected_count, deduped_in_batch=dedup_count)


# ──────────────────────────────────────────────────────────────────
#  Sleep — segment grouping + session/stage upserts
# ──────────────────────────────────────────────────────────────────


def sleep_stage_segments(samples: list[dict]) -> list[dict]:
    segments = []
    for sample in samples:
        start = parse_ts(first_present(sample, "start_date", "startDate", "start", "date"))
        end = parse_ts(first_present(sample, "end_date", "endDate", "end"))
        if not start or not end or end <= start:
            continue
        segments.append(
            {
                "start": start,
                "end": end,
                "stage": str(first_present(sample, "value", "stage") or "").strip().lower(),
                "source": _sample_source(sample),
            }
        )

    segments.sort(key=lambda segment: segment["start"])
    return segments


def sleep_session_rows(device_id: int, samples: list[dict]) -> list[dict]:
    """Aggregate HealthKit sleep stage samples into session rows."""
    segments = sleep_stage_segments(samples)
    if not segments:
        return []

    sessions = []
    gap_threshold = timedelta(hours=4)
    current = None

    for segment in segments:
        start = segment["start"]
        end = segment["end"]

        if current is None or start - current["last_end"] > gap_threshold:
            if current is not None:
                sessions.append(current)
            current = {
                "start": start,
                "end": end,
                "last_end": end,
                "deep_ms": 0,
                "rem_ms": 0,
                "light_ms": 0,
                "awake_ms": 0,
                "segments": [],
            }
        else:
            current["end"] = max(current["end"], end)
            current["last_end"] = max(current["last_end"], end)

        current["segments"].append(segment)

        bucket = None
        if segment["stage"] == "deep":
            bucket = "deep_ms"
        elif segment["stage"] == "rem":
            bucket = "rem_ms"
        elif segment["stage"] == "awake":
            bucket = "awake_ms"
        elif segment["stage"] in {"core", "light", "asleep", "asleep unspecified"}:
            bucket = "light_ms"

        if bucket:
            current[bucket] += duration_ms_between(start, end)

    if current is not None:
        sessions.append(current)

    rows = []
    for session in sessions:
        total_duration_ms = session["deep_ms"] + session["rem_ms"] + session["light_ms"]
        if total_duration_ms == 0 and session["awake_ms"] == 0:
            continue
        # Pick the first non-null source from the session's segments.
        # In practice all segments share a source (single watch logging
        # one night of sleep); this guards against mixed-source noise.
        source_id = next(
            (seg.get("source") for seg in session["segments"] if seg.get("source")),
            None,
        )
        # Identity-aware pass-through: Apple HealthKit sleep stages each
        # carry a HKSample.uuid. We propagate the first non-null stage uuid
        # to the session row so the new partial unique index on
        # sleep_sessions.source_uuid catches delete-and-reinsert revisions
        # for the whole session. Legacy / v1 clients leave this empty
        # and continue to use (device_id, start_time, owner_id) upserts.
        session_source_uuid = next(
            (seg.get("uuid") for seg in session["segments"] if seg.get("uuid")),
            None,
        )
        rows.append(
            {
                "device_id": device_id,
                "start": session["start"],
                "end": session["end"],
                "total": total_duration_ms,
                "deep": session["deep_ms"],
                "rem": session["rem_ms"],
                "light": session["light_ms"],
                "awake": session["awake_ms"],
                "rr": None,
                "source_id": source_id,
                "source_uuid": session_source_uuid,
                "segments": session["segments"],
            }
        )
    return rows


_SLEEP_ACTIVE_SLOT_INDEX = "uq_sleep_sessions_device_start"


async def _reconcile_sleep_session_slot(session: AsyncSession, row: dict) -> None:
    """Free the night's active ``(device_id, start_time, owner_id)`` slot for a uuid row.

    The uuid upsert only arbitrates on ``(owner_id, source_uuid)``. A night
    already stored in the same slot under no uuid (written before uuids) or
    under another first-stage uuid (HealthKit reshuffled the night) would make
    the INSERT hit the active-slot index instead: a deterministic 422 that
    rejects the whole batch. So, after locking the slot and the incoming
    identity: a legacy row adopts the incoming uuid, and a row under another
    uuid is a revision and is marked ``superseded``. A uuid that already has a
    row never retires anything (an outbox replay of an old revision must not
    retire the newer night), and its upsert never moves the row's slot.
    """
    params = {
        "owner_id": row["owner_id"],
        "device_id": row["device_id"],
        "start": row["start"],
        "source_uuid": row["source_uuid"],
    }
    unknown_identity = """
        NOT EXISTS (
            SELECT 1 FROM sleep_sessions AS known
             WHERE known.owner_id = CAST(:owner_id AS UUID)
               AND known.source_uuid = CAST(:source_uuid AS UUID)
        )"""
    in_slot = """
        owner_id = CAST(:owner_id AS UUID)
        AND device_id = :device_id
        AND start_time = :start
        AND status = 'active'"""
    await session.execute(
        text("""
            SELECT id FROM sleep_sessions
             WHERE owner_id = CAST(:owner_id AS UUID)
               AND (source_uuid = CAST(:source_uuid AS UUID)
                    OR (device_id = :device_id AND start_time = :start AND status = 'active'))
             ORDER BY id
             FOR UPDATE
        """),
        params,
    )
    await session.execute(
        text(f"""
            UPDATE sleep_sessions SET source_uuid = CAST(:source_uuid AS UUID)
             WHERE {in_slot} AND source_uuid IS NULL AND {unknown_identity}
        """),
        params,
    )
    await session.execute(
        text(f"""
            UPDATE sleep_sessions SET status = 'superseded'
             WHERE {in_slot}
               AND source_uuid IS NOT NULL
               AND source_uuid <> CAST(:source_uuid AS UUID)
               AND {unknown_identity}
        """),
        params,
    )


async def _upsert_sleep_session(session: AsyncSession, row: dict) -> int:
    row.setdefault("owner_id", str(DEFAULT_OWNER_ID))
    row.setdefault("source_id", None)
    # Identity-aware two-arm upsert: when a session_source_uuid was lifted
    # from the underlying stages we conflict on (owner_id, source_uuid) so
    # delete-and-reinsert revisions hit the partial unique index instead of
    # landing two session rows for one night; when no uuid is present we
    # keep the legacy (device_id, start_time, owner_id) conflict path so
    # shipped clients behave exactly as before (Plan 2026-09-03).
    # Note: sleep_stage_segments does not carry stage uuids today, so rows
    # built by sleep_session_rows always take the legacy arm.
    if row.get("source_uuid"):
        last_conflict = None
        for _ in range(3):
            savepoint = await session.begin_nested()
            try:
                await _reconcile_sleep_session_slot(session, row)
                result = await session.execute(
                    text("""
                        INSERT INTO sleep_sessions (device_id, start_time, end_time,
                            total_duration_ms, deep_ms, rem_ms, light_ms, awake_ms,
                            respiratory_rate, owner_id, source_id, source_uuid)
                        VALUES (:device_id, :start, :end, :total, :deep, :rem, :light, :awake,
                            :rr, :owner_id, :source_id, :source_uuid)
                        ON CONFLICT (owner_id, source_uuid) WHERE source_uuid IS NOT NULL
                        DO UPDATE SET
                            end_time = EXCLUDED.end_time,
                            total_duration_ms = EXCLUDED.total_duration_ms,
                            deep_ms = EXCLUDED.deep_ms,
                            rem_ms = EXCLUDED.rem_ms,
                            light_ms = EXCLUDED.light_ms,
                            awake_ms = EXCLUDED.awake_ms,
                            respiratory_rate = EXCLUDED.respiratory_rate,
                            source_id = COALESCE(EXCLUDED.source_id, sleep_sessions.source_id)
                        RETURNING id
                    """),
                    row,
                )
                session_id = result.scalar()
            except IntegrityError as exc:
                await savepoint.rollback()
                # A concurrent writer filled the empty slot first: retry with a
                # fresh snapshot. Any other violation is the caller's to judge.
                if _violated_unique_constraint(exc) != _SLEEP_ACTIVE_SLOT_INDEX:
                    raise
                last_conflict = exc
            except BaseException:
                await savepoint.rollback()
                raise
            else:
                await savepoint.commit()
                return session_id
        raise RetryableMeasurementConflict(
            "Concurrent sleep_sessions revisions exceeded the retry budget; retry this batch"
        ) from last_conflict
    result = await session.execute(
        text("""
            INSERT INTO sleep_sessions (device_id, start_time, end_time, total_duration_ms,
                deep_ms, rem_ms, light_ms, awake_ms, respiratory_rate, owner_id, source_id)
            VALUES (:device_id, :start, :end, :total, :deep, :rem, :light, :awake, :rr,
                :owner_id, :source_id)
            ON CONFLICT (device_id, start_time, owner_id) WHERE status = 'active' DO UPDATE SET
                end_time = EXCLUDED.end_time,
                total_duration_ms = EXCLUDED.total_duration_ms,
                deep_ms = EXCLUDED.deep_ms,
                rem_ms = EXCLUDED.rem_ms,
                light_ms = EXCLUDED.light_ms,
                awake_ms = EXCLUDED.awake_ms,
                respiratory_rate = EXCLUDED.respiratory_rate,
                source_id = COALESCE(EXCLUDED.source_id, sleep_sessions.source_id)
            RETURNING id
        """),
        row,
    )
    return result.scalar()


async def _upsert_sleep_stages(
    session: AsyncSession,
    device_id: int,
    session_id: int | None,
    segments: list[dict],
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
) -> None:
    # PERFORMANCE-001: gather rows, then one multi-row INSERT.
    rows: list[dict] = []
    for segment in segments:
        duration_ms = duration_ms_between(segment["start"], segment["end"])
        if duration_ms <= 0:
            continue
        rows.append(
            {
                "time": segment["start"],
                "device_id": device_id,
                "session_id": session_id,
                "stage": segment["stage"],
                "duration_ms": duration_ms,
                "owner_id": str(owner_id),
            }
        )
    if not rows:
        return
    rows, _ = _dedupe_rows_for_upsert(
        rows, ["time", "device_id", "stage", "owner_id"], "sleep_stages"
    )
    # PERFORMANCE-001: one multi-row INSERT for the whole sleep session's stages
    # instead of one execute() per stage row. No RETURNING needed here — we
    # only care that the writes happened; the caller counts via rowcount.
    await _execute_batch_insert_with_flags(
        session,
        "sleep_stages",
        ["time", "device_id", "session_id", "stage", "duration_ms", "owner_id"],
        ["time", "device_id", "session_id", "stage", "duration_ms", "owner_id"],
        rows,
        conflict_clause="(time, device_id, stage, owner_id)",
        update_set="session_id = EXCLUDED.session_id, duration_ms = EXCLUDED.duration_ms",
    )


async def ingest_sleep(
    session: AsyncSession,
    device_id: int,
    samples: list,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
) -> IngestWriteResult:
    # Aggregating path: many raw stage samples roll up into M sessions. Every
    # stage row is preserved in sleep_stages, so the N-stages -> M-sessions
    # difference is AGGREGATION, not rejection. accepted = sessions, rejected = 0.
    # (Deriving rejected as received-accepted here is what reported ~95% of a
    # healthy sleep sync as "rejected".)
    if any("startDate" in sample or "value" in sample for sample in samples):
        rows = sleep_session_rows(device_id, samples)
        count = 0
        for row in rows:
            segments = row.pop("segments", [])
            row["owner_id"] = str(owner_id)
            session_id = await _upsert_sleep_session(session, row)
            await _upsert_sleep_stages(session, device_id, session_id, segments, owner_id=owner_id)
            count += 1
        return IngestWriteResult(accepted=count)

    count = 0
    rejected_count = 0
    for s in samples:
        start = parse_ts(first_present(s, "start_date", "startDate", "date"))
        end = parse_ts(first_present(s, "end_date", "endDate"))
        if not start or not end:
            rejected_count += 1
            _bump_rejected("sleep_analysis", "missing_or_unparseable_start_or_end")
            continue
        await _upsert_sleep_session(
            session,
            {
                "device_id": device_id,
                "start": start,
                "end": end,
                "total": to_int(s.get("total_duration_ms")),
                "deep": to_int(s.get("deep_ms")),
                "rem": to_int(s.get("rem_ms")),
                "light": to_int(s.get("light_ms") or s.get("core_ms")),
                "awake": to_int(s.get("awake_ms")),
                "rr": to_float(s.get("respiratory_rate")),
                "owner_id": str(owner_id),
            },
        )
        count += 1
    return IngestWriteResult(accepted=count, rejected=rejected_count)


# ──────────────────────────────────────────────────────────────────
#  Identity-aware deletions (Slice 2 of 2026-09-03 plan)
# ──────────────────────────────────────────────────────────────────
#
# Apple HealthKit revises RHR and reshuffles sleep via
# delete-and-reinsert. The v1 ingest path's (time, device_id, owner_id)
# conflict clause silently landed two values for the day when that
# happened; migration 025 added a partial unique index on
# source_uuid plus a status='active'|'superseded' column to catch the
# revision properly. These helpers are the storage-zone surface for
# "mark rows superseded by HKSample.uuid". They are intentionally narrow
# (UUIDs only, no fuzzy matching) so the v2 route can call them safely
# with operator-vetted uuid lists.


# Tables that carry source_uuid after migration 025. Kept narrow: each
# entry must (a) have a source_uuid column and (b) accept status
# 'active'|'superseded'. Adding a table here requires a matching
# migration; do not append without one.
SOURCE_UUID_TABLES: tuple[str, ...] = (
    "heart_rate",
    "hrv",
    "blood_oxygen",
    "body_temperature",
    "sleep_sessions",
)


async def mark_canonical_observations_superseded(
    session: AsyncSession,
    *,
    owner_id: UUID,
    uuids: list[str],
) -> int:
    """Mark canonical rows ``superseded`` for the given HKSample UUIDs.

    Uses ``source_record_uid`` — the canonical layer's per-sample identity
    populated from ``sample['uuid']`` by the v2 normalizer (see
    ``packages/py/normalization/apple.py`` line 273). Idempotent: re-applying
    a deletion once ``status='superseded'`` is a no-op. The id is stored as the
    phone sent it, so the deletion is looked up in capitals and small letters.
    """
    if not uuids:
        return 0
    return await _supersede_deleted_samples(
        session,
        "canonical_observations",
        "source_record_uid",
        "interval_start",
        owner_id=owner_id,
        uuids=sorted({form for uid in uuids for form in (uid, uid.lower(), uid.upper())}),
    )


async def _supersede_deleted_samples(
    session: AsyncSession,
    table: str,
    uuid_column: str,
    time_column: str,
    *,
    owner_id: UUID,
    uuids: list[str],
) -> int:
    """Retire the active rows of these samples, whose times nobody told us."""
    deleted = f"""
        existing.owner_id = :owner_id
        AND existing.status = 'active'
        AND existing.{uuid_column} = ANY(:uuids)
    """
    params = {"owner_id": str(owner_id), "uuids": uuids}
    parts = [table]
    if table != "sleep_sessions":  # one plain table, without weekly parts
        parts = await parts_holding(
            session,
            table,
            deleted,
            params,
            await whole_history(session, table),
            time_column=time_column,
        )
    changed = 0
    for part in parts:
        result = await session.execute(
            text(f"UPDATE {part} AS existing SET status = 'superseded' WHERE {deleted}"), params
        )
        changed += result.rowcount or 0
    return changed


async def mark_v1_dedicated_superseded(
    session: AsyncSession,
    *,
    owner_id: UUID,
    uuids: list[str],
    tables: tuple[str, ...] = SOURCE_UUID_TABLES,
) -> dict[str, int]:
    """Mark v1 dedicated table rows ``superseded`` for the given UUIDs.

    Returns a per-table count of rows updated. Each table has the
    partial unique index ``uq_<table>_source_uuid`` from migration 025, so
    the UPDATE shape is identical across the five tables. Idempotent.
    The caller passes a ``tables`` tuple to keep this function testable
    against a subset of tables; production callers use ``SOURCE_UUID_TABLES``.
    """
    counts: dict[str, int] = {}
    if not uuids:
        return counts
    for table in tables:
        counts[table] = await _supersede_deleted_samples(
            session, table, "source_uuid", "time", owner_id=owner_id, uuids=uuids
        )
    return counts


_REMOVE_DELETED_QUANTITIES = text("""
    SELECT remove_deleted_quantity_samples(
        CAST(:owner_id AS uuid), :wire_metric, :metric_name, CAST(:metric_id AS text), :uuids
    )
""")


def _quantity_projection_metric(metric: str) -> str | None:
    """The name a wire metric has in ``quantity_samples``; None when it has its own table."""
    if metric in DEDICATED_TABLES or metric in {
        "activity_summaries",
        "sleep_analysis",
        "medication_dose_event",
        "workouts",
        HEARTBEAT_SERIES_WIRE_METRIC,
    }:
        return None
    return "ecg_average_heart_rate" if metric == "ecg" else metric


async def lock_quantity_projection_writer(
    session: AsyncSession, *, owner_id: UUID, metric: str, from_android: bool = False
) -> None:
    """One upload at a time per person for the metrics in ``quantity_samples``.

    A deletion and a re-add of the same sample can arrive together; each would
    otherwise decide on what the other has not written yet. Take it before
    anything else is written. The lock shared with Health Auto Export comes
    second, always in this order, so that two uploads never wait for each other.

    An upload from Android takes it for every metric: it also corrects older rows.
    """
    if _quantity_projection_metric(metric) is None and not from_android:
        return
    from storage.timescale.health_auto_export import lock_owner

    await session.execute(
        text("SELECT pg_advisory_xact_lock(753267, hashtext(CAST(:owner_id AS text)))"),
        {"owner_id": str(owner_id)},
    )
    await lock_owner(session, owner_id, shared=True)


async def delete_quantity_projections(
    session: AsyncSession,
    *,
    owner_id: UUID,
    metric: str,
    uuids: list[str],
) -> None:
    """Take samples deleted in Apple Health out of ``quantity_samples``.

    A reading that the deleted one had covered, and that is still there, comes
    back in its place. Call it before the batch's own samples are written.
    """
    metric_name = _quantity_projection_metric(metric)
    if not uuids or metric_name is None:
        return
    canonical = apple_wire_metric(metric)
    deleted = {
        "owner_id": str(owner_id),
        "wire_metric": metric,
        "metric_name": metric_name,
        "metric_id": canonical.id if canonical else None,
        "uuids": sorted({value.lower() for value in uuids}),
    }
    with searches:
        await session.execute(_REMOVE_DELETED_QUANTITIES, deleted)


# Historical private alias preserved for the dispatch table in this
# module + any external callers that reach in via attribute access.
_ingest_sleep = ingest_sleep


def _quantity_sample_from_observation(obs: Observation) -> dict | None:
    """Convert a canonical quantity observation to the v1 writer shape.

    This is intentionally narrow. Non-quantity canonical records
    (sleep stages, workouts, events) are projection gaps today, so the
    plugin can fall back to the existing raw-sample writers that still
    own those shapes.
    """

    value = getattr(obs, "value", None)
    if getattr(value, "type", None) != "quantity":
        return None

    qty = getattr(value, "canonical_value", None)
    if qty is None:
        qty = getattr(value, "value", None)
    if qty is None:
        return None

    unit = getattr(value, "canonical_unit", None) or getattr(value, "unit", None) or ""
    provenance = getattr(obs, "provenance", None)
    source = getattr(provenance, "source_plugin_id", None)
    if not source:
        source_id = getattr(obs, "source_id", None)
        source = str(source_id) if source_id else None

    # Plan 2026-09-03 (Slice 4): carry the canonical observation's
    # source_record_uid onto the projected row as the v1 writer's ``uuid``
    # key. _ingest_dedicated's identity arm reads it and stamps
    # source_uuid, so canonical-derived rows are supersedeable by
    # mark_v1_dedicated_superseded exactly like rows written straight
    # from the wire. Without this the projection path silently dropped
    # the identity and deletions could only supersede canonical rows.
    row = {
        "date": obs.interval_start.isoformat(),
        "qty": qty,
        "unit": unit,
        "source": source,
    }
    source_record_uid = getattr(obs, "source_record_uid", None)
    if source_record_uid:
        row["uuid"] = source_record_uid
    # Re-declare the aggregation scope the normalizer already resolved. This path
    # rebuilds the sample from canonical truth, so ``source`` is the plugin id by
    # now ("apple-health-healthsave") and the legacy "HealthKit Statistics" origin
    # sniff cannot fire. Without this the projection would misfile every day total
    # as a component and ``daily_activity`` would stop being populated at all.
    wire_aggregation = WIRE_AGGREGATION_BY_SCOPE.get(getattr(obs, "aggregation_scope", None))
    if wire_aggregation:
        row["aggregation"] = wire_aggregation
    local_date = getattr(provenance, "local_date", None)
    if local_date is not None:
        row["localDate"] = local_date.isoformat()
    return row


class TimescaleMeasurementProjectionRepository:
    """Project canonical observations into the v1 Timescale metric tables."""

    async def project_observations(
        self,
        session: AsyncSession,
        device_id: int | str,
        metric: str,
        observations: Iterable[Observation],
        owner_id: UUID = DEFAULT_OWNER_ID,
    ) -> IngestWriteResult:
        # A summary bundles several named fields, including stand hours that
        # have no canonical quantity mapping. Generic qty samples erase those
        # fields before _ingest_activity sees them, so let the plugin use the
        # field-aware raw summary writer, as it does for other composite shapes.
        if metric == "activity_summaries":
            return IngestWriteResult()

        samples = []
        for obs in observations:
            sample = _quantity_sample_from_observation(obs)
            if sample is not None:
                samples.append(sample)

        if not samples:
            return IngestWriteResult()

        return await _ingest_metric(session, int(device_id), metric, samples, owner_id=owner_id)


# ──────────────────────────────────────────────────────────────────
#  Phase-5C MeasurementRepository class skeleton kept as a name —
#  Phase 5F may attach methods (insert_heart_rate, insert_workout,
#  fetch_series). Today the class is empty; the SQL above is the
#  shipped surface and module-level functions are how callers reach
#  it.
# ──────────────────────────────────────────────────────────────────


class TimescaleMeasurementRepository:
    """Skeleton for the eventual Protocol-style class. Today the
    public surface is the module-level functions above; future phases
    may bind them as methods if injection is wanted."""


default_repository = TimescaleMeasurementRepository()
default_projection_repository = TimescaleMeasurementProjectionRepository()
