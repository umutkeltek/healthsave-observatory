"""Settle the uploads from Android that came before the server could.

Up to 1.9.6 a corrected record left its older values standing: 5,000 steps that became
5,200 counted as 10,200. The uploads are all kept in ``raw_ingestion_log``. So the server
goes through them once, oldest first, and does what ``phone_records`` does for a new one.

This runs in the background when the server starts, one upload per transaction, and goes
on where it stopped. Uploads that an older version of the server took after a way back
are found too, at the next start of this one.

An upload also shows which readings its records held before another phone or app sent the
same ones (``_note_same_again``). An older version did not write that down. So after one has
run, this one begins at the first upload again (``_since_an_older_version``).

``phone_record_changes`` keeps every row that changes, before and after.
``undo_phone_record_changes()`` puts them back.
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from contracts._base import DEFAULT_OWNER_ID, DEFAULT_WORKSPACE_ID, Provenance
from contracts.observation import Observation
from normalization.apple import ANDROID_PLATFORM, normalize_apple_batch
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from storage.timescale.health_auto_export import HEALTHSAVE_SOURCE_ID
from storage.timescale.history import (
    Span,
    in_background,
    parts_holding,
    rows_by_span,
    spans_of,
    step_aside,
)
from storage.timescale.measurements import lock_quantity_projection_writer
from storage.timescale.phone_deletions import show_what_is_left
from storage.timescale.phone_names import learn_names, own_names
from storage.timescale.phone_records import (
    SLEEP,
    UPLOADS_LOCK,
    Copies,
    OlderRows,
    devices_by_stream,
    remember_phone_owner,
    settle_upload,
)
from storage.timescale.phone_same import (
    NEVER_THE_SAME,
    WORKOUTS,
    Held,
    held_by,
    phone_and_record,
    remember,
)
from storage.timescale.phone_shared import (
    Place,
    Stored,
    hand_over,
    record_and_part,
    sender_of,
    stored_under,
)

log = logging.getLogger(__name__)

_UPLOADS_AT_ONCE = 1000
_TRY_AGAIN_AFTER_SECONDS = 30.0
_TRIES = 5
_STEP_ASIDE_SECONDS = 10.0

_WAITING = text(
    """
    SELECT raw.id
      FROM raw_ingestion_log AS raw
     WHERE raw.id > :after AND raw.id <= :upto
       AND raw.source_type = 'healthsave' AND raw.processed
       AND raw.raw_payload->>'client_platform' = :platform
       AND NOT EXISTS (SELECT 1 FROM phone_uploads_settled AS done WHERE done.raw_id = raw.id)
     ORDER BY raw.id
    """
)

_NEXT_WINDOW = text(
    """
    SELECT max(id) FROM (
        SELECT id FROM raw_ingestion_log WHERE id > :after AND id <= :upto
         ORDER BY id LIMIT :many
    ) AS window_ids
    """
)

_OWNER = text(
    """
    SELECT owner_id FROM healthsave_sync_receipts
     WHERE raw_log_id = :raw_id AND owner_id IS NOT NULL ORDER BY id LIMIT 1
    """
)

_FROM_UPLOAD = """
    existing.owner_id = CAST(:owner_id AS uuid)
    AND existing.workspace_id = CAST(:workspace_id AS uuid)
    AND existing.normalizer_id = 'apple_health'
    AND existing.provenance->>'raw_payload_ref' = :raw_ref
