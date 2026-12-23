"""Keep what the app Health Auto Export sends, next to what HealthSave sends.

Every row goes to ``canonical_observations`` under its own source. Then the days
it touches are settled, so that each date shows one number:

* a day's total is the larger of the total the app sent and of what its hours
  or records add up to;
* finer rows win over one average for the day, sleep stages over a night's sums;
* a date HealthSave has too belongs to HealthSave.

Rows that lose become ``superseded``. The older tables have no such mark that
every reader looks at, so there the rows of this app's own device are written
again from the active ones. Rows of other devices are never touched.
"""

from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from json import dumps
from typing import TYPE_CHECKING, Any
from uuid import UUID

from contracts._base import DEFAULT_WORKSPACE_ID, Provenance
from contracts.observation import Observation, build_dedup_key
from normalization import identity
from normalization.apple import (
    NORMALIZER_ID,
    NORMALIZER_VERSION,
    _build_value,
    apple_wire_metric,
)
from normalization.fusion import AggregationScope
from normalization.health_auto_export import (
    PLUGIN_ID,
    SLEEP,
    SOURCE_LABEL,
    WORKOUTS,
    MappedBody,
    Row,
    is_summed,
    row_of_sum,
)
from normalization.mappers import (
    ACTIVITY_FIELDS,
    DAILY_ACTIVITY_QUANTITY_FIELDS,
    DEDICATED_TABLES,
)
from sqlalchemy import text

from storage.timescale import measurements, registry
from storage.timescale.observations import default_repository

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

ENDPOINT = "/api/v2/ingest/health-auto-export"
WHY_HEALTHSAVE_HAS_IT = "HealthSave sent this day too, and its data is used"

# The id every row from the HealthSave app carries (``server.api.ingest``).
HEALTHSAVE_SOURCE_ID = UUID("a9b1e7e0-0000-4000-8000-000000000001")

_DAY = timedelta(days=1)
_SLEEP_METRIC = "sleep.stage"
_WORKOUT_METRIC = "workout.session"
_DAY_TOTAL = AggregationScope.OWNER_ALL_SOURCE_DAY_TOTAL.value


@dataclass(frozen=True, slots=True)
class Stored:
    """One row of this app as the canonical store has it."""

    id: str
    metric_id: str
    kind: str
    wire: str
    label: str
    day: date
    start: datetime
    end: datetime
    value: float | None
    unit: str | None
    code: str | None
    details: dict[str, Any] | None
    active: bool
    request: int
    offset_minutes: int
    uid: str


# ── which rows count: pure ─────────────────────────────────────────


class _Spans:
    """Times already counted, joined and in order."""

    def __init__(self) -> None:
        self._starts: list[datetime] = []
        self._ends: list[datetime] = []

    def covers_part_of(self, row: Stored) -> bool:
        before = bisect_left(self._starts, row.end)
        return before > 0 and self._ends[before - 1] > row.start

    def add(self, rows: Iterable[Stored]) -> None:
        pairs = sorted(
            [*zip(self._starts, self._ends, strict=True), *((r.start, r.end) for r in rows)]
        )
        self._starts, self._ends = [], []
        for start, end in pairs:
            if self._ends and start <= self._ends[-1]:
                self._ends[-1] = max(self._ends[-1], end)
            else:
                self._starts.append(start)
                self._ends.append(end)


def add_up(parts: Sequence[Stored]) -> float:
    """A day's total from its hours, minutes or records, no moment counted twice.

    A watch and a phone both count the same walk. The device with the most is
    counted in full, another one only for times the first has nothing for.
    """
    groups: dict[tuple[str, str], list[Stored]] = defaultdict(list)
    for part in parts:
        groups[(part.kind, part.label)].append(part)
    ordered = sorted(
        groups.values(), key=lambda group: sum(row.value or 0 for row in group), reverse=True
    )
    if any(row.end <= row.start for row in ordered[0]):
        ordered = ordered[:1]
    counted = _Spans()
    total = 0.0
    for index, group in enumerate(ordered):
        fresh = [
            row
            for row in group
            if index == 0 or (row.end > row.start and not counted.covers_part_of(row))
        ]
        total += sum(row.value or 0 for row in fresh)
        counted.add(fresh)
    return round(total, 6)


def _newest(rows: Iterable[Stored]) -> Stored | None:
    return max(rows, key=lambda row: (row.request, row.start), default=None)


