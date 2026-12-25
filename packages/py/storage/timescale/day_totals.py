"""One total per day, whatever time zone the phone was in.

HealthSave sends one total per day and metric, and the total is named by the moment
of its midnight. After a flight the phone cuts the same day at another midnight, so
the day's new total does not meet the old one: both stayed and were added up. Here
the total that came last keeps the day. The other one is not deleted, it becomes
``superseded``.

An upload does not name its phone, only the phone's model. Totals of two models are
two phones, and neither replaces the other.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta
from itertools import groupby

from contracts.observation import Observation
from normalization.fusion import AggregationScope
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from storage.timescale.history import parts_holding, rows_by_span, spans_of

# The midnights of one day are at most this far apart, from UTC+14 to UTC-12.
_ONE_DAY_AROUND = timedelta(hours=26)

_SAME_DAY = f"""
    WITH totals AS (
        SELECT c.id, c.interval_start, c.source_id, c.stream_id, c.metric_id,
               day_total_date(c.interval_start, c.provenance) AS day,
               CASE WHEN pg_input_is_valid(c.provenance->>'raw_payload_ref', 'bigint')
                    THEN (c.provenance->>'raw_payload_ref')::bigint END AS raw_id
          FROM canonical_observations AS c
         WHERE c.owner_id = CAST(:owner_id AS uuid)
           AND c.workspace_id = CAST(:workspace_id AS uuid)
           AND c.metric_id = ANY(CAST(:metric_ids AS text[]))
           AND c.interval_start BETWEEN :span_start AND :span_end
           AND c.status = 'active'
           AND c.normalizer_id = 'apple_health'
           AND c.aggregation_scope = '{AggregationScope.OWNER_ALL_SOURCE_DAY_TOTAL}'
    ), counted AS (
        SELECT *, count(*) OVER (
                   PARTITION BY source_id, stream_id, metric_id, day
               ) AS totals_of_day
          FROM totals
         WHERE day = ANY(CAST(:days AS date[]))
    )
    SELECT id::text, interval_start, raw_id,
           concat_ws('|', source_id, stream_id, metric_id, day) AS day_key
      FROM counted
     WHERE totals_of_day > 1
     ORDER BY day_key
"""

_MODELS = text(
    """
    SELECT id, raw_payload->'device'->>'model'
      FROM raw_ingestion_log
     WHERE id = ANY(CAST(:raw_ids AS bigint[]))
    """
)


async def keep_one_total_per_day(
    session: AsyncSession, observations: Iterable[Observation]
) -> None:
    """Of the day totals just written, keep the last one of each day active."""
    sent: dict[tuple[str, str], list[Observation]] = defaultdict(list)
    for obs in observations:
        if (
            obs.aggregation_scope == AggregationScope.OWNER_ALL_SOURCE_DAY_TOTAL
            and obs.normalizer_id == "apple_health"
            and obs.provenance.local_date is not None
        ):
            sent[str(obs.owner_id), str(obs.workspace_id)].append(obs)
    for (owner_id, workspace_id), totals in sent.items():
        await _keep_last_totals(session, owner_id, workspace_id, totals)


async def _keep_last_totals(
    session: AsyncSession, owner_id: str, workspace_id: str, totals: list[Observation]
) -> None:
    same_day: dict[str, tuple[str, str, int | None, datetime]] = {}
    async for rows in rows_by_span(
        session,
        text(_SAME_DAY),
        {
            "owner_id": owner_id,
            "workspace_id": workspace_id,
            "metric_ids": sorted({obs.metric_id for obs in totals}),
            "days": sorted({obs.provenance.local_date for obs in totals}),
        },
        [
            (first - _ONE_DAY_AROUND, last + _ONE_DAY_AROUND)
            for first, last in spans_of(obs.interval_start for obs in totals)
        ],
    ):
        for id_, start, raw_id, day_key in rows:
            same_day[id_] = (day_key, id_, raw_id, start)
    if not same_day:
        return

    raw_ids = sorted({raw_id for _, _, raw_id, _ in same_day.values() if raw_id is not None})
    models = dict((await session.execute(_MODELS, {"raw_ids": raw_ids})).all())

    replaced: list[tuple[str, datetime]] = []
    for _, group in groupby(sorted(same_day.values()), key=lambda total: total[0]):
        last_of_phone: dict[str | None, tuple[int, datetime, str]] = {}
        for _, id_, raw_id, start in group:
            phone = models.get(raw_id)
            this = (raw_id or 0, start, id_)
            other = last_of_phone.get(phone)
            if other is None:
                last_of_phone[phone] = this
                continue
            last_of_phone[phone] = max(this, other)
            _, older_start, older_id = min(this, other)
            replaced.append((older_id, older_start))
    if replaced:
        await supersede(session, replaced)


async def supersede(session: AsyncSession, rows: list[tuple[str, datetime]]) -> None:
    """Rows, named by id and start, stop counting. They stay in the table."""
    named = {"ids": [id_ for id_, _ in rows], "starts": [start for _, start in rows]}
    this_row = (
        "existing.id = ANY(CAST(:ids AS uuid[])) "
        "AND existing.interval_start = ANY(CAST(:starts AS timestamptz[]))"
    )
    spans = spans_of(named["starts"])
    for part in await parts_holding(
        session,
        "canonical_observations",
        this_row,
        named,
        spans,
        time_column="interval_start",
    ):
        await session.execute(
            text(
                f"""
                UPDATE {part} AS existing SET status = 'superseded'
                 WHERE {this_row} AND existing.interval_start BETWEEN :low AND :high
                """
            ),
            {**named, "low": min(named["starts"]), "high": max(named["starts"])},
        )
