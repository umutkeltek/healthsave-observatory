"""Read and change the big tables without locking all of history.

The big tables keep one part per week. PostgreSQL locks every part a statement
may touch, with each of its indexes, and keeps the locks until the transaction
ends. An UPDATE, a DELETE or a SELECT FOR UPDATE on the whole table touches every
part, whatever times it names: with ten years of history one such statement holds
2,600 locks, and a small server has room for about 8,000 in all.

So such a change is made in two steps: ``times_in_parts`` finds the parts with the
rows and gives its own locks back, and the caller then names each part itself.

Looking for the parts reads far back, which is slow while the disk is cold. The phone
waits 60 seconds for its answer, so a read nobody waits for steps aside meanwhile:
see ``nobody_waits``.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Iterable
from contextvars import ContextVar
from datetime import datetime, timedelta
from typing import NamedTuple

from sqlalchemy import TextClause, text
from sqlalchemy.ext.asyncio import AsyncSession

Span = tuple[datetime, datetime]

_WEEKS_AT_ONCE = 26

# Set in a task that fills a cache in the background: it lets the uploads go first.
nobody_waits: ContextVar[bool] = ContextVar("nobody_waits", default=False)
# Set in a task that changes rows in the background: its own searches do not count.
in_background: ContextVar[bool] = ContextVar("in_background", default=False)

LONGEST_STEP_ASIDE_SECONDS = 120.0
_QUIET_SECONDS = 1.0


class Searches:
    """The searches for parts that run now in this process."""

    def __init__(self) -> None:
        self._running = 0
        self._last_end = float("-inf")

    def __enter__(self) -> None:
        if not in_background.get():
            self._running += 1

    def __exit__(self, *_: object) -> None:
        if not in_background.get():
            self._running -= 1
            self._last_end = time.monotonic()

    def quiet(self) -> bool:
        # One upload searches table after table, with short gaps between them.
        return not self._running and time.monotonic() - self._last_end >= _QUIET_SECONDS


searches = Searches()


async def step_aside(patience: float = LONGEST_STEP_ASIDE_SECONDS) -> float:
    """Wait until no upload searches, for ``patience`` seconds at most. Gives what is left."""
    while patience > 0 and not searches.quiet():
        await asyncio.sleep(0.25)
        patience -= 0.25
    return patience


# A week at the very edge of the calendar can begin or end outside the years Python knows.
_PART_RANGES = text(
    """
    SELECT greatest(range_start, '0001-01-02 00:00+00'), least(range_end, '9999-12-31 00:00+00')
      FROM timescaledb_information.chunks
     WHERE hypertable_schema = 'public' AND hypertable_name = :table_name
     ORDER BY range_start
    """
)


_COMPRESSED_PARTS = text(
    """
    SELECT named.part
      FROM unnest(CAST(:parts AS text[])) AS named(part)
      JOIN timescaledb_information.chunks AS chunk
        ON to_regclass(format('%I.%I', chunk.chunk_schema, chunk.chunk_name))
           = CAST(named.part AS regclass)
     WHERE chunk.hypertable_schema = 'public' AND chunk.hypertable_name = :table_name
       AND chunk.is_compressed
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
    patience = LONGEST_STEP_ASIDE_SECONDS if nobody_waits.get() else 0.0
    for start, end in spans:
        patience = await step_aside(patience)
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


class Part(NamedTuple):
    """One week of a table, and the times of the first and the last row looked for in it."""

    name: str
    first: datetime
    last: datetime
    compressed: bool


async def times_in_parts(
    session: AsyncSession,
    table: str,
    condition: str,
    params: dict,
    spans: list[Span],
    *,
    time_column: str = "time",
) -> list[Part]:
    """The parts with a row that meets ``condition``, oldest first.

    ``condition`` is SQL about the row, called ``existing``. A part has the columns and
    indexes of ``table``.

    A change by the name of a compressed part finds no row and reports no error. It has to
    name the whole table. Then TimescaleDB unpacks every part in the time it names, so write
    ``first`` and ``last`` of this one part into the statement.
    """
    search = text(
        f"""
        SELECT existing.tableoid::regclass::text,
               min(existing.{time_column}), max(existing.{time_column})
          FROM {table} AS existing
         WHERE existing.{time_column} BETWEEN :span_start AND :span_end
           AND ({condition})
         GROUP BY 1
        """
    )
    found: dict[str, Span] = {}
    with searches:
        async for rows in rows_by_span(session, search, params, spans):
            for name, first, last in rows:
                before = found.get(name, (first, last))
                found[name] = (min(first, before[0]), max(last, before[1]))
    if not found:
        return []
    # Waits for a compression that is under way, and keeps a new one from starting.
    everyone = ", ".join(sorted(found))
    await session.execute(text(f"LOCK TABLE {everyone} IN ROW EXCLUSIVE MODE"))
    named = {"table_name": table, "parts": list(found)}
    compressed = set((await session.execute(_COMPRESSED_PARTS, named)).scalars().all())
    return sorted(
        (Part(name, *times, name in compressed) for name, times in found.items()),
        key=lambda part: part.first,
    )


async def parts_holding(
    session: AsyncSession,
    table: str,
    condition: str,
    params: dict,
    spans: list[Span],
    *,
    time_column: str = "time",
) -> list[str]:
    """Names to use in the UPDATE of the rows that meet ``condition``, oldest first.

    That is each part with such a row, or the whole table when one of them is compressed:
    see ``times_in_parts``.
    """
    parts = await times_in_parts(session, table, condition, params, spans, time_column=time_column)
    if any(part.compressed for part in parts):
        return [table]
    return [part.name for part in parts]