def _is_part(row: Stored) -> bool:
    return row.kind not in ("day", "sum")


def _active_of_date(rows: Sequence[Stored], summed: bool) -> list[Stored]:
    parts = [row for row in rows if _is_part(row)]
    sent = _newest(row for row in rows if row.kind == "day")
    if not summed:
        return parts or ([sent] if sent else [])
    added = _newest(row for row in rows if row.kind == "sum") if parts else None
    totals = [row for row in (sent, added) if row is not None]
    return parts + ([max(totals, key=lambda row: row.value or 0)] if totals else [])


def _night_of(row: Stored) -> date:
    return (row.start + timedelta(minutes=row.offset_minutes, hours=12)).date()


def _date_of(row: Stored) -> date:
    """The date a row is settled with. A stage after midnight belongs to the
    night it is part of, which began the day before."""
    if row.metric_id == _SLEEP_METRIC and row.kind != "night":
        return _night_of(row)
    return row.day


def _asleep(rows: Iterable[Stored]) -> tuple[timedelta, timedelta]:
    asleep = in_bed = timedelta()
    for row in rows:
        if row.code == "in_bed":
            in_bed += row.end - row.start
        elif row.code != "awake":
            asleep += row.end - row.start
    return asleep, in_bed


def _not_replaced(rows: Sequence[Stored]) -> list[Stored]:
    """Apple writes a night's stages anew when it corrects them. A stage of an
    earlier request that a later one covers is the old version."""
    kept: list[Stored] = []
    newer = {True: _Spans(), False: _Spans()}
    by_request: dict[int, list[Stored]] = defaultdict(list)
    for row in rows:
        by_request[row.request].append(row)
    for request in sorted(by_request, reverse=True):
        fresh = [
            row
            for row in by_request[request]
            if not newer[row.code == "in_bed"].covers_part_of(row)
        ]
        for in_bed, spans in newer.items():
            spans.add(row for row in fresh if (row.code == "in_bed") is in_bed)
        kept.extend(fresh)
    return kept


def _active_sleep(rows: Sequence[Stored]) -> list[Stored]:
    """One device's stages for a night; a night's sums only where there are none."""
    stages: dict[date, dict[str, list[Stored]]] = defaultdict(lambda: defaultdict(list))
    nights: dict[date, list[Stored]] = defaultdict(list)
    for row in rows:
        if row.kind == "night":
            nights[row.day].append(row)
        else:
            stages[_night_of(row)][row.label].append(row)
    active: list[Stored] = []
    taken = _Spans()
    for devices in stages.values():
        best = max((_not_replaced(own) for own in devices.values()), key=_asleep)
        active.extend(best)
        taken.add(best)
    for sent in nights.values():
        latest = max(row.request for row in sent)
        blocks = [row for row in sent if row.request == latest]
        if not any(taken.covers_part_of(row) for row in blocks):
            active.extend(blocks)
    return active


def active_rows(rows: Sequence[Stored]) -> list[Stored]:
    """The rows that count, before HealthSave is asked."""
    active: list[Stored] = []
    dates: dict[tuple[str, date], list[Stored]] = defaultdict(list)
    sleep: list[Stored] = []
    for row in rows:
        if row.metric_id == _WORKOUT_METRIC:
            active.append(row)
        elif row.metric_id == _SLEEP_METRIC:
            sleep.append(row)
        else:
            dates[(row.wire, row.day)].append(row)
    for (wire, _), of_date in dates.items():
        metric = apple_wire_metric(wire)
        active.extend(_active_of_date(of_date, metric is not None and is_summed(metric)))
    return active + _active_sleep(sleep)


# ── reading and writing the canonical rows ─────────────────────────

_ROWS_SQL = """
    SELECT id::text AS id, metric_id, source_record_uid AS uid, interval_start, interval_end,
           numeric_value, canonical_unit, code, value_json->'summary' AS details,
           status = 'active' AS active,
           COALESCE((provenance->>'raw_payload_ref')::bigint, 0) AS request,
           COALESCE((provenance->>'tz_offset_minutes')::int, 0) AS offset_minutes
      FROM canonical_observations
     WHERE owner_id = :owner_id AND workspace_id = :workspace_id AND source_id = :source_id
       AND metric_id = ANY(:metric_ids)
       AND interval_start >= :low AND interval_start <= :high
"""


