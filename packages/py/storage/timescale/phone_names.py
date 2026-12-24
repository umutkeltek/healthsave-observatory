"""Which stored rows belong to an Android phone alone.

A person can have an iPhone and an Android phone. Stored rows are told apart by the
device name only, and both phones can send the same one: a ring's app has one name on
both. In the older tables such rows are one night and one value, and nothing in them says
which phone they came from.

So the server settles the records of a name (``phone_records``) only where no other kind
of upload has used that name: more than four days away from the first and the last
moment of the others' data. In between everything stays as every version before 1.9.7
had it. Who changed from an iPhone to Android, with the same ring, has both parts.

``phone_names`` keeps those two moments. A name is not ``known`` until the kept uploads
have been read.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from json import loads
from typing import Any
from uuid import UUID

from contracts._base import DEFAULT_OWNER_ID, DEFAULT_WORKSPACE_ID
from normalization import identity
from normalization.apple import ANDROID_PLATFORM
from normalization.parsers import parse_ts, sample_device_name
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from storage.timescale.history import Span, step_aside
from storage.timescale.phone_shared import learn_shared, uploads_without_ids

# Held shared by every upload that is not from Android, and alone by whoever adds a name or
# settles a record. Such an upload is then either stored already and can be found, or it
# comes after the new name and after the rows that were settled. Always taken after the
# person's lock (``lock_quantity_projection_writer``) and before a row of ``phone_names``.
_NAMES_LOCK = 753269
_NAME_FIELDS = ("source", "source_id", "sourceName", "device", "deviceName", "device_id")
_TIME_FIELDS = (
    *("date", "startDate", "start_date", "start", "start_time", "time"),
    *("endDate", "end_date", "end", "end_time"),
)
_ALWAYS = (datetime(1, 2, 1, tzinfo=UTC), datetime(9999, 11, 1, tzinfo=UTC))
# A changed record makes the nights around it be built again, from three days before it.
_CLEAR_OF_OTHERS = timedelta(days=4)


@dataclass(frozen=True, slots=True)
class OwnNames:
    """The streams of a person's Android phones, each with the others' data in it."""

    others: Mapping[str, Span | None]

    def holds(self, stream_id: str, start: datetime, end: datetime | None = None) -> bool:
        if stream_id not in self.others:
            return False
        others = self.others[stream_id]
        return (
            others is None
            or start > others[1] + _CLEAR_OF_OTHERS
            or (end or start) < others[0] - _CLEAR_OF_OTHERS
        )


async def own_names(session: AsyncSession, owner_id: UUID, *, to_settle: bool = False) -> OwnNames:
    """The names as they are now, and ``to_settle``: as they stay until the commit."""
    if to_settle:
        await _names_wait(session, owner_id, alone=True)
    rows = await session.execute(
        text(
            "SELECT stream_id::text, others_from, others_until FROM phone_names "
            "WHERE owner_id = CAST(:owner_id AS uuid) AND known"
        ),
        {"owner_id": str(owner_id)},
    )
    return OwnNames(
        {
            stream_id: (first, last) if first is not None else None
            for stream_id, first, last in rows.all()
        }
    )


def _span_of(times: Iterable[Any]) -> Span | None:
    """The first and the last of these times. One that cannot be read may be any time."""
    read = [parse_ts(value) for value in times if isinstance(value, str) and value]
    if not read:
        return None
    found = [moment for moment in read if moment is not None]
    if len(found) < len(read) or min(found) < _ALWAYS[0] or max(found) > _ALWAYS[1]:
        return _ALWAYS
    return min(found), max(found)


def _streams_of(owner_id: UUID, samples: Iterable[Any]) -> dict[str, Span]:
    """The streams of these samples, with the time that each covers."""
    times: dict[str, list[Any]] = {}
    for sample in samples:
        if isinstance(sample, dict):
            values = [sample.get(field) for field in _TIME_FIELDS]
            times.setdefault(sample_device_name(sample), []).extend(values)
    found: dict[str, Span] = {}
    for name, values in times.items():
        if (span := _span_of(values)) is not None:
            _widen(found, str(identity.resolve_apple_origin(owner_id, name).stream_id), span)
    return found


def _widen(spans: dict[str, Span], stream_id: str, span: Span) -> None:
    first, last = spans.get(stream_id, span)
    spans[stream_id] = (min(first, span[0]), max(last, span[1]))


async def _names_wait(session: AsyncSession, owner_id: UUID, *, alone: bool) -> None:
    lock = "pg_advisory_xact_lock" if alone else "pg_advisory_xact_lock_shared"
    await session.execute(
        text(f"SELECT {lock}({_NAMES_LOCK}, hashtext(CAST(:owner_id AS text)))"),
        {"owner_id": str(owner_id)},
    )


_OTHERS_WERE_HERE = text(
    """
    WITH wider AS MATERIALIZED (
        SELECT name.stream_id, sent.first, sent.last
          FROM phone_names AS name
          JOIN unnest(CAST(:streams AS uuid[]), CAST(:firsts AS timestamptz[]),
                      CAST(:lasts AS timestamptz[])) AS sent(stream_id, first, last)
            ON sent.stream_id = name.stream_id
         WHERE name.owner_id = CAST(:owner_id AS uuid)
           AND (name.others_from IS NULL OR sent.first < name.others_from
                OR sent.last > name.others_until)
         ORDER BY name.stream_id
           FOR NO KEY UPDATE OF name
    )
    UPDATE phone_names AS name
       SET others_from = least(name.others_from, wider.first),
           others_until = greatest(name.others_until, wider.last)
      FROM wider
     WHERE name.owner_id = CAST(:owner_id AS uuid) AND name.stream_id = wider.stream_id
    """
)


async def _others_were_here(
    session: AsyncSession, owner_id: UUID, streams: Mapping[str, Span]
) -> None:
    if not streams:
        return
    await session.execute(
        _OTHERS_WERE_HERE,
        {
            "owner_id": str(owner_id),
            "streams": list(streams),
            "firsts": [first for first, _ in streams.values()],
            "lasts": [last for _, last in streams.values()],
        },
    )


async def other_upload_begins(session: AsyncSession, owner_id: UUID, samples: Sequence) -> None:
    """An upload that is not from Android. Call it before anything of it is written."""
    await _names_wait(session, owner_id, alone=False)
    await _others_were_here(session, owner_id, _streams_of(owner_id, samples))


async def android_upload_names(session: AsyncSession, owner_id: UUID, samples: Sequence) -> None:
    """A live upload from Android: note a name that is new.

    Call it before anything of the upload is written. All older uploads from Android are
    settled by now, and their names are noted. So whatever is stored under a new name
    came from something else. Before that point the name is left to the older uploads.
    """
    # Asked first: with years of data the question below is slow on a cold disk. The
    # answer stays the same until the upload is stored (``android_upload_begins``).
    caught_up = await session.execute(text("SELECT caught_up FROM phone_record_progress"))
    if not caught_up.scalar():
        return
    streams = sorted(_streams_of(owner_id, samples))
    # An upload from the iPhone that is just using one of the names comes first, and the
    # next one waits: this upload is going to settle its records.
    await _names_wait(session, owner_id, alone=True)
    known = await session.execute(
        text(
            "SELECT stream_id::text FROM phone_names WHERE owner_id = CAST(:owner_id AS uuid) "
            "AND stream_id = ANY(CAST(:streams AS uuid[]))"
        ),
        {"owner_id": str(owner_id), "streams": streams},
    )
    new = sorted(set(streams) - set(known.scalars().all()))
    if not new:
        return
    stored = """
        SELECT existing.interval_start FROM canonical_observations AS existing
         WHERE existing.owner_id = CAST(:owner_id AS uuid)
           AND existing.workspace_id = CAST(:workspace_id AS uuid)
           AND existing.stream_id = sent.stream_id AND existing.status = 'active'
         ORDER BY existing.interval_start
    """
    await session.execute(
        text(
            f"""
            INSERT INTO phone_names (owner_id, stream_id, known, others_from, others_until)
            SELECT CAST(:owner_id AS uuid), sent.stream_id, TRUE,
                   ({stored} LIMIT 1), ({stored} DESC LIMIT 1)
              FROM unnest(CAST(:streams AS uuid[])) AS sent(stream_id)
            ON CONFLICT DO NOTHING
            """
        ),
        {"owner_id": str(owner_id), "workspace_id": str(DEFAULT_WORKSPACE_ID), "streams": new},
    )


# ── the uploads that came before ───────────────────────────────────

_NAMES_SENT = text(
    f"""
    WITH wanted AS MATERIALIZED (
        SELECT raw.id, COALESCE(
                   (SELECT receipt.owner_id FROM healthsave_sync_receipts AS receipt
                     WHERE receipt.raw_log_id = raw.id AND receipt.owner_id IS NOT NULL
                     ORDER BY receipt.id LIMIT 1),
                   CAST(:first_person AS uuid)) AS owner_id
          FROM raw_ingestion_log AS raw
         WHERE raw.id > :after AND raw.id <= :upto
           AND raw.source_type = 'healthsave' AND raw.processed
    )
    SELECT wanted.owner_id,
           jsonb_build_array({", ".join(f"sample->'{name}'" for name in _NAME_FIELDS)})::text,
           min(moment.first), max(moment.last)
      FROM wanted
      JOIN raw_ingestion_log AS raw ON raw.id = wanted.id
     CROSS JOIN LATERAL jsonb_array_elements(
           CASE jsonb_typeof(raw.raw_payload->'samples')
                WHEN 'array' THEN raw.raw_payload->'samples' ELSE '[]' END) AS sample
     CROSS JOIN LATERAL (
           SELECT min(NULLIF(value, '')) AS first, max(NULLIF(value, '')) AS last
             FROM unnest(ARRAY[{", ".join(f"sample->>'{name}'" for name in _TIME_FIELDS)}])
                  AS value) AS moment
     WHERE (CAST(:owner_id AS uuid) IS NULL OR wanted.owner_id = CAST(:owner_id AS uuid))
       AND (raw.raw_payload->>'client_platform' IS NOT DISTINCT FROM :platform) = :from_android
       AND jsonb_typeof(sample) = 'object'
     GROUP BY 1, 2
    """
)
_NEXT_UPLOADS = text(
    """
    SELECT max(id) FROM (
        SELECT id FROM raw_ingestion_log WHERE id > :after ORDER BY id LIMIT :many
    ) AS next_ids
    """
)
_ANDROID_AT_ONCE = 1000
_OTHERS_AT_ONCE = 200
# The texts are compared as they are, and one can name another place on earth.
_ANY_ZONE = timedelta(hours=26)


async def _sent(
    session_factory: Callable[[], Any],
    after: int,
    upto: int | None,
    *,
    at_once: int,
    owner_id: UUID | None = None,
) -> AsyncIterator[dict[UUID, dict[str, Span]]]:
    """The streams in the kept uploads: everybody's from Android, or one person's others."""
    while upto is None or after < upto:
        await step_aside()
        async with session_factory() as session:
            end = (await session.execute(_NEXT_UPLOADS, {"after": after, "many": at_once})).scalar()
            if end is None:
                return
            end = end if upto is None else min(end, upto)
            rows = await session.execute(
                _NAMES_SENT,
                {
                    "after": after,
                    "upto": end,
                    "first_person": str(DEFAULT_OWNER_ID),
                    "platform": ANDROID_PLATFORM,
                    "from_android": owner_id is None,
                    "owner_id": str(owner_id) if owner_id else None,
                },
            )
            found: dict[UUID, dict[str, Span]] = {}
            for person, fields, *times in rows.all():
                if (span := _span_of(times)) is None:
                    continue
                if span != _ALWAYS:
                    span = (span[0] - _ANY_ZONE, span[1] + _ANY_ZONE)
                name = sample_device_name(dict(zip(_NAME_FIELDS, loads(fields), strict=True)))
                stream_id = str(identity.resolve_apple_origin(person, name).stream_id)
                _widen(found.setdefault(person, {}), stream_id, span)
            await session.rollback()
        yield found
        after = end


async def _learn_shared(session_factory: Callable[[], Any], owner_id: UUID, after: int) -> None:
    while True:
        await step_aside()
        async with session_factory() as session:
            window = {"after": after, "many": _OTHERS_AT_ONCE}
            end = (await session.execute(_NEXT_UPLOADS, window)).scalar()
            raw_ids = await uploads_without_ids(session, owner_id, after, end) if end else []
            await session.rollback()
        if end is None:
            return
        for raw_id in raw_ids:
            await step_aside()
            async with session_factory() as session:
                await learn_shared(session, owner_id, raw_id)
                await session.commit()
        after = end


async def learn_names(session_factory: Callable[[], Any], after: int, upto: int) -> bool:
    """Find out about every name in the uploads between the two, before one is settled.

    Gives False when none of them is from Android.
    """
    from_android = False
    async for found in _sent(session_factory, after, upto, at_once=_ANDROID_AT_ONCE):
        for owner_id, streams in found.items():
            from_android = True
            async with session_factory() as session:
                await _names_wait(session, owner_id, alone=True)
                await session.execute(
                    text(
                        "INSERT INTO phone_names (owner_id, stream_id) "
                        "SELECT CAST(:owner_id AS uuid), unnest(CAST(:streams AS uuid[])) "
                        "ON CONFLICT DO NOTHING"
                    ),
                    {"owner_id": str(owner_id), "streams": sorted(streams)},
                )
                await session.commit()
    async with session_factory() as session:
        rows = await session.execute(
            text("SELECT owner_id, bool_and(known) FROM phone_names GROUP BY 1 ORDER BY 1")
        )
        people = rows.all()
        await session.rollback()
    for owner_id, known in people:
        others: dict[str, Span] = {}
        # An older version of the server may have run since: it did not note anything.
        start = after if known else 0
        uploads = _sent(session_factory, start, None, at_once=_OTHERS_AT_ONCE, owner_id=owner_id)
        async for found in uploads:
            for stream_id, span in found.get(owner_id, {}).items():
                _widen(others, stream_id, span)
        await _learn_shared(session_factory, owner_id, start)
        async with session_factory() as session:
            await _others_were_here(session, owner_id, others)
            await session.execute(
                text("UPDATE phone_names SET known = TRUE WHERE owner_id = CAST(:o AS uuid)"),
                {"o": str(owner_id)},
            )
            await session.commit()
    return from_android
