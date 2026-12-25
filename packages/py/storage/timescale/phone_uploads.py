"""Which upload came from which phone, and what time it covers.

A deletion on one phone says nothing about another phone, and both can have a record of the
same id. So before ``phone_deletions`` takes a value away it looks at the uploads around it.
Those are kept as they came, without an index. ``phone_uploads`` is that index: a row for
each upload from Android, and for heart rate that somebody else sent without ids.

It is filled person by person, up to a number in ``raw_ingestion_log``, and is kept close
behind the newest upload in the background. A deletion fills in the few that are missing.
When that is too much for a phone that waits, the background goes on, and the phone asks
again. The app does so a day later: in a busy home the list must be short by then.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any
from uuid import UUID

from contracts._base import DEFAULT_OWNER_ID
from normalization.apple import ANDROID_PLATFORM
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from storage.timescale.history import LONGEST_STEP_ASIDE_SECONDS, in_background, step_aside
from storage.timescale.measurements import lock_quantity_projection_writer
from storage.timescale.phone_names import (
    ALWAYS,
    ANY_ZONE,
    NEXT_UPLOADS,
    TIME_FIELDS,
    names_wait,
    span_of,
)

log = logging.getLogger(__name__)

_WHILE_THE_PHONE_WAITS = 500
_AT_ONCE = 200
# Close enough: a phone that asks finds far fewer uploads than it can wait for.
_FAR_BEHIND = 100
_LOOK_AGAIN_SECONDS = 10.0
_AFTER_A_FAILURE_SECONDS = 300.0
# Shorter than for the first reading: while others send, the list falls behind.
_STEP_ASIDE_SECONDS = 30.0

_UPLOADS = text(
    f"""
    WITH wanted AS MATERIALIZED (
        SELECT raw.id
          FROM raw_ingestion_log AS raw
         WHERE raw.id > :after AND raw.id <= :upto
           AND raw.source_type = 'healthsave' AND raw.processed
           AND COALESCE(
                   (SELECT receipt.owner_id FROM healthsave_sync_receipts AS receipt
                     WHERE receipt.raw_log_id = raw.id AND receipt.owner_id IS NOT NULL
                     ORDER BY receipt.id LIMIT 1),
                   CAST(:first_person AS uuid)) = CAST(:owner_id AS uuid)
    ), upload AS MATERIALIZED (
        SELECT raw.id, trim(raw.raw_payload->>'metric') AS metric,
               raw.raw_payload->>'bridge_install_id' AS install_id,
               (raw.raw_payload->>'client_platform') IS NOT DISTINCT FROM :platform AS from_android,
               CASE jsonb_typeof(raw.raw_payload->'samples')
                    WHEN 'array' THEN raw.raw_payload->'samples' ELSE '[]' END AS samples
          FROM wanted JOIN raw_ingestion_log AS raw ON raw.id = wanted.id
    )
    SELECT upload.id, upload.metric, upload.from_android, upload.install_id,
           min(moment.first), max(moment.last)
      FROM upload
     CROSS JOIN LATERAL jsonb_array_elements(upload.samples) AS sample
     CROSS JOIN LATERAL (
           SELECT min(NULLIF(value, '')) AS first, max(NULLIF(value, '')) AS last
             FROM unnest(ARRAY[{", ".join(f"sample->>'{name}'" for name in TIME_FIELDS)}])
                  AS value) AS moment
     WHERE jsonb_typeof(sample) = 'object' AND upload.metric <> ''
       AND (upload.from_android OR (
            upload.metric = 'heart_rate'
            AND COALESCE(sample->>'uuid', sample->>'id', sample->>'source_record_uid', '') = ''))
     GROUP BY 1, 2, 3, 4
    """
)
_WRITE = text(
    """
    INSERT INTO phone_uploads
           (raw_id, owner_id, metric, from_android, install_id, first_at, last_at)
    SELECT raw_id, CAST(:owner_id AS uuid), metric, from_android, install_id, first_at, last_at
      FROM unnest(CAST(:raw_ids AS bigint[]), CAST(:metrics AS text[]),
                  CAST(:androids AS boolean[]), CAST(:installs AS text[]),
                  CAST(:firsts AS timestamptz[]), CAST(:lasts AS timestamptz[]))
           AS sent(raw_id, metric, from_android, install_id, first_at, last_at)
    ON CONFLICT DO NOTHING
    """
)


async def _place(session: AsyncSession, owner_id: UUID) -> int:
    place = await session.execute(
        text("SELECT noted_until FROM phone_uploads_noted WHERE owner_id = CAST(:o AS uuid)"),
        {"o": str(owner_id)},
    )
    return place.scalar() or 0


async def _note(session: AsyncSession, owner_id: UUID, after: int, upto: int) -> None:
    found = await session.execute(
        _UPLOADS,
        {
            "after": after,
            "upto": upto,
            "owner_id": str(owner_id),
            "first_person": str(DEFAULT_OWNER_ID),
            "platform": ANDROID_PLATFORM,
        },
    )
    rows = []
    for raw_id, metric, from_android, install_id, *times in found.all():
        span = span_of(times) or ALWAYS
        if span != ALWAYS:
            span = (span[0] - ANY_ZONE, span[1] + ANY_ZONE)
        rows.append((raw_id, metric, from_android, install_id, *span))
    if rows:
        names = ("raw_ids", "metrics", "androids", "installs", "firsts", "lasts")
        columns = zip(names, map(list, zip(*rows, strict=True)), strict=True)
        await session.execute(_WRITE, {"owner_id": str(owner_id), **dict(columns)})
    await session.execute(
        text(
            "INSERT INTO phone_uploads_noted AS noted (owner_id, noted_until) "
            "VALUES (CAST(:owner_id AS uuid), :upto) ON CONFLICT (owner_id) DO UPDATE "
            "SET noted_until = greatest(noted.noted_until, EXCLUDED.noted_until)"
        ),
        {"owner_id": str(owner_id), "upto": upto},
    )


async def note_uploads_before(session: AsyncSession, owner_id: UUID, raw_id: int) -> bool:
    """Bring the list up to this message. False: that takes too long for a phone that waits.

    Call it under the person's lock and the lock of their names: every upload of this person
    with a smaller number is then stored.
    """
    place = await _place(session, owner_id)
    since = await session.execute(
        text(
            "SELECT count(*) FROM (SELECT 1 FROM raw_ingestion_log "
            "WHERE id > :place AND id < :raw_id LIMIT :many) AS since"
        ),
        {"place": place, "raw_id": raw_id, "many": _WHILE_THE_PHONE_WAITS + 1},
    )
    if since.scalar_one() > _WHILE_THE_PHONE_WAITS:
        return False
    if place < raw_id - 1:
        await _note(session, owner_id, place, raw_id - 1)
    return True


async def note_uploads(
    session_factory: Callable[[], Any],
    owner_id: UUID,
    patience: float = LONGEST_STEP_ASIDE_SECONDS,
) -> None:
    """The same for everything there is, in the background. It goes on where it stopped.

    Phones that send all day hold this back for ``patience`` seconds in all, not longer.
    """
    in_background.set(True)
    patience = await step_aside(patience)
    async with session_factory() as session:
        await lock_quantity_projection_writer(
            session, owner_id=owner_id, metric="step_count", from_android=True
        )
        await names_wait(session, owner_id, alone=True)
        last = (await session.execute(text("SELECT max(id) FROM raw_ingestion_log"))).scalar() or 0
        place = await _place(session, owner_id)
        await session.commit()
    while place < last:
        patience = await step_aside(patience)
        async with session_factory() as session:
            window = {"after": place, "many": _AT_ONCE}
            end = (await session.execute(NEXT_UPLOADS, window)).scalar() or last
            end = min(end, last)
            await _note(session, owner_id, place, end)
            await session.commit()
        place = end


_FALLEN_BEHIND = text(
    """
    SELECT person.owner_id
      FROM phone_record_owners AS person
      LEFT JOIN phone_uploads_noted AS noted ON noted.owner_id = person.owner_id
     WHERE EXISTS (SELECT 1 FROM raw_ingestion_log AS raw
                    WHERE raw.id > COALESCE(noted.noted_until, 0)
                    ORDER BY raw.id OFFSET :many)
     ORDER BY 1
    """
)


async def note_who_fell_behind(session_factory: Callable[[], Any]) -> bool:
    """One look at everybody with an Android phone. False: somebody's list did not work."""
    async with session_factory() as session:
        people = await session.execute(_FALLEN_BEHIND, {"many": _FAR_BEHIND})
        owners = list(people.scalars())
        await session.rollback()
    all_well = True
    for owner_id in owners:
        try:
            await note_uploads(session_factory, owner_id, _STEP_ASIDE_SECONDS)
        except Exception:
            log.warning("deletions from an Android phone have to wait", exc_info=True)
            all_well = False
    return all_well


async def keep_noting_uploads(session_factory: Callable[[], Any]) -> None:
    """Keep everybody's list close behind the newest upload, as long as the server runs."""
    while True:
        try:
            all_well = await note_who_fell_behind(session_factory)
        except Exception:
            log.warning("deletions from Android have to wait", exc_info=True)
            all_well = False
        await asyncio.sleep(_LOOK_AGAIN_SECONDS if all_well else _AFTER_A_FAILURE_SECONDS)