def _stored(row: Any) -> Stored:
    kind, wire, day, _, label = row["uid"].split("|", 4)
    offset = row["offset_minutes"]
    return Stored(
        id=row["id"],
        metric_id=row["metric_id"],
        kind=kind,
        wire=wire,
        label=label,
        day=date.fromisoformat(day)
        if day
        else (row["interval_start"].astimezone(UTC) + timedelta(minutes=offset)).date(),
        start=row["interval_start"],
        end=row["interval_end"],
        value=row["numeric_value"],
        unit=row["canonical_unit"],
        code=row["code"],
        details=row["details"],
        active=row["active"],
        request=row["request"],
        offset_minutes=offset,
        uid=row["uid"],
    )


async def _rows(
    session: AsyncSession,
    owner_id: UUID,
    metric_ids: Iterable[str],
    low: datetime,
    high: datetime,
    *,
    extra: str = "",
) -> list[Stored]:
    result = await session.execute(
        text(_ROWS_SQL + extra),
        {
            "owner_id": str(owner_id),
            "workspace_id": str(DEFAULT_WORKSPACE_ID),
            "source_id": str(identity.source_uuid(owner_id, PLUGIN_ID)),
            "metric_ids": sorted(set(metric_ids)),
            "low": low,
            "high": high,
        },
    )
    return [_stored(row) for row in result.mappings()]


def _observation(row: Row, owner_id: UUID, provenance: Provenance) -> Observation:
    metric = apple_wire_metric(row.wire)
    assert metric is not None
    value, reason = _build_value(metric, row.sample)
    if value is None:
        raise ValueError(f"{row.name or row.wire}: {reason}")
    source_id = identity.source_uuid(owner_id, PLUGIN_ID)
    scope = (
        AggregationScope.OWNER_ALL_SOURCE_DAY_TOTAL
        if row.kind in ("day", "sum") and is_summed(metric)
        else AggregationScope.INTERVAL_COMPONENT
    )
    return Observation(
        owner_id=owner_id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        metric_id=metric.id,
        value=value,
        interval_start=row.start,
        interval_end=row.end,
        source_id=source_id,
        stream_id=identity.stream_id(owner_id, PLUGIN_ID, identity.normalize_origin(SOURCE_LABEL)),
        aggregation_scope=scope.value,
        source_record_uid=row.uid,
        provenance=provenance.model_copy(update={"tz_offset_minutes": row.offset_minutes}),
        # A row is only replaced by a later request when it carries this id
        # (see the upsert in ``storage.timescale.observations``).
        normalizer_id=NORMALIZER_ID,
        normalizer_version=NORMALIZER_VERSION,
        dedup_key=build_dedup_key(
            owner_id=owner_id,
            workspace_id=DEFAULT_WORKSPACE_ID,
            source_id=source_id,
            metric_id=metric.id,
            interval_start=row.start,
            interval_end=row.end,
            source_record_uid=row.uid,
        ),
    )


async def _set_status(
    session: AsyncSession, rows: Sequence[tuple[str, datetime]], status: str
) -> None:
    """Give rows, named by id and start, another status."""
    if rows:
        await session.execute(
            text(
                """
                UPDATE canonical_observations SET status = :status
                 WHERE id = ANY(CAST(:ids AS uuid[]))
                   AND interval_start >= :low AND interval_start <= :high
                """
            ),
            {
                "status": status,
                "ids": [id_ for id_, _ in rows],
                "low": min(start for _, start in rows),
                "high": max(start for _, start in rows),
            },
        )


# ── who owns a day ─────────────────────────────────────────────────

