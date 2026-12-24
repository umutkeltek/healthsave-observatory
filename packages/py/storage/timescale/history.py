"""Read and change the big tables without locking all of history.

The big tables keep one part per week. PostgreSQL locks every part a statement
may touch, with each of its indexes, and keeps the locks until the transaction
ends. An UPDATE, a DELETE or a SELECT FOR UPDATE on the whole table touches every
part, whatever times it names: with ten years of history one such statement holds
2,600 locks, and a small server has room for about 8,000 in all.

So such a change is made in two steps: ``parts_holding`` finds the parts with the
rows and gives its own locks back, and the caller then names each part itself.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterable
from datetime import datetime, timedelta

from sqlalchemy import TextClause, text
from sqlalchemy.ext.asyncio import AsyncSession

Span = tuple[datetime, datetime]

_WEEKS_AT_ONCE = 26

_PART_RANGES = text(
    """
    SELECT range_start, range_end
      FROM timescaledb_information.chunks
     WHERE hypertable_schema = 'public' AND hypertable_name = :table_name
     ORDER BY range_start
    """
)


async def whole_history(session: AsyncSession, table: str) -> list[Span]:
    """The time a table covers, half a year at a time."""
    parts = (await session.execute(_PART_RANGES, {"table_name": table})).all()
    groups = [parts[i : i + _WEEKS_AT_ONCE] for i in range(0, len(parts), _WEEKS_AT_ONCE)]
    return [
        (group[0][0], max(end for _, end in group) - timedelta(microseconds=1)) for group in groups
    ]


def spans_of(times: Iterable[datetime]) -> list[Span]:
    """The given times as spans of half a year at most, without the long gaps."""
    spans: list[Span] = []
    for at in sorted(set(times)):
        if (
            spans
            and at - spans[-1][1] <= timedelta(weeks=2)
            and at - spans[-1][0] <= timedelta(weeks=_WEEKS_AT_ONCE)
        ):
            spans[-1] = (spans[-1][0], at)
        else:
            spans.append((at, at))
    return spans


async def rows_by_span(
    session: AsyncSession, statement: TextClause, params: dict, spans: list[Span]
) -> AsyncIterator[list]:
    """The rows of a read, span by span. It names ``:span_start`` and ``:span_end``.

    The locks of one span are given back before the next span is read.
    """
    for start, end in spans:
        # Rolling back is what gives the locks of the read back.
        attempt = await session.begin_nested()
        try:
            # A plan made for any time range would lock every part again.
            await session.execute(text("SET LOCAL plan_cache_mode = force_custom_plan"))
            result = await session.execute(
                statement, {**params, "span_start": start, "span_end": end}
            )
            rows = list(result.all())
        finally:
            await attempt.rollback()
        yield rows


async def parts_holding(
    session: AsyncSession,
    table: str,
    condition: str,
    params: dict,
    spans: list[Span],
    *,
    time_column: str = "time",
) -> list[str]:
    """Names of the parts with a row that meets ``condition``, oldest first.

    ``condition`` is SQL about the row, called ``existing``. A part is the table
    to name in the UPDATE that follows; it has the columns and indexes of ``table``.
    """
    search = text(
        f"""
        SELECT existing.tableoid::regclass::text, min(existing.{time_column})
          FROM {table} AS existing
         WHERE existing.{time_column} BETWEEN :span_start AND :span_end
           AND ({condition})
         GROUP BY 1
        """
    )
    found: dict[str, datetime] = {}
    async for rows in rows_by_span(session, search, params, spans):
        for name, first in rows:
            found[name] = min(first, found.get(name, first))
    return sorted(found, key=lambda name: found[name])
