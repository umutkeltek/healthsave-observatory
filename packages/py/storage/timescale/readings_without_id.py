"""One reading, sent first without its id and later with it.

HealthSave before version 1.7.2 sent readings without the id Apple Health gives them.
When a newer version sends the same reading again it has the id, so the two rows did
not meet: both stayed and the reading counted twice. Here the row with the id counts.
The other one is not deleted, it becomes ``superseded``.

Only a reading that has just come in replaces an older one. Both have the same person,
metric, device stream and start, and an equal value. The rest is decided so:

* An equal end wins. Two readings can start together and end at different times: then each
  has its own older row, and the other one stays however often one of them is sent again.
* HealthSave did not tell the end of these readings before 1.7.2, so such a row ends where
  it starts. It is the same reading when no other row without an id starts there too. If one
  does, nobody knows which of them it is, and both stay.
* A reading that another app wrote is another reading.
* An older server stored readings from an Android phone without an id too. Such a row is
  another phone's reading, not this one again. So only a row that an iPhone surely sent is
  replaced, and a row whose kept upload is gone or has another form stays.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any

from contracts.observation import Observation
from normalization.fusion import AggregationScope
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from storage.timescale.android_uploads import readings_from_old_iphone_app
from storage.timescale.history import rows_by_span, spans_of, times_in_parts


def _single_reading(row: str) -> str:
    return f"""{row}.owner_id = CAST(:owner_id AS uuid)
           AND {row}.workspace_id = CAST(:workspace_id AS uuid)
           AND {row}.stream_id = ANY(CAST(:stream_ids AS uuid[]))
           AND {row}.metric_id = ANY(CAST(:metric_ids AS text[]))
           AND {row}.interval_start BETWEEN :span_start AND :span_end
           AND {row}.interval_start = ANY(CAST(:starts AS timestamptz[]))
           AND {row}.normalizer_id = 'apple_health'
           AND {row}.value_type = 'quantity'
           AND {row}.aggregation_scope = '{AggregationScope.INTERVAL_COMPONENT}'
           AND {row}.provenance->>'phone_record_id' IS NULL"""


# A row that is switched off already still tells that its reading had an older row.
_OLDER_ROWS = text(
    f"""
    WITH without_id AS MATERIALIZED (
        SELECT older.id, older.interval_start, older.interval_end, older.metric_id,
               older.stream_id, older.numeric_value, older.status = 'active' AS counts,
               older.provenance->>'writer_bundle_id' AS writer,
               older.provenance->>'raw_payload_ref' AS upload
          FROM canonical_observations AS older
         WHERE {_single_reading("older")}
           AND older.source_record_uid IS NULL
    )
    SELECT named.dedup_key, named.interval_end AS reading_end,
           named.provenance->>'writer_bundle_id' AS reading_writer,
           without_id.id::text, without_id.metric_id,
           without_id.interval_start, without_id.interval_end,
           without_id.stream_id::text, without_id.counts, without_id.writer, without_id.upload
      FROM without_id
      JOIN canonical_observations AS named
        ON named.stream_id = without_id.stream_id
       AND named.metric_id = without_id.metric_id
       AND named.interval_start = without_id.interval_start
       AND named.numeric_value = without_id.numeric_value
     WHERE {_single_reading("named")}
       AND named.status = 'active'
       AND named.source_record_uid IS NOT NULL
       AND named.dedup_key = ANY(CAST(:sent AS text[]))
    """
)


def _same_reading(older: Sequence[Any]) -> list[Any]:
    """Of the older rows with one reading's start and value, those that are this reading."""
    equal = [row for row in older if row.interval_end == row.reading_end]
    if equal:
        return equal
    if len(older) == 1 and older[0].interval_end == older[0].interval_start:
        return list(older)
    return []


async def _older_rows(
    session: AsyncSession, owner_id: str, workspace_id: str, readings: list[Observation]
) -> list[Any]:
    """The rows without an id that still count and are one of these readings."""
    writers = {
        (obs.dedup_key, obs.interval_start): obs.provenance.writer_bundle_id for obs in readings
    }
    params = {
        "owner_id": owner_id,
        "workspace_id": workspace_id,
        "stream_ids": sorted({str(obs.stream_id) for obs in readings}),
        "metric_ids": sorted({obs.metric_id for obs in readings}),
        "starts": sorted({obs.interval_start for obs in readings}),
        "sent": sorted({obs.dedup_key for obs in readings}),
    }
    of_reading: dict[tuple[str, datetime], list[Any]] = defaultdict(list)
    async for rows in rows_by_span(session, _OLDER_ROWS, params, spans_of(params["starts"])):
        for row in rows:
            of_reading[row.dedup_key, row.interval_start].append(row)
    found = {
        row.id: row
        for reading, older in of_reading.items()
        if reading in writers
        for row in _same_reading(older)
        if row.counts and row.writer in (None, row.reading_writer, writers[reading])
    }
    return list(found.values())