# ``mine`` is this app's row, ``theirs`` HealthSave's. A date is the phone's own.
# Days are compared as lists of days: a request can hold tens of thousands of
# rows, and comparing each with each of HealthSave's took minutes.
_LOSING_SQL = f"""
    WITH mine AS MATERIALIZED (
        SELECT id, metric_id, interval_start, interval_end, shift,
               CASE WHEN metric_id = '{_SLEEP_METRIC}'
                    THEN (interval_start AT TIME ZONE 'UTC' + shift + interval '12 hours')::date
                    ELSE COALESCE(NULLIF(split_part(source_record_uid, '|', 3), '')::date,
                                  (interval_start AT TIME ZONE 'UTC' + shift)::date)
               END AS on_day
          FROM (
            SELECT *,
                   make_interval(mins => COALESCE((provenance->>'tz_offset_minutes')::int, 0))
                       AS shift
              FROM canonical_observations
             WHERE owner_id = :owner_id AND workspace_id = :workspace_id
               AND source_id = :source_id AND status = 'active'
               AND metric_id = ANY(:metric_ids)
               AND interval_start >= :low AND interval_start <= :high
          ) own_rows
    ),
    theirs AS MATERIALIZED (
        SELECT metric_id, interval_start, interval_end, aggregation_scope, numeric_value
          FROM canonical_observations
         WHERE owner_id = :owner_id AND workspace_id = :workspace_id
           AND source_id = :healthsave_id AND status = 'active'
           AND metric_id = ANY(:metric_ids)
           AND interval_start >= CAST(:low AS timestamptz) - interval '2 days'
           AND interval_start <= CAST(:high AS timestamptz) + interval '2 days'
    ),
    their_days AS MATERIALIZED (
        SELECT DISTINCT theirs.metric_id, shifts.shift,
               (theirs.interval_start AT TIME ZONE 'UTC' + CASE
                    WHEN theirs.metric_id = '{_SLEEP_METRIC}'
                      OR theirs.metric_id = ANY(:summed_ids)
                         THEN shifts.shift + interval '12 hours'
                    ELSE shifts.shift
               END)::date AS on_day
          FROM theirs
          JOIN (SELECT DISTINCT metric_id, shift FROM mine) shifts USING (metric_id)
         WHERE theirs.metric_id <> '{_WORKOUT_METRIC}'
           AND (theirs.metric_id <> ALL(:summed_ids)
                OR (theirs.aggregation_scope = '{_DAY_TOTAL}' AND theirs.numeric_value > 0))
    )
    SELECT mine.id::text AS id, mine.interval_start
      FROM mine JOIN their_days USING (metric_id, shift, on_day)
     WHERE mine.metric_id <> '{_WORKOUT_METRIC}'
    UNION ALL
    SELECT mine.id::text, mine.interval_start
      FROM mine
     WHERE mine.metric_id = '{_WORKOUT_METRIC}'
       AND EXISTS (
           SELECT 1 FROM theirs
            WHERE theirs.metric_id = '{_WORKOUT_METRIC}'
              AND theirs.interval_start < mine.interval_end
              AND theirs.interval_end > mine.interval_start)
"""


def _summed_ids(metric_ids: Iterable[str]) -> list[str]:
    from contracts.ontology import REGISTRY

    return [m for m in metric_ids if (known := REGISTRY.get(m)) is not None and is_summed(known)]


async def _retire(
    session: AsyncSession, owner_id: UUID, metric_ids: Iterable[str], low: datetime, high: datetime
) -> set[str]:
    """Take back this app's rows for dates HealthSave has. Returns their ids."""
    wanted = sorted(set(metric_ids))
    result = await session.execute(
        text(_LOSING_SQL),
        {
            "owner_id": str(owner_id),
            "workspace_id": str(DEFAULT_WORKSPACE_ID),
            "source_id": str(identity.source_uuid(owner_id, PLUGIN_ID)),
            "healthsave_id": str(HEALTHSAVE_SOURCE_ID),
            "metric_ids": wanted,
            "summed_ids": _summed_ids(wanted),
            "low": low,
            "high": high,
        },
    )
    losing = [(row["id"], row["interval_start"]) for row in result.mappings()]
    await _set_status(session, losing, "superseded")
    return {id_ for id_, _ in losing}


async def lock_owner(session: AsyncSession, owner_id: UUID, *, shared: bool) -> None:
    """Both apps can send at the same moment. Without this neither would see
    the other's rows and both would count."""
    call = "pg_advisory_xact_lock_shared" if shared else "pg_advisory_xact_lock"
    await session.execute(
        text(f"SELECT {call}(hashtextextended(:key, 0))"), {"key": f"{PLUGIN_ID}:{owner_id}"}
    )


async def healthsave_writes(session: AsyncSession, observations: Sequence[Observation]) -> None:
    """Before HealthSave's rows go in. The first row of a new week makes the
    database lock the whole table. Whoever holds that and then waits for this
    lock, while the other app does it the other way round, waits for ever."""
    for obs in observations:
        if obs.source_id == HEALTHSAVE_SOURCE_ID:
            return await lock_owner(session, obs.owner_id, shared=True)


