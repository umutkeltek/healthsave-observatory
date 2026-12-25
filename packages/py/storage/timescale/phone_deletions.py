"""Records that were deleted in Health Connect.

HealthSave for Android names them in a block of its own, ``phone_deletions``, in a batch
without samples. Their values then become ``superseded``, like a value that a correction
replaced (``phone_records``), and the nights and day totals around them are counted again.

A value that stays is better than a wrong one taken away. So a record goes only when

* its first value begins at or after ``only_from``. Health Connect also deletes by itself
  what is older than some months, and it reports that like a person's own deletion;
* every phone that ever sent it has said so too, since it last sent it, and for each of them
  the record begins at or after its own ``only_from``. The phone that says so last takes it
  away. An app that was installed again counts as another phone;
* every value of it came from Android, under a name that is the phone's alone
  (``phone_names``).

It goes whole or not at all. Where another record that is still there holds the same
reading, the value now belongs to that one.

``received`` in the answer means: this is settled, do not ask again. It is 0 while the
server cannot tell yet, and the phone then asks another day.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from itertools import product
from json import loads
from typing import Any
from uuid import UUID

from contracts._base import Provenance
from contracts.observation import Observation
from normalization.apple import ANDROID_PLATFORM, apple_wire_metric, normalize_apple_batch
from normalization.parsers import parse_ts
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from storage.timescale import measurements
from storage.timescale.health_auto_export import HEALTHSAVE_SOURCE_ID
from storage.timescale.history import Span, rows_by_span, spans_of, whole_history
from storage.timescale.measurements import lock_quantity_projection_writer
from storage.timescale.phone_names import ALWAYS, OwnNames, own_names
from storage.timescale.phone_records import (
    MOVES_AT_MOST,
    SLEEP,
    Copies,
    Replaced,
    SentRecord,
    android_upload_begins,
    devices_by_stream,
    next_holders,
    sent_records,
    settle_around,
    step_back,
)
from storage.timescale.phone_same import ACTIVE, HEART_RATE, HELD, Held, forget, of_records, who_is
from storage.timescale.phone_shared import Place, learn_shared, record_and_part, sender_of
from storage.timescale.phone_uploads import note_uploads_before

_RECORDS_AT_MOST = 1000


@dataclass(frozen=True, slots=True)
class Deletions:
    """One message: the records of one kind, each with the time before which it stays."""

    install_id: str
    metrics: tuple[str, ...]
    records: Mapping[str, datetime]
    entries: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Answer:
    received: int = 0
    removed: int = 0
    # The uploads have to be read first, in the background.
    reads_first: bool = False

    def as_json(self) -> dict[str, int]:
        return {
            "received": self.received,
            "removed": self.removed,
            "not_found": self.received - self.removed,
        }


def read_deletions(payload: Mapping[str, Any]) -> Deletions | None:
    """What the message says, as far as it can be read. None: nothing to do."""
    block, install_id = payload.get("phone_deletions"), payload.get("bridge_install_id")
    if (
        payload.get("client_platform") != ANDROID_PLATFORM
        or not isinstance(block, dict)
        or not isinstance(install_id, str)
        or not install_id
    ):
        return None
    metrics, sent = block.get("metrics"), block.get("records")
    if not isinstance(metrics, list) or not isinstance(sent, list):
        return None
    if not metrics or not all(isinstance(name, str) and name.strip() for name in metrics):
        return None
    if len(sent) > _RECORDS_AT_MOST:
        return None
    records: dict[str, datetime] = {}
    entries: list[str] = []
    for entry in sent:
        if not isinstance(entry, dict):
            continue
        record_id, only_from = entry.get("id"), entry.get("only_from")
        if not isinstance(record_id, str) or not record_id or not isinstance(only_from, str):
            continue
        moment = parse_ts(only_from)
        if moment is None or not ALWAYS[0] <= moment <= ALWAYS[1]:
            continue
        records[record_id] = max(moment, records.get(record_id, moment))
        entries.append(record_id)
    if not records:
        return None
    names = tuple(dict.fromkeys(name.strip() for name in metrics))
    return Deletions(install_id, names, records, tuple(entries))


async def deletions_begin(session: AsyncSession, owner_id: UUID) -> OwnNames:
    """Call it before the message gets its number, like for an upload from Android."""
    await android_upload_begins(session)
    await lock_quantity_projection_writer(
        session, owner_id=owner_id, metric="step_count", from_android=True
    )
    return await own_names(session, owner_id, to_settle=True)


# ── what was sent ──────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class _Row:
    id: str
    key: str
    start: datetime
    end: datetime
    stream_id: str
    record: str
    raw_id: int | None
    # Set when the value is stored under another record, which holds the reading too.
    entry: Held | None = None

    @property
    def place(self) -> Place:
        return self.key, self.start


@dataclass(frozen=True, slots=True)
class _Upload:
    raw_id: int
    metric: str
    from_android: bool
    install_id: str | None
    first: datetime
    last: datetime

    def near(self, low: datetime, high: datetime) -> bool:
        return self.first <= high and self.last >= low


_BASE = "regexp_replace({}, '#[0-9]+$', '')"
_VALUES = text(
    f"""
    SELECT existing.id::text, existing.dedup_key, existing.interval_start, existing.interval_end,
           existing.stream_id::text, existing.provenance->>'phone_record_id',
           existing.provenance->>'raw_payload_ref'
      FROM canonical_observations AS existing
     WHERE {ACTIVE} AND existing.metric_id = ANY(CAST(:metric_ids AS text[]))
       AND existing.interval_start BETWEEN :span_start AND :span_end
       AND {_BASE.format("existing.provenance->>'phone_record_id'")}
           = ANY(CAST(:records AS text[]))
    """
)
_UPLOADS = text(
    """
    SELECT raw_id, metric, from_android, install_id, first_at, last_at FROM phone_uploads
     WHERE owner_id = CAST(:owner_id AS uuid) AND metric = ANY(CAST(:metrics AS text[]))
       AND last_at >= :low AND raw_id < :raw_id
    """
)
_SAMPLES = """
      FROM raw_ingestion_log AS raw
     CROSS JOIN LATERAL jsonb_array_elements(raw.raw_payload->'samples')
           WITH ORDINALITY AS sent(sample, place)
     WHERE raw.id = ANY(CAST(:raw_ids AS bigint[])) AND jsonb_typeof(sample) = 'object'
