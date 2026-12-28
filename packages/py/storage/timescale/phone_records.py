"""One value per Health Connect record, the newest one.

HealthSave for Android sends the records of Health Connect as they are. Health Connect
corrects a record under the same id: a step count grows during the day, a night gets its
stages in the morning, a weight is moved to another minute. The phone then sends the
record again, and the older value is no longer true.

After each such upload this module settles what the upload touched:

* a value that an older upload held for the same record becomes ``superseded``, and
  leaves the older tables that Grafana and Home Assistant read;
* the nights around it are built again from every stage that counts;
* the days around it get their totals in ``daily_activity``. The records of one app are
  added up. Two apps on one phone count the same steps, so the larger sum is the day's.

A record without parts has a plain id. A night's stages are ``<record>#0``, ``#1`` and so
on; a long night can be cut in two by the size of an upload.

``older_phone_uploads`` does the same once for the uploads that came before the server
could, and keeps a copy of every row it changes. Until it has come to the end, a live
upload is left to it as well.

Where an iPhone uses the same device name, nothing is settled (``phone_names``). A value
that another app has sent as well goes back to that one (``phone_shared``). A reading that
two phones or two apps have sent counts for each of them (``phone_same``).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import AsyncIterator, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from itertools import chain
from json import dumps, loads
from operator import itemgetter
from typing import Any, NamedTuple
from uuid import UUID
from zoneinfo import ZoneInfo

from contracts._base import DEFAULT_OWNER_ID
from contracts.observation import Observation
from normalization import identity
from normalization.apple import apple_wire_metric
from normalization.mappers import (
    ACTIVITY_FIELDS,
    DAILY_ACTIVITY_QUANTITY_FIELDS,
    DEDICATED_TABLES,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from storage.timescale import measurements
from storage.timescale.day_totals import supersede
from storage.timescale.history import Span, parts_holding, rows_by_span, spans_of, whole_history
from storage.timescale.observatory_settings import default_repository, saved_analytical_time
from storage.timescale.phone_names import OwnNames, own_names
from storage.timescale.phone_same import (
    ACTIVE,
    HEART_RATE,
    HELD,
    NEVER_THE_SAME,
    WORKOUTS,
    Held,
    at_places,
    forget,
    of_records,
    phone_and_record,
    who_is,
)
from storage.timescale.phone_shared import Place, give_back, record_and_part

SLEEP = "sleep_analysis"

# A record that is corrected can also move. Steps are dense and stay close to their time.
MOVES_AT_MOST = timedelta(days=31)
_STEPS_MOVE_AT_MOST = timedelta(days=2)
# Two stages with a longer gap between them are two nights (``sleep_session_rows``).
_BETWEEN_NIGHTS = timedelta(hours=4)
_LONGEST_NIGHT = timedelta(hours=36)

_UPLOAD = """
    CASE WHEN pg_input_is_valid(existing.provenance->>'raw_payload_ref', 'bigint')
         THEN (existing.provenance->>'raw_payload_ref')::bigint END