async def healthsave_wrote(session: AsyncSession, observations: Sequence[Observation]) -> None:
    """HealthSave's rows are in: this app's rows for the same dates step back."""
    theirs = [obs for obs in observations if obs.source_id == HEALTHSAVE_SOURCE_ID]
    if not theirs:
        return
    owner_id = theirs[0].owner_id
    used = await session.execute(
        text("SELECT plugin_id FROM sources WHERE owner_id = :owner_id AND plugin_id = :plugin_id"),
        {"owner_id": str(owner_id), "plugin_id": PLUGIN_ID},
    )
    if used.scalar() != PLUGIN_ID:
        return
    metric_ids = {obs.metric_id for obs in theirs}
    low = min(obs.interval_start for obs in theirs) - 2 * _DAY
    high = max(obs.interval_start for obs in theirs) + 2 * _DAY
    retired = await _retire(session, owner_id, metric_ids, low, high)
    if retired:
        rows = await _rows(session, owner_id, metric_ids, low, high)
        await _project(session, owner_id, [row for row in rows if row.id in retired])


# ── the older tables ───────────────────────────────────────────────


# The older tables carry the app's name, not our id for it. A total found by that
# id would move this app's plain dates a second time (``homeassistant._STEPS_TODAY``).
def _sample(row: Stored) -> dict[str, Any]:
    return {
        "date": row.start.isoformat(),
        "qty": row.value,
        "unit": row.unit,
        "source": SOURCE_LABEL,
    }


async def _project(session: AsyncSession, owner_id: UUID, touched: Sequence[Stored]) -> None:
    """Make the older tables hold exactly the active rows, for what was touched."""
    if not touched:
        return
    device_id = await measurements._get_or_create_device(session, SOURCE_LABEL)
    who = {"device_id": device_id, "owner_id": str(owner_id)}
    by_wire: dict[str, list[Stored]] = defaultdict(list)
    for row in touched:
        metric = apple_wire_metric(row.wire)
        if metric is not None and not (is_summed(metric) and _is_part(row)):
            by_wire[row.wire].append(row)
    # A wrist's and a body's temperature share a table, and one place in it
    # when both are a day's average. The body's is written last and stays.
    if {"wrist_temperature", "body_temperature"} & by_wire.keys():
        shared = by_wire.pop("body_temperature", []) + by_wire.pop("wrist_temperature", [])
        by_wire["wrist_temperature"] = by_wire["body_temperature"] = shared
    cleared: set[str] = set()
    for wire, rows in by_wire.items():
        metric = apple_wire_metric(wire)
        assert metric is not None
        low, high = min(row.start for row in rows), max(row.start for row in rows)
        if wire == SLEEP:
            await _project_sleep(session, owner_id, who, low, high)
            continue
        margin = 2 * _DAY if wire in DAILY_ACTIVITY_QUANTITY_FIELDS else timedelta()
        active = [
            row
            for row in await _rows(
                session,
                owner_id,
                [metric.id],
                low - margin,
                high + margin,
                extra=" AND status = 'active'",
            )
            if row.wire == wire and not (is_summed(metric) and _is_part(row))
        ]
        if wire in DAILY_ACTIVITY_QUANTITY_FIELDS:
            days = {row.day for row in rows}
            await _project_day_totals(
                session, owner_id, who, wire, days, [row for row in active if row.day in days]
            )
            continue
        table, column = "quantity_samples", "time"
        only = " AND metric_name = :wire"
        samples = [_sample(row) for row in active]
        if wire == WORKOUTS:
            table, column, only = "workouts", "start_time", ""
            samples = [
                {
                    **(row.details or {}),
                    "start": row.start.isoformat(),
                    "end": row.end.isoformat(),
                    "source": SOURCE_LABEL,
                }
                for row in active
            ]
        elif wire in DEDICATED_TABLES:
            table, only = DEDICATED_TABLES[wire]["table"], ""
        if table not in cleared:
            await session.execute(
                text(
                    f"DELETE FROM {table} WHERE device_id = :device_id AND owner_id = :owner_id"
                    f" AND {column} >= :low AND {column} <= :high{only}"
                ),
                {**who, "low": low, "high": high, **({"wire": wire} if only else {})},
            )
            if not only:
                cleared.add(table)
        if samples:
            await measurements._ingest_metric(session, device_id, wire, samples, owner_id=owner_id)


