"""Readings that more than one record holds.

Two phones of one person can send the same reading, and so can two apps on one phone. The
value is stored once, under its last sender. ``phone_same_readings`` holds the others that
have it too, so that it counts for each of them:

* ``HELD`` is every reading of every phone: the stored values, and beside them the entries
  of this table whose value counts. A phone's days and nights are made from that.
* When the record that a value is stored under is corrected or deleted, the value goes to
  one of the others instead of leaving the pages.

An entry goes when its own record is corrected or deleted. An upload from Android writes the
entries before it takes values over (``note_same``); ``older_phone_uploads`` does it for the
uploads that came before.

A heart rate has no entries, because no day is added up from it. A workout has none either:
its key holds the record's id, so two records never share it.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from json import dumps, loads
from typing import Any
from uuid import UUID

from contracts._base import DEFAULT_WORKSPACE_ID
from contracts.observation import Observation
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from storage.timescale.phone_shared import Place, Stored, record_and_part, sender_of

HEART_RATE = "heart_rate"
WORKOUTS = "workouts"
NEVER_THE_SAME = frozenset({HEART_RATE, WORKOUTS})

MINE = (
    "existing.owner_id = CAST(:owner_id AS uuid) "
    "AND existing.workspace_id = CAST(:workspace_id AS uuid) "
    "AND existing.normalizer_id = 'apple_health'"
)
ACTIVE = f"{MINE} AND existing.status = 'active'"

# Name it ``existing`` in the query. A reading that two records of one phone hold is in it
# twice. The time is given to both tables, or every week of the values would be opened.
HELD = f"""(
    SELECT existing.metric_id, existing.stream_id, existing.dedup_key,
           existing.interval_start, existing.interval_end,
           existing.numeric_value, existing.code, existing.aggregation_scope,
           existing.provenance->>'phone_record_id' AS record_id,
           existing.provenance->>'phone_app_id' AS app_id,
           existing.provenance->>'raw_payload_ref' AS upload
      FROM canonical_observations AS existing
     WHERE {ACTIVE} AND existing.interval_start BETWEEN :span_start AND :span_end
    UNION ALL
    SELECT same.metric_id, same.stream_id, same.dedup_key,
           same.interval_start, same.interval_end,
           existing.numeric_value, existing.code, existing.aggregation_scope,
           same.record_id, NULLIF(same.app_id, ''), same.raw_id::text
      FROM phone_same_readings AS same
      JOIN canonical_observations AS existing
        ON existing.dedup_key = same.dedup_key AND existing.interval_start = same.interval_start
     WHERE same.owner_id = CAST(:owner_id AS uuid)
       AND same.interval_start BETWEEN :span_start AND :span_end
       AND {ACTIVE} AND existing.interval_start BETWEEN :span_start AND :span_end
)"""


def who_is(owner_id: UUID) -> dict[str, str]:
    return {"owner_id": str(owner_id), "workspace_id": str(DEFAULT_WORKSPACE_ID)}


@dataclass(frozen=True, slots=True)
class Held:
    """One record's hold on a reading that is stored under another one."""

    key: str
    start: datetime
    end: datetime
    metric_id: str
    stream_id: str
    record_id: str
    app_id: str
    raw_id: int
    sender: dict[str, Any]

    @property
    def place(self) -> Place:
        return self.key, self.start

    @property
    def record(self) -> str:
        return record_and_part(self.record_id)[0]


def held_by(obs: Observation, raw_id: int) -> Held:
    return Held(
        obs.dedup_key or "",
        obs.interval_start,
        obs.interval_end,
        obs.metric_id,
        str(obs.stream_id),
        obs.provenance.phone_record_id or "",
        obs.provenance.phone_app_id or "",
        raw_id,
        sender_of(obs),
    )


def phone_and_record(obs: Observation) -> tuple[str, str]:
    return str(obs.stream_id), record_and_part(obs.provenance.phone_record_id or "")[0]


# ── the table ──────────────────────────────────────────────────────

_REMEMBER = text(
    """
    INSERT INTO phone_same_readings AS known
           (owner_id, dedup_key, interval_start, stream_id, record_id,
            interval_end, metric_id, record, app_id, raw_id, sender)
    SELECT CAST(:owner_id AS uuid), sent.*
      FROM unnest(CAST(:keys AS text[]), CAST(:starts AS timestamptz[]),
                  CAST(:streams AS uuid[]), CAST(:record_ids AS text[]),
                  CAST(:ends AS timestamptz[]), CAST(:metric_ids AS text[]),
                  CAST(:records AS text[]), CAST(:apps AS text[]),
                  CAST(:raw_ids AS bigint[]), CAST(CAST(:senders AS text[]) AS jsonb[])) AS sent
    ON CONFLICT (owner_id, dedup_key, interval_start, stream_id, record_id) DO UPDATE
       SET app_id = EXCLUDED.app_id, raw_id = EXCLUDED.raw_id, sender = EXCLUDED.sender
     WHERE known.raw_id <= EXCLUDED.raw_id
    """
)
_FORGET = """
    DELETE FROM phone_same_readings AS known
     USING unnest(CAST(:keys AS text[]), CAST(:starts AS timestamptz[]),
                  CAST(:streams AS uuid[]), CAST(:records AS text[]))
           AS gone(key, start, stream, record)
     WHERE known.owner_id = CAST(:owner_id AS uuid) AND known.dedup_key = gone.key
       AND known.interval_start = gone.start AND known.stream_id = gone.stream
"""
_FORGET_ENTRY = text(f"{_FORGET} AND known.record_id = gone.record")
_FORGET_RECORD = text(f"{_FORGET} AND known.record = gone.record")
_COLUMNS = """
    SELECT known.dedup_key, known.interval_start, known.interval_end, known.metric_id,
           known.stream_id::text, known.record_id, known.app_id, known.raw_id, known.sender::text
      FROM phone_same_readings AS known
     WHERE known.owner_id = CAST(:owner_id AS uuid)
"""
_OF_RECORDS = text(
    f"""{_COLUMNS} AND known.record = ANY(CAST(:records AS text[]))
       AND known.metric_id = ANY(CAST(:metric_ids AS text[]))
     ORDER BY known.interval_start, known.dedup_key, known.stream_id, known.record_id"""
)
_AT_PLACES = text(
    f"""{_COLUMNS} AND known.dedup_key = ANY(CAST(:keys AS text[]))
       AND known.interval_start = ANY(CAST(:starts AS timestamptz[]))
     ORDER BY known.raw_id DESC, known.stream_id, known.record_id"""
)