"""


# ── which older values an upload replaces: pure ────────────────────


@dataclass(frozen=True, slots=True)
class SentRecord:
    """What one upload holds of one record: all of it, or the parts first to last."""

    first: int | None
    last: int | None
    # Whether the record has no further parts in the next upload.
    complete: bool

    def replaces(self, part: int | None) -> bool:
        if self.first is None or self.last is None:
            return True
        if part is None:
            return self.first == 0
        return self.first <= part and (part <= self.last or self.complete)


def sent_records(record_ids: Sequence[str], *, last_batch: bool) -> dict[str, SentRecord]:
    """The records of one upload, in the order the phone sent them."""
    sent: dict[str, SentRecord] = {}
    for record_id in record_ids:
        record, part = record_and_part(record_id)
        before = sent.get(record)
        if before is None or part is None or before.first is None or before.last is None:
            sent[record] = SentRecord(part, part, True)
        else:
            sent[record] = replace(
                before, first=min(before.first, part), last=max(before.last, part)
            )
    if record_ids and not last_batch:
        cut, _ = record_and_part(record_ids[-1])
        sent[cut] = replace(sent[cut], complete=False)
    return sent


# ── a copy of every changed row, for uploads that came before ──────

_KEYS = {
    "daily_activity": ("date", "device_id", "owner_id"),
    "sleep_sessions": ("id",),
    "sleep_stages": ("time", "device_id", "stage", "owner_id"),
}
_KEEP = text(
    """
    INSERT INTO phone_record_changes (owner_id, raw_id, table_name, row_before, row_after)
    SELECT CAST(:owner_id AS uuid), :raw_id, change.table_name, change.row_before, change.row_after
      FROM jsonb_to_recordset(CAST(:changes AS jsonb))
           AS change(place INT, table_name TEXT, row_before JSONB, row_after JSONB)
     ORDER BY change.place
    """
)


@dataclass(frozen=True, slots=True)
class Copies:
    """Writes down what a change does to a table. ``raw_id`` None: writes nothing."""

    session: AsyncSession
    owner_id: UUID
    raw_id: int | None

    async def _rows(
        self, table: str, column: str, condition: str, params: dict, spans: list[Span]
    ) -> dict[tuple, dict]:
        statement = text(
            f"SELECT to_jsonb(existing)::text FROM {table} AS existing "
            f"WHERE existing.{column} BETWEEN :span_start AND :span_end AND ({condition})"
        )
        keys = _KEYS.get(table)
        found: dict[tuple, dict] = {}
        async for rows in rows_by_span(self.session, statement, params, spans):
            for (row,) in rows:
                stored = loads(row)
                key = tuple(stored[name] for name in keys) if keys else (dumps(stored),)
                found[key] = stored
        return found

    @asynccontextmanager
    async def around(
        self, table: str, column: str, condition: str, params: dict, spans: list[Span]
    ) -> AsyncIterator[None]:
        if self.raw_id is None or not spans:
            yield
            return
        before = await self._rows(table, column, condition, params, spans)
        yield
        after = await self._rows(table, column, condition, params, spans)
        await self.write(
            [
                (table, before.get(key), after.get(key))
                for key in dict.fromkeys([*before, *after])
                if before.get(key) != after.get(key)
            ]
        )

    async def write(self, changes: list[tuple[str, dict | None, dict | None]]) -> None:
        if self.raw_id is None or not changes:
            return
        rows = [
            {"place": place, "table_name": table, "row_before": before, "row_after": after}
            for place, (table, before, after) in enumerate(changes)
        ]
        await self.session.execute(
            _KEEP,
            {"owner_id": str(self.owner_id), "raw_id": self.raw_id, "changes": dumps(rows)},
        )


# ── settling one upload ────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class Replaced:
    # Empty: the value is stored under another record, which still holds it.
    id: str
    start: datetime
    end: datetime
    stream_id: str


_OLDER_VALUES = text(
    f"""
    SELECT existing.id::text, existing.interval_start, existing.interval_end,
           existing.stream_id::text, existing.provenance->>'phone_record_id', existing.dedup_key
      FROM canonical_observations AS existing
     WHERE {ACTIVE} AND existing.metric_id = :metric_id
       AND existing.interval_start BETWEEN :span_start AND :span_end
       AND regexp_replace(existing.provenance->>'phone_record_id', '#[0-9]+$', '')
           = ANY(CAST(:records AS text[]))
       AND {_UPLOAD} < :raw_id
    """
)


async def _replace_older_values(
    session: AsyncSession,
    owner_id: UUID,
    metric: str,
    raw_id: int,
    samples: Sequence[Any],
    observations: Sequence[Observation],
    copies: Copies,
    *,
    own: OwnNames,
    last_batch: bool,
) -> list[Replaced]:
    stored = {record_and_part(obs.provenance.phone_record_id or "")[0] for obs in observations}
    # A part the server could not read still counts as sent: its older value is gone too.
    record_ids = [
        sample["provider_object_id"]
        for sample in samples
        if isinstance(sample, dict) and isinstance(sample.get("provider_object_id"), str)
    ]
    sent = {
        record: held
        for record, held in sent_records(record_ids, last_batch=last_batch).items()
        if record in stored
    }
    moves = _STEPS_MOVE_AT_MOST if metric in DAILY_ACTIVITY_QUANTITY_FIELDS else MOVES_AT_MOST
    params = {
        **who_is(owner_id),
        "metric_id": observations[0].metric_id,
        "records": sorted(sent),
        "raw_id": raw_id,
    }
    spans = [
        (first - moves, last + moves)
        for first, last in spans_of(obs.interval_start for obs in observations)
    ]
    # What the record still says after this upload, and from which phones.
    here: dict[tuple[str, Place], set[str]] = defaultdict(set)
    for obs in observations:
        stream_id, record = phone_and_record(obs)
        here[record, (obs.dedup_key or "", obs.interval_start)].add(stream_id)
    older: dict[str, Replaced] = {}
    places: dict[Place, str] = {}
    async for rows in rows_by_span(session, _OLDER_VALUES, params, spans):
        for id_, start, end, stream_id, record_id, key in rows:
            record, part = record_and_part(record_id)
            if (
                (record, (key, start)) not in here
                and sent[record].replaces(part)
                and own.holds(stream_id, start, end)
            ):
                older[id_] = Replaced(id_, start, end, stream_id)
                places[key, start] = id_
    replaced = sorted(older.values(), key=lambda row: (row.start, row.id))
    if metric in NEVER_THE_SAME:
        await step_back(session, owner_id, replaced, places, copies)
        return replaced
    outdated: list[Held] = []
    for held in await of_records(session, owner_id, [observations[0].metric_id], sent):
        if held.raw_id >= raw_id:
            continue
        still_from = here.get((held.record, held.place))
        if still_from is not None:
            # The same phone has said it again. Another phone's record still says it.
            if held.stream_id in still_from:
                outdated.append(held)
        elif sent[held.record].replaces(record_and_part(held.record_id)[1]) and own.holds(
            held.stream_id, held.start, held.end
        ):
            outdated.append(held)
            replaced.append(Replaced("", held.start, held.end, held.stream_id))
    await forget(session, owner_id, outdated)
    twins = await next_holders(session, owner_id, places, own)
    await step_back(
        session,
        owner_id,
        [row for row in replaced if row.id],
        places,
        copies,
        twins={place: held.sender for place, held in twins.items()},
    )
    return replaced


async def next_holders(
    session: AsyncSession, owner_id: UUID, places: Iterable[Place], own: OwnNames
) -> dict[Place, Held]:
    """Whose each of these values is from now on, where another record holds it too.

    These no longer need an entry of their own.
    """
    found = {
        place: max(others, key=lambda one: own.holds(one.stream_id, one.start, one.end))
        for place, others in (await at_places(session, owner_id, places)).items()
    }
    await forget(session, owner_id, found.values())
    return found


async def step_back(
    session: AsyncSession,
    owner_id: UUID,
    rows: Sequence[Replaced],
    places: Mapping[Place, str],
    copies: Copies,
    *,
    twins: Mapping[Place, dict[str, Any]] | None = None,
) -> None:
    """These values no longer count, or go back to another app that sent them as well.

    ``twins`` are the senders of values that another record holds too.
    """
    if not rows:
        return
    given_back = await give_back(session, owner_id, places, twins=twins)
    gone = [(row.id, row.start) for row in rows if row.id not in given_back]
    if gone:
        await supersede(session, gone)
    changes: list[tuple[str, dict | None, dict | None]] = []
    for row in rows:
        named = {"id": row.id, "interval_start": row.start.isoformat(), "status": "active"}
        if row.id in given_back:
            before, after = given_back[row.id]
            change = ({**named, **before}, {**named, **after})
        else:
            change = (named, {**named, "status": "superseded"})
        changes.append(("canonical_observations", *change))
    await copies.write(changes)


_STILL_THERE = text(
    f"""
    SELECT DISTINCT existing.interval_start
      FROM {HELD} AS existing
     WHERE existing.metric_id = :metric_id
       AND existing.stream_id = CAST(:stream_id AS uuid)
       AND existing.interval_start = ANY(CAST(:starts AS timestamptz[]))
    """
)


class OlderRows(NamedTuple):
    """One device's rows in the older table of a metric, at these times."""

    table: str
    column: str
    condition: str
    params: dict[str, Any]
    spans: list[Span]

    @classmethod
    def at(
        cls, owner_id: UUID, metric: str, device_id: int, starts: Iterable[datetime]
    ) -> OlderRows:
        table, column = "quantity_samples", "time"
        condition = "existing.metric_name = :metric AND "
        if metric == WORKOUTS:
            table, column, condition = "workouts", "start_time", ""
        elif metric in DEDICATED_TABLES:
            table, condition = DEDICATED_TABLES[metric]["table"], ""
        condition += (
            "existing.owner_id = CAST(:owner_id AS uuid) AND existing.device_id = :device_id "
            f"AND existing.{column} = ANY(CAST(:starts AS timestamptz[]))"
        )
        params: dict[str, Any] = {
            "owner_id": str(owner_id),
            "device_id": device_id,
            "starts": sorted(starts),
        }
        if table == "quantity_samples":
            params["metric"] = metric
        return cls(table, column, condition, params, spans_of(params["starts"]))