_DAILY_COLUMNS = sorted({*ACTIVITY_FIELDS.values(), "avg_hr", "max_hr"})


async def _project_day_totals(
    session: AsyncSession,
    owner_id: UUID,
    who: dict[str, Any],
    wire: str,
    days: set[date],
    active: Sequence[Stored],
) -> None:
    column, _ = DAILY_ACTIVITY_QUANTITY_FIELDS[wire]
    where = "device_id = :device_id AND owner_id = :owner_id AND date = ANY(:days)"
    params = {**who, "days": sorted(days)}
    await session.execute(text(f"UPDATE daily_activity SET {column} = NULL WHERE {where}"), params)
    if active:
        samples = [
            {**_sample(row), "date": row.day.isoformat(), "aggregation": "day_total"}
            for row in active
        ]
        await measurements._ingest_metric(
            session, who["device_id"], wire, samples, owner_id=owner_id
        )
    empty = " AND ".join(f"{name} IS NULL" for name in _DAILY_COLUMNS)
    await session.execute(text(f"DELETE FROM daily_activity WHERE {where} AND {empty}"), params)


async def _project_sleep(
    session: AsyncSession, owner_id: UUID, who: dict[str, Any], low: datetime, high: datetime
) -> None:
    low, high = low - _DAY / 2, high + _DAY / 2
    active = await _rows(
        session,
        owner_id,
        [_SLEEP_METRIC],
        low - 2 * _DAY,
        high + 2 * _DAY,
        extra=" AND status = 'active'",
    )
    samples = [
        {
            "startDate": row.start.isoformat(),
            "endDate": row.end.isoformat(),
            "value": (row.code or "").replace("_", " "),
            "source": SOURCE_LABEL,
        }
        for row in active
    ]
    window = {**who, "low": low, "high": high, "last": high + 3 * _DAY}
    mine = "device_id = :device_id AND owner_id = :owner_id"
    sessions = f"{mine} AND start_time >= :low AND start_time <= :high"
    await session.execute(
        text(
            f"DELETE FROM sleep_stages WHERE {mine} AND time >= :low AND time <= :last"
            f" AND session_id IN (SELECT id FROM sleep_sessions WHERE {sessions})"
        ),
        window,
    )
    await session.execute(text(f"DELETE FROM sleep_sessions WHERE {sessions}"), window)
    for row in measurements.sleep_session_rows(who["device_id"], samples):
        if low <= row["start"] <= high:
            segments = row.pop("segments")
            row["owner_id"] = str(owner_id)
            session_id = await measurements._upsert_sleep_session(session, row)
            await measurements._upsert_sleep_stages(
                session, who["device_id"], session_id, segments, owner_id=owner_id
            )


# ── one request ────────────────────────────────────────────────────


async def keep_request(session: AsyncSession, body: dict[str, Any], *, processed: bool) -> int:
    """The request as it came, without routes. Returns its number."""
    device_id = await measurements._get_or_create_device(session, SOURCE_LABEL)
    result = await session.execute(
        text(
            """
            INSERT INTO raw_ingestion_log
                (device_id, source_type, endpoint, raw_payload, processed)
            VALUES (:device_id, :source_type, :endpoint, CAST(:body AS jsonb), :processed)
            RETURNING id
            """
        ),
        {
            "device_id": device_id,
            "source_type": PLUGIN_ID,
            "endpoint": ENDPOINT,
            "body": dumps(body),
            "processed": processed,
        },
    )
    return int(result.scalar_one())


async def _settle(
    session: AsyncSession, owner_id: UUID, mapped: MappedBody, provenance: Provenance
) -> list[Stored]:
    """Settle the dates the request touched. Returns their rows, before HealthSave."""
    # A day more on both sides: after a journey an hour can belong to the next date.
    scope = {row.day + shift * _DAY for row in mapped.rows for shift in (-1, 0, 1)}
    low = min(row.start for row in mapped.rows) - 4 * _DAY
    high = max(row.start for row in mapped.rows) + 4 * _DAY
    metrics = {row.wire: apple_wire_metric(row.wire) for row in mapped.rows}
    ids = {metric.id for metric in metrics.values() if metric is not None}

    parts: dict[tuple[str, date], list[Stored]] = defaultdict(list)
    summed = _summed_ids(ids)
    if summed:
        for row in await _rows(session, owner_id, summed, low, high):
            if _is_part(row) and row.day in scope:
                parts[(row.wire, row.day)].append(row)
    sums = [
        row_of_sum(wire, day, rows[0].offset_minutes, add_up(rows), rows[0].unit)
        for (wire, day), rows in parts.items()
    ]
    await default_repository.insert_many(
        session, [_observation(row, owner_id, provenance) for row in sums]
    )

    # The choice is made with every row around, and changes only the dates in scope:
    # a night judged by the half of it that is in scope would pick another device.
    around = await _rows(session, owner_id, ids, low, high)
    counting = {row.id for row in active_rows(around)}
    rows = [row for row in around if _date_of(row) in scope]
    out = [(row.id, row.start) for row in rows if row.active and row.id not in counting]
    back = [(row.id, row.start) for row in rows if not row.active and row.id in counting]
    await _set_status(session, out, "superseded")
    await _set_status(session, back, "active")
    return rows


