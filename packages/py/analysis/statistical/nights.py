"""Hours slept per night, from the stage intervals one device sent.

The same reading of the intervals as the Sleep page (``apps/web/app/lib/sleep.ts``):
four hours without data start a new sleep, overlapping intervals count once, and
minutes a device also calls "awake" are not sleep.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta

from contracts.analytical_time import AnalyticalTime, sleep_day

_ASLEEP = frozenset({"asleep", "asleep_unspecified", "core", "deep", "rem", "light"})
_NEW_SLEEP_AFTER = timedelta(hours=4)
_LONGEST_INTERVAL = timedelta(hours=24)
_SHORTEST_NIGHT_MINUTES = 60.0

Interval = tuple[datetime, datetime, str]


def _asleep_minutes(intervals: list[Interval]) -> float:
    edges = sorted({at for start, end, _ in intervals for at in (start, end)})
    minutes = 0.0
    for start, end in zip(edges, edges[1:], strict=False):
        now = {stage for first, last, stage in intervals if first <= start and last >= end}
        if now & _ASLEEP and "awake" not in now:
            minutes += (end - start).total_seconds() / 60
    return minutes


def minutes_asleep_by_day(
    intervals: Iterable[Interval], time_basis: AnalyticalTime
) -> dict[date, float]:
    """Minutes asleep, on the day the sleep ended. The longest sleep of a day wins."""
    # In UTC: two times in the same local zone subtract by the clock on the wall,
    # which is an hour off in the night it changes.
    in_utc = ((start.astimezone(UTC), end.astimezone(UTC), s) for start, end, s in intervals)
    kept = sorted(
        (start, end, stage.strip().lower().replace(" ", "_").replace("-", "_"))
        for start, end, stage in in_utc
        if timedelta(0) < end - start <= _LONGEST_INTERVAL
    )
    sleeps: list[list[Interval]] = []
    last_end: datetime | None = None
    for interval in kept:
        if last_end is None or interval[0] - last_end >= _NEW_SLEEP_AFTER:
            sleeps.append([])
            last_end = interval[1]
        sleeps[-1].append(interval)
        last_end = max(last_end, interval[1])

    by_day: dict[date, float] = {}
    for sleep in sleeps:
        minutes = _asleep_minutes(sleep)
        if minutes < _SHORTEST_NIGHT_MINUTES:
            continue
        day = sleep_day(max(end for _, end, _ in sleep), time_basis)
        by_day[day] = max(minutes, by_day.get(day, 0.0))
    return by_day


__all__ = ["Interval", "minutes_asleep_by_day"]
