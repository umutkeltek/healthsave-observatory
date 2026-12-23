"""Bring one metric's deletions in line with what the phone sent, and in what order.

The metric back-fill (``scripts.backfill_metric``) ends with this. A sample can be
deleted in Apple Health and come back later under the same uuid, so the later of
the two decides. Versions before 1.9.2 replayed the deletion last every time and
switched such a reading off; one run puts it back.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from normalization.parsers import sample_device_name
from sqlalchemy import text

from storage.timescale import measurements
from storage.timescale.health_auto_export import healthsave_wrote, lock_owner
from storage.timescale.ingest import fetch_raw_metric_payloads

if TYPE_CHECKING:
    from collections.abc import Callable
    from uuid import UUID

    from contracts.observation import Observation
    from sqlalchemy.ext.asyncio import AsyncSession

_DELETIONS = """
    WITH upload_owner AS MATERIALIZED (
        SELECT DISTINCT ON (raw_log_id) raw_log_id, owner_id
          FROM healthsave_sync_receipts
         WHERE raw_log_id IS NOT NULL AND owner_id IS NOT NULL
         ORDER BY raw_log_id, id
    )
    SELECT lower(item.value->>'uuid') AS uuid, max(raw.id) AS raw_id
      FROM raw_ingestion_log AS raw
      LEFT JOIN upload_owner ON upload_owner.raw_log_id = raw.id
     CROSS JOIN LATERAL jsonb_array_elements(
           CASE WHEN jsonb_typeof(raw.raw_payload->'deletions') = 'array'
                THEN raw.raw_payload->'deletions' ELSE '[]'::jsonb END
           ) AS item(value)
     WHERE raw.source_type = 'healthsave'
       AND item.value->>'uuid' IS NOT NULL