async def _clear_older_table(
    session: AsyncSession,
    owner_id: UUID,
    metric: str,
    metric_id: str,
    device_id: int,
    replaced: Sequence[Replaced],
    copies: Copies,
) -> None:
    """Take a time out of the older table when no value is left there."""
    starts = {row.start for row in replaced}
    spans = spans_of(starts)
    params = {
        **who_is(owner_id),
        "metric_id": metric_id,
        "stream_id": replaced[0].stream_id,
        "starts": sorted(starts),
    }
    async for rows in rows_by_span(session, _STILL_THERE, params, spans):
        starts.difference_update(start for (start,) in rows)
    if not starts:
        return
    where = OlderRows.at(owner_id, metric, device_id, starts)
    async with copies.around(*where):
        await _delete(session, *where)


async def _delete(
    session: AsyncSession, table: str, column: str, condition: str, params: dict, spans: list[Span]
) -> None:
    for part in await parts_holding(session, table, condition, params, spans, time_column=column):
        await session.execute(
            text(
                f"DELETE FROM {part} AS existing WHERE {condition} "
                f"AND existing.{column} BETWEEN :low AND :high"
            ),
            {**params, "low": spans[0][0], "high": spans[-1][1]},
        )


_STAGES = text(
    f"""
    SELECT existing.interval_start, existing.interval_end, existing.code,
           existing.app_id, existing.record_id, existing.upload
      FROM {HELD} AS existing
     WHERE existing.metric_id = 'sleep.stage'
       AND existing.stream_id = CAST(:stream_id AS uuid)
     ORDER BY existing.interval_start, existing.interval_end
    """
)
_NIGHTS_THERE = (
    "existing.device_id = :device_id AND existing.owner_id = CAST(:owner_id AS uuid) "
    "AND existing.end_time >= :low"
)
_STAGES_THERE = "existing.device_id = :device_id AND existing.owner_id = CAST(:owner_id AS uuid)"