async def remember(session: AsyncSession, owner_id: UUID, readings: Iterable[Held]) -> None:
    rows = {(one.place, one.stream_id, one.record_id): one for one in readings}.values()
    if not rows:
        return
    await session.execute(
        _REMEMBER,
        {
            "owner_id": str(owner_id),
            "keys": [one.key for one in rows],
            "starts": [one.start for one in rows],
            "streams": [one.stream_id for one in rows],
            "record_ids": [one.record_id for one in rows],
            "ends": [one.end for one in rows],
            "metric_ids": [one.metric_id for one in rows],
            "records": [one.record for one in rows],
            "apps": [one.app_id for one in rows],
            "raw_ids": [one.raw_id for one in rows],
            "senders": [dumps(one.sender) for one in rows],
        },
    )


async def forget(session: AsyncSession, owner_id: UUID, readings: Iterable[Held]) -> None:
    gone = [(one.key, one.start, one.stream_id, one.record_id) for one in readings]
    await _forget(session, owner_id, _FORGET_ENTRY, gone)


async def _forget(
    session: AsyncSession, owner_id: UUID, statement: Any, gone: Sequence[tuple]
) -> None:
    if not gone:
        return
    keys, starts, streams, records = zip(*gone, strict=True)
    await session.execute(
        statement,
        {
            "owner_id": str(owner_id),
            "keys": list(keys),
            "starts": list(starts),
            "streams": list(streams),
            "records": list(records),
        },
    )


async def of_records(
    session: AsyncSession, owner_id: UUID, metric_ids: Iterable[str], records: Iterable[str]
) -> list[Held]:
    found = await session.execute(
        _OF_RECORDS,
        {
            "owner_id": str(owner_id),
            "metric_ids": sorted(set(metric_ids)),
            "records": sorted(set(records)),
        },
    )
    return [Held(*row[:-1], loads(row[-1])) for row in found.all()]


async def at_places(
    session: AsyncSession, owner_id: UUID, places: Iterable[Place]
) -> dict[Place, list[Held]]:
    """The others that hold these readings, the last sender first."""
    wanted = set(places)
    if not wanted:
        return {}
    found = await session.execute(
        _AT_PLACES,
        {
            "owner_id": str(owner_id),
            "keys": sorted({key for key, _ in wanted}),
            "starts": sorted({start for _, start in wanted}),
        },
    )
    held: dict[Place, list[Held]] = defaultdict(list)
    for row in found.all():
        one = Held(*row[:-1], loads(row[-1]))
        if one.place in wanted:
            held[one.place].append(one)
    return held


# ── a live upload ──────────────────────────────────────────────────


async def note_same(
    session: AsyncSession,
    owner_id: UUID,
    raw_id: int,
    observations: Sequence[Observation],
    stored: Mapping[Place, Stored],
) -> None:
    """An upload from Android is about to be stored: note who else holds its readings.

    ``stored`` are the values that count where these will be. Call it before the upload's
    own values are written, under the person's lock.
    """
    sent: dict[Place, list[Observation]] = defaultdict(list)
    for obs in observations:
        if obs.dedup_key and obs.stream_id:
            sent[obs.dedup_key, obs.interval_start].append(obs)
    others: list[Held] = []
    taken: list[tuple] = []
    for place, readings in sent.items():
        # Of the same reading twice in one upload the last one is stored.
        now = readings[-1]
        holders: dict[tuple[str, str], Held] = {}
        before = stored.get(place)
        if before is not None and before.record_id and before.sender["stream_id"]:
            stream_id = str(before.sender["stream_id"])
            holders[stream_id, record_and_part(before.record_id)[0]] = Held(
                *place,
                now.interval_end,
                now.metric_id,
                stream_id,
                before.record_id,
                before.sender["provenance"].get("phone_app_id") or "",
                before.raw_id,
                before.sender,
            )
        for obs in readings:
            if obs.provenance.phone_record_id:
                holders[phone_and_record(obs)] = held_by(obs, raw_id)
        if now.provenance.phone_record_id:
            holders.pop(phone_and_record(now), None)
            taken.append((*place, *phone_and_record(now)))
        others.extend(holders.values())
    await _forget(session, owner_id, _FORGET_RECORD, taken)
    await remember(session, owner_id, others)