async def store(
    session: AsyncSession,
    *,
    owner_id: UUID,
    mapped: MappedBody,
    body: dict[str, Any],
    sdk_version: str,
) -> int:
    """Write one request in the caller's transaction. Returns how many rows count
    as stored; what HealthSave has too is added to ``mapped.left_out``."""
    await lock_owner(session, owner_id, shared=False)
    request = await keep_request(session, body, processed=True)
    if not mapped.rows and not mapped.stand_hours:
        return 0
    await registry.record_origins(
        session, owner_id=owner_id, plugin_id=PLUGIN_ID, origins=[SOURCE_LABEL]
    )
    beaten: set[str] = set()
    if mapped.rows:
        provenance = Provenance(
            source_plugin_id=PLUGIN_ID,
            sdk_version=sdk_version,
            captured_at=datetime.now(UTC),
            raw_payload_ref=str(request),
        )
        await default_repository.insert_many(
            session, [_observation(row, owner_id, provenance) for row in mapped.rows]
        )
        touched = await _settle(session, owner_id, mapped, provenance)
        retired = await _retire(
            session,
            owner_id,
            {row.metric_id for row in touched},
            min(row.start for row in touched),
            max(row.start for row in touched),
        )
        await _project(session, owner_id, touched)
        beaten = {row.uid for row in touched if row.id in retired and row.request == request}
        for row in mapped.rows:
            if row.uid in beaten:
                mapped.leave_out(row.name, WHY_HEALTHSAVE_HAS_IT)
    if mapped.stand_hours:
        await measurements._ingest_metric(
            session,
            await measurements._get_or_create_device(session, SOURCE_LABEL),
            "activity_summaries",
            [
                {"date": day.isoformat(), "appleStandHours": hours, "source": SOURCE_LABEL}
                for day, hours in mapped.stand_hours.items()
            ],
            owner_id=owner_id,
        )
    return len(mapped.rows) - len(beaten) + len(mapped.stand_hours)


# ── when it last arrived ───────────────────────────────────────────


async def day_totals_received_at(session: AsyncSession, owner_id: UUID) -> dict[str, datetime]:
    """When each day total that counts now came in, for metrics whose newest
    total is from this app. Its requests leave no HealthSave sync receipt."""
    wires = {
        metric.id: wire
        for wire in DAILY_ACTIVITY_QUANTITY_FIELDS
        if (metric := apple_wire_metric(wire)) is not None
    }
    result = await session.execute(
        text(
            """
            SELECT metric_id, received_at
              FROM (SELECT DISTINCT ON (metric_id) metric_id, source_id,
                           (provenance->>'captured_at')::timestamptz AS received_at
                      FROM canonical_observations
                     WHERE owner_id = CAST(:owner_id AS UUID) AND workspace_id = :workspace_id
                       AND metric_id = ANY(:metric_ids) AND status = 'active'
                       AND aggregation_scope = :scope
                       AND interval_start >= now() - interval '2 days'
                     ORDER BY metric_id, interval_start DESC) AS newest
             WHERE source_id = :source_id AND received_at IS NOT NULL
            """
        ),
        {
            "owner_id": str(owner_id),
            "workspace_id": str(DEFAULT_WORKSPACE_ID),
            "metric_ids": sorted(wires),
            "scope": AggregationScope.OWNER_ALL_SOURCE_DAY_TOTAL.value,
            "source_id": str(identity.source_uuid(owner_id, PLUGIN_ID)),
        },
    )
    return {wires[metric_id]: received_at for metric_id, received_at in result.all()}