_SETTLED = text(
    "SELECT raw_id::text FROM phone_uploads_settled WHERE raw_id = ANY(CAST(:refs AS bigint[]))"
)


async def _still_waiting(session: AsyncSession, refs: set[str], raw_id: int) -> set[str]:
    """Those of the uploads that came after this one and are not settled yet."""
    later = {ref for ref in refs if ref.isdecimal() and int(ref) > raw_id}
    if not later:
        return later
    settled = await session.execute(_SETTLED, {"refs": sorted(map(int, later))})
    return later - set(settled.scalars())


def _nights_of(device_id: int, parts: Iterable[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    samples = sorted(chain.from_iterable(parts), key=itemgetter("startDate", "endDate"))
    # Two records can hold the same stage: it is one stage of the night all the same.
    once = {(one["startDate"], one["endDate"], one["value"]): one for one in samples}
    return measurements.sleep_session_rows(device_id, list(once.values()))


def _one_app_at_a_time(
    device_id: int, records: Mapping[tuple[int, str, str], list[dict[str, Any]]]
) -> Iterable[list[dict[str, Any]]]:
    """The records that count when several apps on one phone wrote down the same sleep.

    Of two that overlap, the one with more sleep in it counts. A nap that
    only one app has counts too. An upload that still waits to be settled comes first, the
    newest one before the others: its stages can be a newer version of the same night.
    """
    if len({(waiting, app) for waiting, app, _ in records}) < 2:
        return records.values()
    found = [
        (night, (waiting, app), stages)
        for (waiting, app, _), stages in sorted(records.items())
        for night in _nights_of(device_id, [stages])
    ]
    found.sort(key=lambda one: (one[1][0], one[0]["total"]), reverse=True)
    counted: list[tuple[dict[str, Any], tuple[int, str], list[dict[str, Any]]]] = []
    for night, app, stages in found:
        if all(
            app == other or night["end"] <= taken["start"] or night["start"] >= taken["end"]
            for taken, other, _ in counted
        ):
            counted.append((night, app, stages))
    return [
        [
            stage
            for stage in stages
            if night["start"] <= datetime.fromisoformat(stage["startDate"]) <= night["end"]
        ]
        for night, _, stages in counted
    ]


async def _build_nights(
    session: AsyncSession,
    owner_id: UUID,
    stream_id: str,
    device_id: int,
    device_name: str,
    changed: Span,
    raw_id: int,
    copies: Copies,
) -> None:
    low, high = changed
    around = _pieces(low - _LONGEST_NIGHT, high + _LONGEST_NIGHT)
    records: dict[tuple[int, str, str], list[dict[str, Any]]] = defaultdict(list)
    found: list[Any] = []
    async for rows in rows_by_span(
        session, _STAGES, {**who_is(owner_id), "stream_id": stream_id}, around
    ):
        found.extend(rows)
    waiting = await _still_waiting(session, {row[5] or "" for row in found}, raw_id)
    for start, end, code, app, record_id, ref in found:
        record, _ = record_and_part(record_id or "")
        records[int(ref) if ref in waiting else 0, app or "", record].append(
            {
                "startDate": start.isoformat(),
                "endDate": end.isoformat(),
                "value": (code or "").replace("_", " "),
                "source": device_name,
            }
        )
    touched = [
        night
        for night in _nights_of(device_id, records.values())
        if night["end"] >= low - _BETWEEN_NIGHTS and night["start"] <= high + _BETWEEN_NIGHTS
    ]
    low = min([low, *(night["start"] for night in touched)])
    high = max([high, *(night["end"] for night in touched)])
    nights = [
        night
        for night in _nights_of(device_id, _one_app_at_a_time(device_id, records))
        if night["start"] >= low and night["end"] <= high
    ]
    who = {"owner_id": str(owner_id), "device_id": device_id}
    stages = _pieces(low, high)
    # The stages are written down last, so a way back begins with them: they name a night.
    async with (
        copies.around("sleep_stages", "time", _STAGES_THERE, who, stages),
        copies.around(
            "sleep_sessions",
            "start_time",
            _NIGHTS_THERE,
            {**who, "low": low},
            [(low - _LONGEST_NIGHT, high)],
        ),
    ):
        await session.execute(
            text(
                f"""
                UPDATE sleep_sessions AS existing SET status = 'superseded'
                 WHERE {_NIGHTS_THERE} AND existing.start_time <= :high
                   AND existing.status = 'active'
                   AND existing.start_time <> ALL(CAST(:starts AS timestamptz[]))
                """
            ),
            {**who, "low": low, "high": high, "starts": [night["start"] for night in nights]},
        )
        await _delete(session, "sleep_stages", "time", _STAGES_THERE, who, stages)
        for night in nights:
            segments = night.pop("segments")
            night["owner_id"] = str(owner_id)
            session_id = await measurements._upsert_sleep_session(session, night)
            await measurements._upsert_sleep_stages(
                session, device_id, session_id, segments, owner_id=owner_id
            )


# ── the day table ──────────────────────────────────────────────────

_FROM_PHONE = "existing.aggregation_scope = 'interval_component' AND existing.record_id IS NOT NULL"
_DAY_SUMS = text(
    f"""
    SELECT day, max(total)
      FROM (
        SELECT (interval_start AT TIME ZONE :zone)::date AS day, app_id,
               sum(numeric_value) AS total
          FROM (
            SELECT DISTINCT existing.interval_start, existing.dedup_key, existing.app_id,
                   existing.numeric_value
              FROM {HELD} AS existing
             WHERE {_FROM_PHONE} AND existing.metric_id = :metric_id
               AND existing.stream_id = CAST(:stream_id AS uuid)
          ) AS readings
         GROUP BY 1, 2
      ) AS apps
     WHERE day = ANY(CAST(:days AS date[]))
     GROUP BY day
    """
)
_DAY_COLUMNS = sorted({*ACTIVITY_FIELDS.values(), "avg_hr", "max_hr"})
_NOTHING_LEFT = " AND ".join(f"existing.{name} IS NULL" for name in _DAY_COLUMNS)
_THESE_DAYS = (
    "existing.owner_id = CAST(:owner_id AS uuid) AND existing.device_id = :device_id "
    "AND existing.date = ANY(CAST(:days AS date[]))"
)


async def _count_days(
    session: AsyncSession,
    owner_id: UUID,
    stream_id: str,
    device_id: int,
    device_name: str,
    metric: str,
    metric_id: str,
    days: Iterable[date],
    zone: ZoneInfo,
    own: OwnNames,
    copies: Copies,
) -> None:
    wanted = sorted(day for day in set(days) if _whole_day_is_own(own, stream_id, day, zone))
    if not wanted:
        return
    column, as_stored = DAILY_ACTIVITY_QUANTITY_FIELDS[metric]
    params = {
        **who_is(owner_id),
        "metric_id": metric_id,
        "stream_id": stream_id,
        "zone": zone.key,
        "days": wanted,
    }
    # The longest day has 25 hours. A day at the edge of a span can be read twice, once
    # in part: its sum is the larger one.
    spans = [
        (first, last + timedelta(hours=26))
        for first, last in spans_of(datetime.combine(day, time(), zone) for day in wanted)
    ]
    sums: dict[date, float] = {}
    async for rows in rows_by_span(session, _DAY_SUMS, params, spans):
        for day, total in rows:
            sums[day] = max(total, sums.get(day, total))
    totals = {day: as_stored(total) for day, total in sums.items()}
    counted = sorted(day for day, total in totals.items() if total is not None)
    here = {"owner_id": str(owner_id), "device_id": device_id}
    one_span = [(wanted[0], wanted[-1])]
    async with copies.around(
        "daily_activity", "date", _THESE_DAYS, {**here, "days": wanted}, one_span
    ):
        if counted:
            await session.execute(
                text(
                    f"""
                    INSERT INTO daily_activity AS existing
                        (date, device_id, owner_id, source_id, {column})
                    SELECT sent.day, :device_id, CAST(:owner_id AS uuid), :source_id, sent.total
                      FROM unnest(CAST(:days AS date[]), CAST(:totals AS float8[]))
                           AS sent(day, total)
                    ON CONFLICT (date, device_id, owner_id) DO UPDATE
                    SET {column} = EXCLUDED.{column},
                        source_id = COALESCE(EXCLUDED.source_id, existing.source_id)
                    """
                ),
                {
                    **here,
                    "source_id": device_name,
                    "days": counted,
                    "totals": [float(totals[day]) for day in counted],
                },
            )
        empty = {**here, "days": sorted(set(wanted) - set(counted))}
        if empty["days"]:
            await session.execute(
                text(f"UPDATE daily_activity AS existing SET {column} = NULL WHERE {_THESE_DAYS}"),
                empty,
            )
            await session.execute(
                text(
                    "DELETE FROM daily_activity AS existing "
                    f"WHERE {_THESE_DAYS} AND {_NOTHING_LEFT}"
                ),
                empty,
            )


async def devices_by_stream(session: AsyncSession, owner_id: UUID) -> dict[str, tuple[int, str]]:
    devices = await session.execute(text("SELECT id, device_type FROM devices ORDER BY id DESC"))
    return {
        str(identity.resolve_apple_origin(owner_id, name).stream_id): (id_, name)
        for id_, name in devices.all()
    }


async def settle_upload(
    session: AsyncSession,
    *,
    owner_id: UUID,
    metric: str,
    raw_id: int,
    samples: Sequence[Any],
    observations: Sequence[Observation],
    last_batch: bool,
    keep_copies: bool = False,
    since_sent_again: Sequence[Observation] = (),
    counted_again: Sequence[Observation] = (),
    since_gone: Sequence[Observation] = (),
) -> None:
    """Make every reader see only the newest value of the records this upload holds.

    Call it in the transaction that wrote ``observations``, under the person's lock.
    ``since_sent_again`` are values of this upload that are stored under a later one. Of
    those, ``counted_again`` count for this upload's phone too from now on, and
    ``since_gone`` no longer count for it.
    """
    own = await own_names(session, owner_id, to_settle=True)
    sent = [
        obs
        for obs in observations
        if obs.provenance.phone_record_id
        and own.holds(str(obs.stream_id), obs.interval_start, obs.interval_end)
    ]
    held = [*sent, *since_sent_again]
    if not held or metric == HEART_RATE:
        return
    copies = Copies(session, owner_id, raw_id if keep_copies else None)
    replaced = await _replace_older_values(
        session, owner_id, metric, raw_id, samples, held, copies, own=own, last_batch=last_batch
    )
    replaced += [
        Replaced("", obs.interval_start, obs.interval_end, str(obs.stream_id)) for obs in since_gone
    ]
    gone = {id(obs) for obs in since_gone}
    sent = [*sent, *counted_again]
    if not replaced and not sent:
        return
    if not replaced and metric != SLEEP and metric not in DAILY_ACTIVITY_QUANTITY_FIELDS:
        return
    await settle_around(
        session,
        owner_id=owner_id,
        metric=metric,
        metric_id=held[0].metric_id,
        raw_id=raw_id,
        replaced=replaced,
        sent=sent,
        since_sent_again=[obs for obs in since_sent_again if id(obs) not in gone],
        own=own,
        copies=copies,
    )


async def settle_around(
    session: AsyncSession,
    *,
    owner_id: UUID,
    metric: str,
    metric_id: str,
    raw_id: int,
    replaced: Sequence[Replaced],
    sent: Sequence[Observation] = (),
    since_sent_again: Sequence[Observation] = (),
    own: OwnNames,
    copies: Copies,
) -> None:
    """The older tables, the nights and the day totals, where values changed."""
    devices = await devices_by_stream(session, owner_id)
    zone = (await saved_analytical_time(session, owner_id=owner_id)).zone
    older: dict[str, list[Replaced]] = defaultdict(list)
    for row in replaced:
        older[row.stream_id].append(row)
    touched: dict[str, list[Span]] = defaultdict(list)
    for obs in sent:
        touched[str(obs.stream_id)].append((obs.interval_start, obs.interval_end))
    for stream_id in sorted({*older, *touched}):
        if stream_id not in devices:
            continue
        device_id, device_name = devices[stream_id]
        spans = touched[stream_id] + [(row.start, row.end) for row in older[stream_id]]
        if metric == SLEEP:
            # A first import holds months of nights: each run of nights on its own.
            for first, last in _joined(spans):
                await _build_nights(
                    session,
                    owner_id,
                    stream_id,
                    device_id,
                    device_name,
                    (first, last),
                    raw_id,
                    copies,
                )
            continue
        # Without ids, a value that another device sent for the same moment took this one's
        # place among the values. The older table has a row for each device, and this one's
        # is still what the phone says.
        sent_here = {
            obs.interval_start for obs in since_sent_again if str(obs.stream_id) == stream_id
        }
        gone = [row for row in older[stream_id] if row.start not in sent_here]
        if gone:
            await _clear_older_table(session, owner_id, metric, metric_id, device_id, gone, copies)
        if metric in DAILY_ACTIVITY_QUANTITY_FIELDS:
            days = {start.astimezone(zone).date() for start, _ in spans}
            await _count_days(
                session,
                owner_id,
                stream_id,
                device_id,
                device_name,
                metric,
                metric_id,
                days,
                zone,
                own,
                copies,
            )


def _pieces(low: datetime, high: datetime) -> list[Span]:
    """A long span as pieces of half a year at most, which do not overlap."""
    pieces: list[Span] = []
    while high - low > timedelta(weeks=26):
        end = low + timedelta(weeks=26)
        pieces.append((low, end - timedelta(microseconds=1)))
        low = end
    return [*pieces, (low, high)]


def _joined(spans: Iterable[Span]) -> list[Span]:
    """Spans with less than two days between them, as one."""
    joined: list[Span] = []
    for start, end in sorted(spans):
        if joined and start - joined[-1][1] <= timedelta(days=2):
            joined[-1] = (joined[-1][0], max(joined[-1][1], end))
        else:
            joined.append((start, end))
    return joined


def _whole_day_is_own(own: OwnNames, stream_id: str, day: date, zone: ZoneInfo) -> bool:
    start = datetime.combine(day, time(), zone)
    return own.holds(stream_id, start, start + timedelta(days=1))


PHONE_DAY_COLUMNS = {
    definition.id: column
    for wire, (column, _) in DAILY_ACTIVITY_QUANTITY_FIELDS.items()
    if (definition := apple_wire_metric(wire)) is not None
}


async def phone_day_totals(
    session: AsyncSession,
    *,
    owner_id: UUID,
    metric_ids: Iterable[str],
    first: date,
    after_last: date,
    zone: ZoneInfo | None = None,
) -> dict[str, dict[str, dict[date, float]]]:
    """Settled calendar days by metric and phone, only where the name is its own."""
    columns = {key: PHONE_DAY_COLUMNS[key] for key in metric_ids if key in PHONE_DAY_COLUMNS}
    if not columns:
        return {}
    own = await own_names(session, owner_id)
    if not own.others:
        return {}
    if zone is None:
        zone = (await saved_analytical_time(session, owner_id=owner_id)).zone
    devices = {
        id_: stream_id
        for stream_id, (id_, _) in (await devices_by_stream(session, owner_id)).items()
        if stream_id in own.others
    }
    rows = await session.execute(
        text(
            """
            SELECT device_id, date, steps, distance_m, floors_climbed,
                   active_calories, total_calories, active_minutes
              FROM daily_activity
             WHERE owner_id = CAST(:owner_id AS uuid)
               AND date >= :first AND date < :after_last
             ORDER BY date
            """
        ),
        {"owner_id": str(owner_id), "first": first, "after_last": after_last},
    )
    totals: dict[str, dict[str, dict[date, float]]] = {}
    for row in rows.mappings():
        stream = devices.get(row["device_id"])
        day = row["date"]
        if stream is None or not _whole_day_is_own(own, stream, day, zone):
            continue
        for metric, column in columns.items():
            if row[column] is not None:
                totals.setdefault(metric, {}).setdefault(stream, {})[day] = row[column]
    return totals


async def phone_day_steps(
    session: AsyncSession, *, owner_id: UUID, first: date, after_last: date
) -> dict[str, list[tuple[date, int]]]:
    days = await phone_day_totals(
        session,
        owner_id=owner_id,
        metric_ids=["activity.steps"],
        first=first,
        after_last=after_last,
    )
    return {
        stream: [(day, int(steps)) for day, steps in values.items()]
        for stream, values in days.get("activity.steps", {}).items()
    }


# ── a new time zone ────────────────────────────────────────────────

_PHONE_DAYS = text(
    f"""
    SELECT DISTINCT existing.stream_id::text, existing.metric_id,
           (existing.interval_start AT TIME ZONE :zone)::date
      FROM {HELD} AS existing
     WHERE {_FROM_PHONE} AND existing.metric_id = ANY(CAST(:metric_ids AS text[]))
    """
)


async def time_zone_changed(session: AsyncSession, *, owner_id: UUID) -> None:
    """Days begin at another midnight for this person, and for whoever uses their zone.

    Call it in the transaction that saved the zone.
    """
    phones = await session.execute(text("SELECT owner_id FROM phone_record_owners ORDER BY 1"))
    for person in phones.scalars().all():
        if person != owner_id and (
            owner_id != DEFAULT_OWNER_ID
            or await default_repository.get(session, owner_id=person) is not None
        ):
            continue
        await _count_all_days_again(session, person)


async def _count_all_days_again(session: AsyncSession, owner_id: UUID) -> None:
    # Before the first read: an upload that is being settled still uses the old zone.
    await measurements.lock_quantity_projection_writer(
        session, owner_id=owner_id, metric="step_count"
    )
    metrics = {
        definition.id: wire
        for wire in DAILY_ACTIVITY_QUANTITY_FIELDS
        if (definition := apple_wire_metric(wire)) is not None
    }
    zone = (await saved_analytical_time(session, owner_id=owner_id)).zone
    days: dict[tuple[str, str], set[date]] = defaultdict(set)
    params = {**who_is(owner_id), "zone": zone.key, "metric_ids": sorted(metrics)}
    spans = await whole_history(session, "canonical_observations")
    async for rows in rows_by_span(session, _PHONE_DAYS, params, spans):
        for stream_id, metric_id, day in rows:
            days[stream_id, metric_id].add(day)
    devices = await devices_by_stream(session, owner_id)
    own = await own_names(session, owner_id, to_settle=True)
    for (stream_id, metric_id), counted in sorted(days.items()):
        if stream_id not in devices:
            continue
        device_id, device_name = devices[stream_id]
        metric = metrics[metric_id]
        column, _ = DAILY_ACTIVITY_QUANTITY_FIELDS[metric]
        stored = await session.execute(
            text(
                "SELECT date FROM daily_activity WHERE owner_id = CAST(:owner_id AS uuid) "
                f"AND device_id = :device_id AND {column} IS NOT NULL"
            ),
            {"owner_id": str(owner_id), "device_id": device_id},
        )
        await _count_days(
            session,
            owner_id,
            stream_id,
            device_id,
            device_name,
            metric,
            metric_id,
            counted | set(stored.scalars()),
            zone,
            own,
            Copies(session, owner_id, None),
        )


# ── a live upload ──────────────────────────────────────────────────

# Held shared by every upload from Android until it is stored, and alone for a moment by
# ``older_phone_uploads``: no upload may land unseen behind the place it has reached.
UPLOADS_LOCK = 753268


async def android_upload_begins(session: AsyncSession) -> None:
    """Call it before the upload gets its number in ``raw_ingestion_log``."""
    await session.execute(text(f"SELECT pg_advisory_xact_lock_shared({UPLOADS_LOCK})"))


async def remember_phone_owner(session: AsyncSession, owner_id: UUID) -> None:
    await session.execute(
        text(
            "INSERT INTO phone_record_owners (owner_id) VALUES (CAST(:owner_id AS uuid)) "
            "ON CONFLICT DO NOTHING"
        ),
        {"owner_id": str(owner_id)},
    )


async def settle_live_upload(
    session: AsyncSession,
    *,
    owner_id: UUID,
    metric: str,
    raw_id: int,
    samples: Sequence[Any],
    observations: Sequence[Observation],
    last_batch: bool,
) -> None:
    # An older value does not carry its record's id before its own upload is settled. So
    # this one waits its turn behind them, and leaves copies like them.
    caught_up = await session.execute(text("SELECT caught_up FROM phone_record_progress"))
    if not caught_up.scalar():
        return
    if observations:
        await remember_phone_owner(session, owner_id)
        await settle_upload(
            session,
            owner_id=owner_id,
            metric=metric,
            raw_id=raw_id,
            samples=samples,
            observations=observations,
            last_batch=last_batch,
        )
    # Also where nothing could be read: without a mark it looks like an older version's.
    await session.execute(
        text(
            "INSERT INTO phone_uploads_settled (raw_id, same_noted) VALUES (:raw_id, TRUE) "
            "ON CONFLICT DO NOTHING"
        ),
        {"raw_id": raw_id},
    )