_UNPACK_LIMIT = text(
    """
    SELECT setting FROM pg_settings
     WHERE name = 'timescaledb.max_tuples_decompressed_per_dml_transaction'
    """
)
_SET_UNPACK_LIMIT = text(
    """
    SELECT set_config('timescaledb.max_tuples_decompressed_per_dml_transaction', :rows, true)
    """
)
_AS_READ = """existing.owner_id = CAST(:owner_id AS uuid)
   AND existing.metric_id = :metric_id
   AND existing.id = ANY(CAST(:ids AS uuid[]))
   AND existing.interval_start = ANY(CAST(:starts AS timestamptz[]))
   AND EXISTS (
    SELECT 1
      FROM unnest(CAST(:ids AS uuid[]), CAST(:starts AS timestamptz[]),
                  CAST(:streams AS uuid[]), CAST(:uploads AS text[]))
           AS older(id, start, stream, upload)
     WHERE existing.id = older.id
       AND existing.interval_start = older.start
       AND existing.stream_id = older.stream
       AND existing.provenance->>'raw_payload_ref' = older.upload)"""


async def _switch_off(
    session: AsyncSession, owner_id: str, metric_id: str, rows: list[Any]
) -> None:
    """These rows of one metric stop counting, if they are still what was read.

    Without an id a row belongs to the watch that sent it last. Another upload can give it
    to another watch after it was read here; then it is no longer this reading.
    """

    def named(rows: list[Any]) -> dict[str, Any]:
        return {
            "owner_id": owner_id,
            "metric_id": metric_id,
            "ids": [row.id for row in rows],
            "starts": [row.interval_start for row in rows],
            "streams": [row.stream_id for row in rows],
            "uploads": [row.upload for row in rows],
        }

    weeks = await times_in_parts(
        session,
        "canonical_observations",
        _AS_READ,
        named(rows),
        spans_of(row.interval_start for row in rows),
        time_column="interval_start",
    )
    # A compressed week can hold more rows than TimescaleDB unpacks for one statement by
    # default. The writes that follow in this upload keep that limit.
    limit = None
    if any(week.compressed for week in weeks):
        limit = (await session.execute(_UNPACK_LIMIT)).scalar()
    if limit is not None:
        await session.execute(_SET_UNPACK_LIMIT, {"rows": "0"})
    for week in weeks:
        await session.execute(
            text(
                f"""
                UPDATE {"canonical_observations" if week.compressed else week.name} AS existing
                   SET status = 'superseded'
                 WHERE {_AS_READ}
                   AND existing.status = 'active'
                   AND existing.source_record_uid IS NULL
                   AND existing.interval_start BETWEEN TIMESTAMPTZ '{week.first.isoformat()}'
                                                   AND TIMESTAMPTZ '{week.last.isoformat()}'
                """
            ),
            named([row for row in rows if week.first <= row.interval_start <= week.last]),
        )
    if limit is not None:
        await session.execute(_SET_UNPACK_LIMIT, {"rows": limit})


async def count_each_reading_once(
    session: AsyncSession, observations: Iterable[Observation]
) -> None:
    """Of the readings just written, a row with an id replaces its twin without one."""
    sent: dict[tuple[str, str], list[Observation]] = defaultdict(list)
    for obs in observations:
        if (
            obs.normalizer_id == "apple_health"
            and obs.value.type == "quantity"
            and obs.aggregation_scope == AggregationScope.INTERVAL_COMPONENT
            and obs.stream_id is not None
            and obs.source_record_uid is not None
            and obs.provenance.phone_record_id is None
        ):
            sent[str(obs.owner_id), str(obs.workspace_id)].append(obs)
    for (owner_id, workspace_id), readings in sent.items():
        older = await _older_rows(session, owner_id, workspace_id, readings)
        iphone = await readings_from_old_iphone_app(session, (row.upload for row in older))
        replaced: dict[str, list[Any]] = defaultdict(list)
        for row in older:
            if row.upload in iphone:
                replaced[row.metric_id].append(row)
        for metric_id, rows in replaced.items():
            await _switch_off(session, owner_id, metric_id, rows)
