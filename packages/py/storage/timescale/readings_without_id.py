"""One reading, sent first without its id and later with it.

HealthSave before version 1.7.2 sent readings without the id Apple Health gives them.
When a newer version sends the same reading again it has the id, so the two rows did
not meet: both stayed and the reading counted twice. Here the row with the id counts.
The other one is not deleted, it becomes ``superseded``.

The same reading means the same person, metric, device stream and start, and an equal
value. A row that differs in one of them stays. So does a row from an Android phone, which
an older server stored without an id too: it is another phone's reading, not this one again.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

from contracts.observation import Observation
from normalization.fusion import AggregationScope
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from storage.timescale.android_uploads import sent_by_android
from storage.timescale.day_totals import supersede
from storage.timescale.history import rows_by_span, spans_of


def _single_reading(row: str) -> str:
    return f"""{row}.owner_id = CAST(:owner_id AS uuid)
           AND {row}.workspace_id = CAST(:workspace_id AS uuid)
           AND {row}.stream_id = ANY(CAST(:stream_ids AS uuid[]))
           AND {row}.metric_id = ANY(CAST(:metric_ids AS text[]))
           AND {row}.interval_start BETWEEN :span_start AND :span_end
           AND {row}.interval_start = ANY(CAST(:starts AS timestamptz[]))
           AND {row}.status = 'active'
           AND {row}.normalizer_id = 'apple_health'
           AND {row}.value_type = 'quantity'
           AND {row}.aggregation_scope = '{AggregationScope.INTERVAL_COMPONENT}'
           AND {row}.provenance->>'phone_record_id' IS NULL"""


_SENT_AGAIN_WITH_ID = text(
    f"""
    WITH without_id AS MATERIALIZED (
        SELECT older.id, older.interval_start, older.metric_id, older.stream_id,
               older.numeric_value, older.provenance->>'raw_payload_ref' AS upload
          FROM canonical_observations AS older
         WHERE {_single_reading("older")}
           AND older.source_record_uid IS NULL
    )
    SELECT DISTINCT without_id.id::text, without_id.interval_start, without_id.upload
      FROM without_id
      JOIN canonical_observations AS named
        ON named.stream_id = without_id.stream_id
       AND named.metric_id = without_id.metric_id
       AND named.interval_start = without_id.interval_start
       AND named.numeric_value = without_id.numeric_value
     WHERE {_single_reading("named")}
       AND named.source_record_uid IS NOT NULL
    """
)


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
        starts = sorted({obs.interval_start for obs in readings})
        twins = [
            row
            async for rows in rows_by_span(
                session,
                _SENT_AGAIN_WITH_ID,
                {
                    "owner_id": owner_id,
                    "workspace_id": workspace_id,
                    "stream_ids": sorted({str(obs.stream_id) for obs in readings}),
                    "metric_ids": sorted({obs.metric_id for obs in readings}),
                    "starts": starts,
                },
                spans_of(starts),
            )
            for row in rows
        ]
        android = await sent_by_android(session, (upload for _, _, upload in twins))
        replaced = [(id_, start) for id_, start, upload in twins if upload not in android]
        if replaced:
            await supersede(session, replaced)