"""

_KNOWN_DELETIONS = text(
    f"""{_DELETIONS}
       AND raw.raw_payload->>'metric' = :wire_metric
       AND COALESCE(upload_owner.owner_id, CAST(:fallback_owner_id AS uuid)) = :owner_id
     GROUP BY 1
    """
)

# A deletion sent under another metric, or one nobody can be named for, is no
# reason to switch a reading off here. It is one not to switch it back on.
_ANY_LATER_DELETION = text(
    f"""{_DELETIONS}
       AND raw.id >= :first_raw_id
       AND COALESCE(upload_owner.owner_id, :owner_id) = :owner_id
       AND lower(item.value->>'uuid') = ANY(:uuids)
     GROUP BY 1
    """
)

# Only a reading the phone is known to have deleted is looked at. One that is off
# while its deletion is no longer in the raw log stays off.
_WRONG = text(
    """
    SELECT c.id, c.interval_start, deletion.uuid, ref.raw_id, c.status = 'superseded' AS back_on
      FROM unnest(CAST(:uuids AS text[]), CAST(:raw_ids AS bigint[])) AS deletion(uuid, raw_id)
      JOIN canonical_observations AS c ON lower(c.source_record_uid) = deletion.uuid
     CROSS JOIN LATERAL (
           SELECT CASE WHEN pg_input_is_valid(c.provenance->>'raw_payload_ref', 'bigint')
                       THEN (c.provenance->>'raw_payload_ref')::bigint END AS raw_id
           ) AS ref
     WHERE c.owner_id = :owner_id
       AND c.metric_id = :metric_id
       AND c.normalizer_id = 'apple_health'
       AND ((c.status = 'active' AND deletion.raw_id >= ref.raw_id)
            OR (c.status = 'superseded' AND deletion.raw_id < ref.raw_id))
    """
)

_SWITCH = text(
    """
    UPDATE canonical_observations AS c
       SET status = CASE WHEN c.status = 'active' THEN 'superseded' ELSE 'active' END
      FROM unnest(CAST(:ids AS uuid[]), CAST(:times AS timestamptz[])) AS wrong(id, interval_start)
     WHERE c.id = wrong.id AND c.interval_start = wrong.interval_start
    """
)

_DELETED = text(
    """
    SELECT DISTINCT lower(source_record_uid)
      FROM canonical_observations
     WHERE owner_id = :owner_id
       AND metric_id = :metric_id
       AND normalizer_id = 'apple_health'
       AND status = 'superseded'
       AND source_record_uid IS NOT NULL
    """
)

# The older table holds one value per time and device: the one sent last. The
# rivals are the other readings of that time, from the same upload or a later one.
_WITHOUT_VALUE = text(
    """
    WITH reading AS MATERIALIZED (
        SELECT lower(c.source_record_uid) AS uuid, c.interval_start, c.stream_id,
               CASE WHEN pg_input_is_valid(c.provenance->>'raw_payload_ref', 'bigint')
                    THEN (c.provenance->>'raw_payload_ref')::bigint END AS raw_id
          FROM canonical_observations AS c
         WHERE c.owner_id = :owner_id
           AND c.metric_id = :metric_id
           AND c.normalizer_id = 'apple_health'
           AND c.status = 'active'
           AND c.source_record_uid IS NOT NULL
    )
    SELECT reading.uuid, reading.raw_id, array_remove(array_agg(rival.uuid), NULL) AS rivals
      FROM reading
      LEFT JOIN reading AS rival
        ON rival.interval_start = reading.interval_start
       AND rival.raw_id = reading.raw_id
       AND rival.stream_id IS NOT DISTINCT FROM reading.stream_id
       AND rival.uuid <> reading.uuid
     WHERE reading.uuid = ANY(:uuids)
       AND reading.raw_id IS NOT NULL
       AND NOT EXISTS (
           SELECT 1 FROM quantity_samples AS q
            WHERE q.owner_id = :owner_id AND q.metric_name = :stored_metric
              AND q.time = reading.interval_start AND q.source_uuid = reading.uuid)
       AND NOT EXISTS (
           SELECT 1 FROM reading AS later
            WHERE later.interval_start = reading.interval_start
              AND later.stream_id IS NOT DISTINCT FROM reading.stream_id
              AND later.raw_id > reading.raw_id)
     GROUP BY reading.uuid, reading.raw_id, reading.interval_start
    """
)


@dataclass(frozen=True)
class SettledDeletions:
    switched_off: int = 0
    switched_on: int = 0


async def lock_metric_writer(session: AsyncSession, *, owner_id: UUID, wire_metric: str) -> None:
    """The locks an upload takes, in the same order."""
    await measurements.lock_quantity_projection_writer(
        session, owner_id=owner_id, metric=wire_metric
    )
    await lock_owner(session, owner_id, shared=True)


async def settle_metric_deletions(
    session: AsyncSession,
    *,
    owner_id: UUID,
    fallback_owner_id: UUID | None,
    wire_metric: str,
    metric_id: str,
    observe: Callable[[int, dict], list[Observation]],
) -> SettledDeletions:
    """Set each deleted reading on or off, and ``quantity_samples`` with it.

    A reading that came back after its deletion also gets a value there that is
    missing, whoever switched it on.

    ``observe`` turns a stored upload into this metric's readings. Hold
    ``lock_metric_writer`` for the owner. A second run changes nothing.
    """
    who = {"owner_id": str(owner_id), "metric_id": metric_id}
    deletions = {
        row.uuid: row.raw_id
        for row in await session.execute(
            _KNOWN_DELETIONS,
            {
                "owner_id": str(owner_id),
                "wire_metric": wire_metric,
                "fallback_owner_id": str(fallback_owner_id) if fallback_owner_id else None,
            },
        )
    }
    wrong = (
        await session.execute(
            _WRONG, {**who, "uuids": list(deletions), "raw_ids": list(deletions.values())}
        )
    ).all()
    back_on = [row for row in wrong if row.back_on]
    if back_on:
        later = {
            row.uuid: row.raw_id
            for row in await session.execute(
                _ANY_LATER_DELETION,
                {
                    "owner_id": str(owner_id),
                    "uuids": list({row.uuid for row in back_on}),
                    "first_raw_id": min(row.raw_id for row in back_on),
                },
            )
        }
        back_on = [row for row in back_on if later.get(row.uuid, 0) < row.raw_id]
    off = [row for row in wrong if not row.back_on]
    if off or back_on:
        await session.execute(
            _SWITCH,
            {
                "ids": [str(row.id) for row in [*off, *back_on]],
                "times": [row.interval_start for row in [*off, *back_on]],
            },
        )
    deleted = list((await session.execute(_DELETED, who)).scalars())
    await measurements.delete_quantity_projections(
        session, owner_id=owner_id, metric=wire_metric, uuids=deleted
    )

    came_back: dict[int, set[str]] = defaultdict(set)
    for row in back_on:
        came_back[row.raw_id].add(row.uuid)
    without_value: dict[int, dict[str, list[str]]] = defaultdict(dict)
    stored_metric = measurements._quantity_projection_metric(wire_metric)
    if stored_metric is not None:
        for row in await session.execute(
            _WITHOUT_VALUE,
            {**who, "stored_metric": stored_metric, "uuids": list({*deletions, *deleted})},
        ):
            without_value[row.raw_id][row.uuid] = row.rivals
    for raw_id in sorted({*came_back, *without_value}):
        ((_, payload, _),) = await fetch_raw_metric_payloads(
            session, wire_metric=wire_metric, after_id=raw_id - 1, limit=1
        )
        readings = {
            str(reading.source_record_uid or "").lower(): reading
            for reading in observe(raw_id, payload)
        }
        await healthsave_wrote(
            session, [readings[uuid] for uuid in came_back[raw_id] if uuid in readings]
        )
        place, device_names = {}, {}
        for position, sample in enumerate(payload.get("samples") or []):
            if isinstance(sample, dict):
                uuid = str(sample.get("uuid") or "").lower()
                place[uuid], device_names[uuid] = position, sample_device_name(sample)
        by_device: dict[str, list[Observation]] = defaultdict(list)
        for uuid, rivals in without_value[raw_id].items():
            sent_last = all(place.get(rival, -1) < place.get(uuid, -1) for rival in rivals)
            if uuid in readings and sent_last:
                by_device[device_names[uuid]].append(readings[uuid])
        for device_name, shown in by_device.items():
            device_id = await measurements._get_or_create_device(session, device_name)
            await measurements.default_projection_repository.project_observations(
                session, device_id, wire_metric, shown, owner_id
            )
    return SettledDeletions(switched_off=len(off), switched_on=len(back_on))