"""
_THESE_VALUES = f"{_FROM_UPLOAD} AND existing.dedup_key = ANY(CAST(:keys AS text[]))"

_WORKOUT_KEYS = text(
    f"""
    SELECT existing.value_json->'summary'->>'provider_object_id', existing.interval_start,
           existing.interval_end, existing.dedup_key
      FROM canonical_observations AS existing
     WHERE {_FROM_UPLOAD} AND existing.metric_id = :metric_id
       AND existing.interval_start BETWEEN :span_start AND :span_end
    """
)


class _AnotherProcess(Exception):
    """Another server process has moved on in the same list: leave it to that one."""


@dataclass(slots=True)
class Settled:
    uploads: int = 0
    skipped: int = 0


async def settle_older_uploads(session_factory: Callable[[], Any]) -> Settled:
    """Settle every upload that waits. Safe to run at each start, and to stop at any time."""
    in_background.set(True)
    settled = Settled()
    try:
        await open_list(session_factory)
        while True:
            async with session_factory() as session:
                place, upto = await _list_end(session)
                await session.commit()
            if upto is None:
                break
            await _settle_until(session_factory, place, upto, settled)
    except _AnotherProcess:
        log.info("another server process settles the older uploads from Android")
    if settled.uploads or settled.skipped:
        log.info(
            "older uploads from Android: %d settled, %d left as they are",
            settled.uploads,
            settled.skipped,
        )
    return settled


async def open_list(session_factory: Callable[[], Any]) -> None:
    """From here on no live upload settles anything, until the list is worked off.

    Call it before the server takes uploads: an older version may have run since the last
    start, and it did not note the names that an iPhone uses.
    """
    async with session_factory() as session:
        await session.execute(text(f"SELECT pg_advisory_xact_lock({UPLOADS_LOCK})"))
        if await _since_an_older_version(session):
            await _begin_again(session)
        await session.execute(
            text("UPDATE phone_record_progress SET caught_up = FALSE, same_done = FALSE")
        )
        await session.commit()


async def _since_an_older_version(session: AsyncSession) -> bool:
    """Whether a version that does not know ``phone_same_readings`` has worked here.

    1.9.7 leaves the columns of this version as they are when it settles something. An even
    older one settles nothing: it leaves uploads without a mark behind the end of the list.
    """
    seen = await session.execute(
        text(
            """
            SELECT settled_until <> same_until
                OR EXISTS (SELECT 1 FROM phone_uploads_settled WHERE NOT same_noted)
                OR EXISTS (SELECT 1 FROM phone_deleted_records
                            WHERE raw_id IS DISTINCT FROM same_noted_for)
                OR same_done AND EXISTS (
                    SELECT 1 FROM raw_ingestion_log AS raw
                     WHERE raw.id > settled_until
                       AND raw.source_type = 'healthsave' AND raw.processed
                       AND raw.raw_payload->>'client_platform' = :platform
                       AND raw.raw_payload->'samples' @? '$[0]'
                       AND NOT EXISTS (SELECT 1 FROM phone_uploads_settled AS done
                                        WHERE done.raw_id = raw.id))
              FROM phone_record_progress
            """
        ),
        {"platform": ANDROID_PLATFORM},
    )
    return bool(seen.scalar_one())


async def _begin_again(session: AsyncSession) -> None:
    from_android = await session.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM phone_record_owners) "
            "OR EXISTS (SELECT 1 FROM phone_names)"
        )
    )
    if not from_android.scalar_one():
        await session.execute(text("UPDATE phone_record_progress SET same_until = settled_until"))
        return
    log.info("the uploads from Android are read once more, for readings two phones have sent")
    await session.execute(text("DELETE FROM phone_same_readings"))
    await session.execute(text("DELETE FROM phone_uploads_settled"))
    await session.execute(
        text("UPDATE phone_record_progress SET settled_until = 0, same_until = 0")
    )
    await session.execute(text("UPDATE phone_deleted_records SET same_noted_for = raw_id"))


async def _list_end(session: AsyncSession) -> tuple[int, int | None]:
    """The place reached, and the last upload there is now; None when that is the same."""
    # Alone: every upload with a smaller number is then stored, and can be seen.
    await session.execute(text(f"SELECT pg_advisory_xact_lock({UPLOADS_LOCK})"))
    place = (
        await session.execute(text("SELECT settled_until FROM phone_record_progress FOR UPDATE"))
    ).scalar_one()
    last = (await session.execute(text("SELECT max(id) FROM raw_ingestion_log"))).scalar()
    if last is not None and last > place:
        return place, last
    await session.execute(
        text("UPDATE phone_record_progress SET caught_up = TRUE, same_done = TRUE")
    )
    return place, None


async def _settle_until(
    session_factory: Callable[[], Any], place: int, upto: int, settled: Settled
) -> None:
    if not await learn_names(session_factory, place, upto):
        async with session_factory() as session:
            await _move_on(session, place, upto)
            await session.commit()
        return
    while place < upto:
        async with session_factory() as session:
            window = {"after": place, "upto": upto, "many": _UPLOADS_AT_ONCE}
            end = (await session.execute(_NEXT_WINDOW, window)).scalar() or upto
            waiting = await session.execute(
                _WAITING, {"after": place, "upto": end, "platform": ANDROID_PLATFORM}
            )
            raw_ids = list(waiting.scalars())
            await session.rollback()
        for raw_id in raw_ids:
            await _settle_one(session_factory, place, raw_id, settled)
            place = raw_id
        async with session_factory() as session:
            await _move_on(session, place, end)
            await session.commit()
        place = end


async def _move_on(session: AsyncSession, place: int, reached: int) -> None:
    moved = await session.execute(
        text(
            "UPDATE phone_record_progress SET settled_until = :reached, same_until = :reached "
            "WHERE settled_until = :place RETURNING 1"
        ),
        {"place": place, "reached": reached},
    )
    if moved.scalar() is None:
        raise _AnotherProcess
    await session.execute(
        text("DELETE FROM phone_uploads_settled WHERE raw_id <= :reached"), {"reached": reached}
    )


async def _settle_one(
    session_factory: Callable[[], Any], place: int, raw_id: int, settled: Settled
) -> None:
    for tries_left in reversed(range(_TRIES)):
        # Before the person's lock is taken, never while their next upload waits for it.
        await step_aside(_STEP_ASIDE_SECONDS)
        try:
            async with session_factory() as session:
                await _move_on(session, place, raw_id)
                await _settle_stored_upload(session, raw_id)
                await session.commit()
            settled.uploads += 1
            return
        except _AnotherProcess:
            raise
        except Exception as error:  # noqa: BLE001 - one unusual upload must not stop the others
            database_busy = isinstance(error, DBAPIError | OSError)
            log.warning("could not settle upload %d", raw_id, exc_info=True)
            if not database_busy:
                break
            if tries_left:
                await asyncio.sleep(_TRY_AGAIN_AFTER_SECONDS)
    async with session_factory() as session:
        await _move_on(session, place, raw_id)
        await session.commit()
    settled.skipped += 1


async def _settle_stored_upload(session: AsyncSession, raw_id: int) -> None:
    payload = (
        await session.execute(
            text("SELECT raw_payload FROM raw_ingestion_log WHERE id = :raw_id"),
            {"raw_id": raw_id},
        )
    ).scalar()
    metric, samples = str(payload.get("metric") or "").strip(), payload.get("samples") or []
    if not metric or not samples:
        return
    owner_id = (await session.execute(_OWNER, {"raw_id": raw_id})).scalar() or DEFAULT_OWNER_ID
    await lock_quantity_projection_writer(
        session, owner_id=owner_id, metric=metric, from_android=True
    )
    read = normalize_apple_batch(
        {"metric": metric, "samples": samples, "client_platform": ANDROID_PLATFORM},
        source_id=HEALTHSAVE_SOURCE_ID,
        provenance=Provenance(
            source_plugin_id="apple-health-healthsave",
            sdk_version="",
            captured_at=datetime.now(UTC),
            raw_payload_ref=str(raw_id),
        ),
        owner_id=owner_id,
    )
    own = await own_names(session, owner_id, to_settle=True)
    named = [
        obs
        for obs in read.observations
        if obs.provenance.phone_record_id
        and own.holds(str(obs.stream_id), obs.interval_start, obs.interval_end)
    ]
    # A value that a later upload sent again belongs to that one, and is counted there.
    # The older values of its record are replaced here all the same: the later upload can
    # hold that value for another record.
    observations = await _name_records(session, owner_id, metric, raw_id, named)
    counted = {id(obs) for obs in observations}
    if not named:
        return
    await remember_phone_owner(session, owner_id)
    since_sent_again = [obs for obs in named if id(obs) not in counted]
    copies = Copies(session, owner_id, raw_id)
    counted_again, since_gone = await _note_same_again(
        session,
        owner_id,
        metric,
        raw_id,
        str(payload.get("bridge_install_id") or ""),
        since_sent_again,
        copies,
    )
    await settle_upload(
        session,
        owner_id=owner_id,
        metric=metric,
        raw_id=raw_id,
        samples=samples,
        observations=observations,
        last_batch=int(payload.get("batch_index") or 0) + 1
        >= int(payload.get("total_batches") or 1),
        keep_copies=True,
        since_sent_again=since_sent_again,
        counted_again=counted_again,
        since_gone=since_gone,
    )
    if metric != SLEEP:
        await _show_again(session, owner_id, metric, counted_again, copies)


# ── readings that another record holds too ─────────────────────────


_DELETED_SINCE = text(
    """
    SELECT record_id, removed, only_from FROM phone_deleted_records
     WHERE owner_id = CAST(:owner_id AS uuid) AND install_id = :install_id AND metric = :metric
       AND record_id = ANY(CAST(:records AS text[])) AND raw_id > :raw_id
    """
)


async def _deleted_since(
    session: AsyncSession,
    owner_id: UUID,
    metric: str,
    raw_id: int,
    install_id: str,
    observations: Sequence[Observation],
) -> set[str]:
    """The records that the phone has said to be deleted after this upload."""
    first: dict[str, datetime] = {}
    for obs in observations:
        _, record = phone_and_record(obs)
        first[record] = min(obs.interval_start, first.get(record, obs.interval_start))
    rows = await session.execute(
        _DELETED_SINCE,
        {
            "owner_id": str(owner_id),
            "install_id": install_id,
            "metric": metric,
            "records": sorted(first),
            "raw_id": raw_id,
        },
    )
    # A phone also reports what it only cleaned up for its age: that is before the line.
    return {record for record, removed, line in rows.all() if removed or first[record] >= line}


async def _note_same_again(
    session: AsyncSession,
    owner_id: UUID,
    metric: str,
    raw_id: int,
    install_id: str,
    observations: Sequence[Observation],
    copies: Copies,
) -> tuple[list[Observation], list[Observation]]:
    """Values of this upload that another upload has taken over: do they still count for it?

    The value can be stored under another record now. Then this one gets an entry in
    ``phone_same_readings``. Or it left the pages together with that other record, and then
    it comes back for this one. A later upload of the same record settles the rest, when
    the list comes to it.

    Gives the ones that count for this phone from now on, and the ones that do not.
    """
    if not observations or metric in NEVER_THE_SAME:
        return [], []
    stored = await stored_under(session, owner_id, observations, active=False)
    deleted = await _deleted_since(session, owner_id, metric, raw_id, install_id, observations)
    counted: list[Observation] = []
    gone: list[Observation] = []
    entries: dict[Place, list[Held]] = {}
    comes_back: dict[Place, Observation] = {}
    for obs in observations:
        place = (obs.dedup_key or "", obs.interval_start)
        phone, record = phone_and_record(obs)
        now = stored.get(place)
        if now is None:
            continue
        if record in deleted:
            gone.append(obs)
            continue
        same_phone = str(now.sender["stream_id"]) == phone
        same_record = record_and_part(now.record_id or "")[0] == record
        if now.status == "active":
            if same_phone and same_record:
                continue
            entries.setdefault(place, []).append(held_by(obs, raw_id))
            # A value without a record's id is from an upload that comes later in the list.
            if now.record_id or not same_phone:
                counted.append(obs)
        elif same_record and now.raw_id >= raw_id:
            # A newer version of this record held it, and has been replaced itself.
            if not same_phone:
                gone.append(obs)
        else:
            comes_back[place] = obs
            stored[place] = Stored(str(raw_id), sender_of(obs), now.id, "active")
            counted.append(obs)
    await remember(session, owner_id, [one for held in entries.values() for one in held])
    before = await hand_over(
        session,
        {stored[place].id: (place[1], sender_of(obs)) for place, obs in comes_back.items()},
    )
    changes: list[tuple[str, dict | None, dict | None]] = []
    for place, obs in comes_back.items():
        id_ = stored[place].id
        named = {"id": id_, "interval_start": obs.interval_start.isoformat()}
        changes.append(
            (
                "canonical_observations",
                {**named, "status": "superseded", **before[id_]},
                {**named, "status": "active", **sender_of(obs)},
            )
        )
    await copies.write(changes)
    return counted, gone


async def _show_again(
    session: AsyncSession,
    owner_id: UUID,
    metric: str,
    observations: Sequence[Observation],
    copies: Copies,
) -> None:
    """Write the row in the older table again, where it left with another record."""
    if not observations:
        return
    devices = await devices_by_stream(session, owner_id)
    starts: dict[str, set[datetime]] = defaultdict(set)
    for obs in observations:
        starts[str(obs.stream_id)].add(obs.interval_start)
    for stream_id, wanted in sorted(starts.items()):
        if stream_id not in devices:
            continue
        rows = OlderRows.at(owner_id, metric, devices[stream_id][0], wanted)
        there = text(
            f"SELECT existing.{rows.column} FROM {rows.table} AS existing WHERE {rows.condition} "
            f"AND existing.{rows.column} BETWEEN :span_start AND :span_end"
        )
        async for found in rows_by_span(session, there, rows.params, rows.spans):
            wanted.difference_update(start for (start,) in found)
        if not wanted:
            continue
        async with copies.around(*OlderRows.at(owner_id, metric, devices[stream_id][0], wanted)):
            await show_what_is_left(
                session,
                owner_id,
                metric,
                observations[0].metric_id,
                starts=wanted,
                streams=[stream_id],
            )


async def _name_records(
    session: AsyncSession,
    owner_id: UUID,
    metric: str,
    raw_id: int,
    observations: Sequence[Observation],
) -> list[Observation]:
    """Write the record's id on the values this upload stored, and return those."""
    if not observations:
        return []
    spans = spans_of(obs.interval_start for obs in observations)
    params = {
        "owner_id": str(owner_id),
        "workspace_id": str(DEFAULT_WORKSPACE_ID),
        "raw_ref": str(raw_id),
    }
    if metric == WORKOUTS:
        observations = await _with_stored_keys(session, params, observations, spans)
    params["keys"] = [obs.dedup_key for obs in observations]
    stored: dict[str, str | None] = {}
    async for rows in rows_by_span(
        session,
        text(
            "SELECT existing.dedup_key, existing.provenance->>'phone_record_id' "
            "FROM canonical_observations AS existing "
            f"WHERE {_THESE_VALUES} "
            "AND existing.interval_start BETWEEN :span_start AND :span_end"
        ),
        params,
        spans,
    ):
        stored.update({key: record for key, record in rows})
    # Two samples with the same key are one stored value: the later one, or the one it has
    # gone to since.
    by_key = {obs.dedup_key: obs for obs in observations if obs.dedup_key in stored}
    by_key |= {
        obs.dedup_key: obs
        for obs in observations
        if stored.get(obs.dedup_key) == obs.provenance.phone_record_id
    }
    found = list(by_key.values())
    if not found:
        return []
    unnamed = f"{_THESE_VALUES} AND NOT existing.provenance ? 'phone_record_id'"
    params["keys"] = list(by_key)
    for part in await parts_holding(
        session, "canonical_observations", unnamed, params, spans, time_column="interval_start"
    ):
        await session.execute(
            text(
                f"""
                UPDATE {part} AS existing
                   SET provenance = existing.provenance || jsonb_build_object(
                       'phone_record_id', sent.record, 'phone_app_id', sent.app)
                  FROM unnest(CAST(:keys AS text[]), CAST(:records AS text[]),
                              CAST(:apps AS text[])) AS sent(key, record, app)
                 WHERE {unnamed} AND existing.dedup_key = sent.key
                   AND existing.interval_start BETWEEN :low AND :high
                """
            ),
            {
                **params,
                "records": [obs.provenance.phone_record_id for obs in found],
                "apps": [obs.provenance.phone_app_id for obs in found],
                "low": spans[0][0],
                "high": spans[-1][1],
            },
        )
    return found


async def _with_stored_keys(
    session: AsyncSession, params: dict, observations: Sequence[Observation], spans: list[Span]
) -> list[Observation]:
    """A workout's key is made from all its fields in the order the phone sent them.

    The stored upload has lost that order, so the key is read from the stored value.
    """
    keys: dict[tuple, str] = {}
    params = {**params, "metric_id": observations[0].metric_id}
    async for rows in rows_by_span(session, _WORKOUT_KEYS, params, spans):
        keys.update({(record, start, end): key for record, start, end, key in rows})
    return [
        obs.model_copy(update={"dedup_key": keys[place]})
        for obs in observations
        if (place := (obs.provenance.phone_record_id, obs.interval_start, obs.interval_end)) in keys
    ]