"""
_START = "COALESCE(sample->>'date', sample->>'startDate', sample->>'start', sample->>'start_date')"
_START_TIME = (
    f"CASE WHEN pg_input_is_valid({_START}, 'timestamptz') THEN ({_START})::timestamptz END"
)
_PARTS_SENT = text(
    f"""
    SELECT raw.id, array_agg(sample->>'provider_object_id' ORDER BY place),
           array_agg({_START_TIME} ORDER BY place),
           min(raw.raw_payload->'samples'->-1->>'provider_object_id'),
           min(COALESCE(raw.raw_payload->>'batch_index', '0')),
           min(COALESCE(raw.raw_payload->>'total_batches', '1'))
    {_SAMPLES}
       AND {_BASE.format("sample->>'provider_object_id'")} = ANY(CAST(:records AS text[]))
     GROUP BY raw.id
    """
)
_SAME_MOMENT = text(
    f"""
    SELECT raw.id, raw.ingested_at, sample::text
    {_SAMPLES}
       AND {_START_TIME} = ANY(CAST(:starts AS timestamptz[]))
     ORDER BY raw.id, place
    """
)


_STILL_COUNTS = text(
    f"""
    SELECT COALESCE(existing.record_id, existing.dedup_key),
           existing.interval_start, existing.stream_id::text, existing.upload
      FROM {HELD} AS existing
     WHERE existing.metric_id = :metric_id
       AND existing.stream_id = ANY(CAST(:streams AS uuid[]))
       AND existing.interval_start = ANY(CAST(:starts AS timestamptz[]))
    """
)


async def _values(
    session: AsyncSession, owner_id: UUID, deletions: Deletions
) -> dict[str, list[_Row]]:
    """Every reading that counts and that one of these records holds, by record."""
    known = [apple_wire_metric(name) for name in deletions.metrics]
    params = {
        **who_is(owner_id),
        "metric_ids": sorted({metric.id for metric in known if metric is not None}),
        "records": sorted(deletions.records),
    }
    # A record can begin before ``only_from`` and end after it.
    low = min(deletions.records.values()) - MOVES_AT_MOST
    spans: list[Span] = [
        (max(low, first), last)
        for first, last in await whole_history(session, "canonical_observations")
        if last >= low
    ]
    found: dict[str, list[_Row]] = defaultdict(list)
    async for rows in rows_by_span(session, _VALUES, params, spans):
        for id_, key, start, end, stream_id, record_id, ref in rows:
            record, _ = record_and_part(record_id)
            raw_id = int(ref) if ref and ref.isascii() and ref.isdecimal() else None
            found[record].append(_Row(id_, key, start, end, stream_id, record, raw_id))
    for one in await of_records(session, owner_id, params["metric_ids"], deletions.records):
        if one.start >= low:
            found[one.record].append(
                _Row("", *one.place, one.end, one.stream_id, one.record, one.raw_id, one)
            )
    return found


@dataclass(frozen=True, slots=True)
class _Held:
    """What one upload holds of one record."""

    sent: SentRecord
    # None: a time that cannot be read.
    first: datetime | None


async def _parts_sent(
    session: AsyncSession, uploads: Iterable[_Upload], records: Iterable[str]
) -> dict[tuple[int, str], _Held]:
    """What each of these uploads holds of these records."""
    rows = await session.execute(
        _PARTS_SENT,
        {"raw_ids": sorted(one.raw_id for one in uploads), "records": sorted(set(records))},
    )
    held: dict[tuple[int, str], _Held] = {}
    for raw_id, parts, starts, last_part, batch, batches in rows.all():
        cut, _ = record_and_part(last_part or "")
        more_to_come = int(batch) + 1 < int(batches)
        of_record: dict[str, list[tuple[str, datetime | None]]] = defaultdict(list)
        for part, start in zip(parts, starts, strict=True):
            of_record[record_and_part(part)[0]].append((part, start))
        for record, found in of_record.items():
            last_batch = not (more_to_come and record == cut)
            sent = sent_records([part for part, _ in found], last_batch=last_batch)[record]
            times = [start for _, start in found if start is not None]
            held[raw_id, record] = _Held(sent, min(times) if len(times) == len(found) else None)
    return held


async def _sent_at(
    session: AsyncSession,
    owner_id: UUID,
    metric: str,
    raw_ids: Iterable[int],
    starts: Iterable[datetime],
) -> list[tuple[int, dict[str, Any], Sequence[Observation]]]:
    """What these uploads hold at these moments, in the order it was sent."""
    rows = await session.execute(
        _SAME_MOMENT, {"raw_ids": sorted(raw_ids), "starts": sorted(starts)}
    )
    found = []
    for raw_id, received, stored in rows.all():
        sample = loads(stored)
        read = normalize_apple_batch(
            {"metric": metric, "samples": [sample], "client_platform": ANDROID_PLATFORM},
            source_id=HEALTHSAVE_SOURCE_ID,
            provenance=Provenance(
                source_plugin_id="apple-health-healthsave",
                sdk_version="",
                captured_at=received,
                raw_payload_ref=str(raw_id),
            ),
            owner_id=owner_id,
        )
        found.append((raw_id, sample, read.observations))
    return found


async def _gone(
    session: AsyncSession,
    owner_id: UUID,
    deletions: Deletions,
    uploads: Iterable[_Upload],
    held: Mapping[tuple[int, str], _Held],
) -> set[tuple[int, str]]:
    """What of this its phone has said to be deleted since, and not only cleaned up for its age."""
    of = {one.raw_id: one for one in uploads}
    said = await session.execute(
        text(
            "SELECT install_id, metric, record_id, raw_id, only_from FROM phone_deleted_records "
            "WHERE owner_id = CAST(:owner_id AS uuid) AND metric = ANY(CAST(:metrics AS text[])) "
            "AND record_id = ANY(CAST(:records AS text[]))"
        ),
        {
            "owner_id": str(owner_id),
            "metrics": sorted({one.metric for one in of.values()}),
            "records": sorted({record for _, record in held}),
        },
    )
    lines = {(install, metric, record): line for install, metric, record, *line in said.all()}
    # This message is not written down yet. It is newer than all the uploads.
    for metric, (record, only_from) in product(deletions.metrics, deletions.records.items()):
        lines[deletions.install_id, metric, record] = [max(of, default=0) + 1, only_from]
    by_phone: dict[tuple[str | None, str, str], list[int]] = defaultdict(list)
    for raw_id, record in held:
        by_phone[of[raw_id].install_id, of[raw_id].metric, record].append(raw_id)
    gone: set[tuple[int, str]] = set()
    for (install, metric, record), raw_ids in by_phone.items():
        if install is None or (install, metric, record) not in lines:
            continue
        said_at, only_from = lines[install, metric, record]
        starts = [held[raw_id, record].first for raw_id in raw_ids]
        if all(start is not None and start >= only_from for start in starts):
            gone |= {(raw_id, record) for raw_id in raw_ids if raw_id < said_at}
    return gone


async def _twins(
    session: AsyncSession,
    owner_id: UUID,
    metric: str,
    rows: Sequence[_Row],
    uploads: Sequence[_Upload],
    deletions: Deletions,
) -> dict[Place, Observation]:
    """The same readings in other records that are still there."""
    if not rows:
        return {}
    places = {row.place for row in rows}
    starts = sorted({row.start for row in rows})
    from_android = {
        one.raw_id: one
        for one in uploads
        if one.metric == metric and one.from_android and one.near(starts[0], starts[-1])
    }
    if not from_android:
        return {}
    candidates: list[tuple[_Upload, str, int | None, Observation]] = []
    for raw_id, _, observations in await _sent_at(session, owner_id, metric, from_android, starts):
        for obs in observations:
            record, part = record_and_part(obs.provenance.phone_record_id or "")
            if record and (obs.dedup_key, obs.interval_start) in places:
                candidates.append((from_android[raw_id], record, part, obs))
    if not candidates:
        return {}
    records = {record for _, record, _, _ in candidates}
    low, high = starts[0] - MOVES_AT_MOST, starts[-1] + MOVES_AT_MOST
    around = [
        one for one in uploads if one.metric == metric and one.from_android and one.near(low, high)
    ]
    held = await _parts_sent(session, around, records)
    gone = await _gone(session, owner_id, deletions, around, held)
    install_of = {one.raw_id: one.install_id for one in around}
    twins: dict[Place, Observation] = {}
    for upload, record, part, obs in candidates:
        corrected = any(
            raw_id > upload.raw_id
            and other == record
            and install_of[raw_id] == upload.install_id
            and one.sent.replaces(part)
            for (raw_id, other), one in held.items()
        )
        if not corrected and (upload.raw_id, record) not in gone:
            twins[obs.dedup_key or "", obs.interval_start] = obs
    return twins


# ── taking the values away ─────────────────────────────────────────


async def _to_remove(
    session: AsyncSession,
    owner_id: UUID,
    deletions: Deletions,
    values: Mapping[str, Sequence[_Row]],
    uploads: Mapping[int, _Upload],
    own: OwnNames,
) -> dict[str, Sequence[_Row]]:
    def is_a_phones(row: _Row) -> bool:
        upload = uploads.get(row.raw_id) if row.raw_id is not None else None
        return (
            upload is not None
            and upload.from_android
            and own.holds(row.stream_id, row.start, row.end)
        )

    wanted = {
        record: rows
        for record, rows in values.items()
        if min(row.start for row in rows) >= deletions.records[record]
        and all(is_a_phones(row) for row in rows)
    }
    if not wanted:
        return {}
    starts = [row.start for rows in wanted.values() for row in rows]
    low, high = min(starts) - MOVES_AT_MOST, max(starts) + MOVES_AT_MOST
    around = [one for one in uploads.values() if one.from_android and one.near(low, high)]
    # Of the other phones all: an old one can still have the record weeks from here.
    others = [
        one
        for one in uploads.values()
        if one.from_android and one.install_id != deletions.install_id
    ]
    held = await _parts_sent(session, others, wanted) if others else {}
    if held:
        # Other phones have sent these. Each phone has to say that its own is deleted.
        shared = {record for _, record in held}
        own_uploads = [one for one in around if one.install_id == deletions.install_id]
        held |= await _parts_sent(session, own_uploads, shared)
        asked = [*others, *own_uploads]
        for _, record in held.keys() - await _gone(session, owner_id, deletions, asked, held):
            wanted.pop(record, None)
    return wanted


async def _remove(
    session: AsyncSession,
    owner_id: UUID,
    raw_id: int,
    deletions: Deletions,
    wanted: Mapping[str, Sequence[_Row]],
    uploads: Mapping[int, _Upload],
    own: OwnNames,
) -> None:
    copies = Copies(session, owner_id, None)
    by_metric: dict[str, list[_Row]] = defaultdict(list)
    for row in (row for rows in wanted.values() for row in rows):
        by_metric[uploads[row.raw_id].metric].append(row)
    for metric, held in sorted(by_metric.items()):
        await forget(session, owner_id, [row.entry for row in held if row.entry])
        rows = [row for row in held if not row.entry]
        others = await next_holders(session, owner_id, {row.place for row in rows}, own)
        # Two records whose name an iPhone uses as well, or a kind that has no entries.
        twins = await _twins(
            session,
            owner_id,
            metric,
            [row for row in rows if row.place not in others],
            [*uploads.values()],
            deletions,
        )
        if metric == HEART_RATE and rows:
            # Not noted when the phone took them over: nothing else needs it.
            starts = [row.start for row in rows]
            for one in uploads.values():
                if not one.from_android and one.near(min(starts), max(starts)):
                    await learn_shared(session, owner_id, one.raw_id)
        replaced = [
            Replaced(row.id, row.start, row.end, row.stream_id)
            for row in sorted(rows, key=lambda row: (row.start, row.id))
        ]
        await step_back(
            session,
            owner_id,
            replaced,
            {row.place: row.id for row in rows},
            copies,
            twins={
                **{place: sender_of(obs) for place, obs in twins.items()},
                **{place: one.sender for place, one in others.items()},
            },
        )
        definition = apple_wire_metric(metric)
        assert definition is not None  # noqa: S101 - the rows were found by its id
        await settle_around(
            session,
            owner_id=owner_id,
            metric=metric,
            metric_id=definition.id,
            raw_id=raw_id,
            replaced=[
                *replaced,
                *(Replaced("", row.start, row.end, row.stream_id) for row in held if row.entry),
            ],
            sent=[
                obs
                for obs in twins.values()
                if own.holds(str(obs.stream_id), obs.interval_start, obs.interval_end)
            ],
            own=own,
            copies=copies,
        )
        if metric != SLEEP:
            await show_what_is_left(
                session,
                owner_id,
                metric,
                definition.id,
                starts={row.start for row in held},
                streams={row.stream_id for row in held},
            )


async def show_what_is_left(
    session: AsyncSession,
    owner_id: UUID,
    metric: str,
    metric_id: str,
    *,
    starts: Collection[datetime],
    streams: Collection[str],
) -> None:
    """Records of one phone that begin together share one row in the older table.

    It can still hold the number of the one that is gone. So it is written again from the
    uploads of those that are left. They are found by the record's id: the key of a workout
    depends on the order of its fields, and the stored upload has another one.
    """
    params = {
        **who_is(owner_id),
        "metric_id": metric_id,
        "streams": sorted(streams),
        "starts": sorted(starts),
    }
    left: dict[tuple[int, str, datetime], str] = {}
    async for found in rows_by_span(session, _STILL_COUNTS, params, spans_of(starts)):
        for name, start, stream_id, ref in found:
            if ref and ref.isascii() and ref.isdecimal():
                left[int(ref), name, start] = stream_id
    if not left:
        return
    devices = await devices_by_stream(session, owner_id)
    sent: dict[tuple[int, str], tuple[list[dict[str, Any]], list[Observation]]] = {}
    for raw_id, sample, observations in await _sent_at(
        session, owner_id, metric, {raw_id for raw_id, _, _ in left}, {at for _, _, at in left}
    ):
        for obs in observations:
            name = obs.provenance.phone_record_id or obs.dedup_key or ""
            stream_id = left.get((raw_id, name, obs.interval_start))
            if stream_id in devices:
                samples, readings = sent.setdefault((raw_id, stream_id), ([], []))
                samples.append(sample)
                readings.append(obs)
    for (_, stream_id), (samples, readings) in sorted(sent.items()):
        device_id = devices[stream_id][0]
        written = await measurements.default_projection_repository.project_observations(
            session, device_id, metric, readings, owner_id
        )
        if not written.accepted:
            # Workouts and the like, which an upload hands over as they were sent.
            await measurements._ingest_metric(
                session, device_id, metric, samples, owner_id=owner_id
            )


async def _said_before(
    session: AsyncSession, owner_id: UUID, deletions: Deletions
) -> dict[str, tuple[datetime, bool]]:
    rows = await session.execute(
        text(
            "SELECT record_id, max(only_from), bool_or(removed) FROM phone_deleted_records "
            "WHERE owner_id = CAST(:owner_id AS uuid) AND install_id = :install_id "
            "AND metric = ANY(CAST(:metrics AS text[])) "
            "AND record_id = ANY(CAST(:records AS text[])) GROUP BY 1"
        ),
        {
            "owner_id": str(owner_id),
            "install_id": deletions.install_id,
            "metrics": list(deletions.metrics),
            "records": sorted(deletions.records),
        },
    )
    return {record: (only_from, removed) for record, only_from, removed in rows.all()}


async def _write_down(
    session: AsyncSession, owner_id: UUID, raw_id: int, deletions: Deletions, removed: set[str]
) -> None:
    records = sorted(deletions.records)
    await session.execute(
        text(
            """
            INSERT INTO phone_deleted_records
                   (owner_id, install_id, metric, record_id, raw_id, only_from, removed,
                    same_noted_for)
            SELECT CAST(:owner_id AS uuid), :install_id, metric, record, :raw_id, only_from,
                   removed, :raw_id
              FROM unnest(CAST(:metrics AS text[])) AS metric
             CROSS JOIN unnest(CAST(:records AS text[]), CAST(:times AS timestamptz[]),
                               CAST(:removed AS boolean[])) AS sent(record, only_from, removed)
            ON CONFLICT (owner_id, install_id, metric, record_id) DO UPDATE
               SET raw_id = EXCLUDED.raw_id, only_from = EXCLUDED.only_from,
                   removed = EXCLUDED.removed, same_noted_for = EXCLUDED.same_noted_for
            """
        ),
        {
            "owner_id": str(owner_id),
            "install_id": deletions.install_id,
            "raw_id": raw_id,
            "metrics": list(deletions.metrics),
            "records": records,
            "times": [deletions.records[record] for record in records],
            "removed": [record in removed for record in records],
        },
    )


async def apply_deletions(
    session: AsyncSession, *, owner_id: UUID, raw_id: int, deletions: Deletions, own: OwnNames
) -> Answer:
    """Take these records out of every page. ``deletions_begin`` comes first."""
    caught_up = await session.execute(text("SELECT caught_up FROM phone_record_progress"))
    if not caught_up.scalar():
        return Answer()
    if not await note_uploads_before(session, owner_id, raw_id):
        return Answer(reads_first=True)
    before = await _said_before(session, owner_id, deletions)
    # The same message once more, because its answer got lost. A value that came in between
    # is newer than the deletion.
    repeated = {
        record
        for record, only_from in deletions.records.items()
        if record in before and before[record][0] == only_from
    }
    removed = {record for record in repeated if before[record][1]}
    new = replace(
        deletions,
        records={
            record: only_from
            for record, only_from in deletions.records.items()
            if record not in repeated
        },
    )
    if new.records:
        values = await _values(session, owner_id, new)
        found = await session.execute(
            _UPLOADS,
            {
                "owner_id": str(owner_id),
                "metrics": list(new.metrics),
                "low": min(new.records.values()) - 2 * MOVES_AT_MOST,
                "raw_id": raw_id,
            },
        )
        uploads = {row[0]: _Upload(*row) for row in found.all()}
        wanted = await _to_remove(session, owner_id, new, values, uploads, own)
        await _remove(session, owner_id, raw_id, new, wanted, uploads, own)
        removed |= set(wanted)
        removed |= {
            record
            for record in new.records
            if record not in values and before.get(record, (None, False))[1]
        }
        await _write_down(session, owner_id, raw_id, new, removed)
    return Answer(len(deletions.entries), sum(one in removed for one in deletions.entries))
