"""Which calendar day a reading counts for, in the person's own time zone.

Readings follow the analytical day. A daily total the phone already dated keeps
that date, whatever the day boundary is, and so does a value a watch gives once
a day (``CALENDAR_DAY_METRICS``).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import date, datetime

from contracts.aggregation import AggregationScope
from contracts.analytical_time import (
    AnalyticalTime,
    analytical_day,
    analytical_window,
    day_boundary_for,
    day_total_day,
    day_total_window,
)
from normalization.fusion import preferred_read_scope

AnalyticalTimeReader = Callable[[], Awaitable[AnalyticalTime]]


async def unsaved_analytical_time() -> AnalyticalTime:
    return AnalyticalTime()


def reads_day_totals(metric_id: str) -> bool:
    return preferred_read_scope(metric_id) != AggregationScope.INTERVAL_COMPONENT


def metric_time(metric_id: str, time_basis: AnalyticalTime) -> AnalyticalTime:
    """The person's time with the day boundary this metric follows."""
    boundary = day_boundary_for(metric_id, time_basis.day_boundary_minutes)
    return replace(time_basis, day_boundary_minutes=boundary)


def metric_window(
    metric_id: str, first: date, after_last: date, time_basis: AnalyticalTime
) -> tuple[datetime, datetime]:
    """UTC bounds of the metric's days from ``first`` until ``after_last``."""
    window = day_total_window if reads_day_totals(metric_id) else analytical_window
    return window(first, after_last, metric_time(metric_id, time_basis))


def metric_day(metric_id: str, instant: datetime, time_basis: AnalyticalTime) -> date:
    day_of = day_total_day if reads_day_totals(metric_id) else analytical_day
    return day_of(instant, metric_time(metric_id, time_basis))
