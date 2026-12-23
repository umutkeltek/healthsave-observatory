"""Trend analysis - linear regression over injected daily aggregates.

Statistical machinery (regression, sufficiency gates, day coercion) stays here;
the caller owns the storage-backed daily-value fetcher.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from contracts.analytical_time import AnalyticalTime, analytical_day, analytical_window

from ..types import Trend
from .gates import MINIMUM_DATA_REQUIREMENTS
from .metric_days import AnalyticalTimeReader, unsaved_analytical_time

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    DailyValueFetcher = Callable[[str, datetime, datetime, AnalyticalTime], Awaitable[list[Any]]]

_SUPPORTED_METRICS = frozenset({"heart_rate", "hrv"})
_SIGNIFICANCE_P = 0.05
_HIGH_CONFIDENCE_P = 0.01


class TrendAnalyzer:
    """Detect multi-day/multi-week trends via linear regression."""

    def __init__(
        self,
        fetch_daily_values: DailyValueFetcher,
        *,
        analytical_time: AnalyticalTimeReader = unsaved_analytical_time,
    ) -> None:
        self._fetch_daily_values = fetch_daily_values
        self._analytical_time = analytical_time

    async def analyze(
        self, metric: str, days: int = 30, *, now: datetime | None = None
    ) -> Trend | None:
        """Return a significant trend for ``metric`` over the window, or None.

        Phase 2b supports ``heart_rate`` and ``hrv``.
        """
        if metric not in _SUPPORTED_METRICS:
            raise ValueError(f"Unsupported trend metric: {metric}")

        time_basis = await self._analytical_time()
        today = analytical_day(now or datetime.now(tz=UTC), time_basis)
        start, end = analytical_window(today - timedelta(days=days), today, time_basis)

        rows = await self._fetch_daily_values(metric, start, end, time_basis)

        if not _has_sufficient_data(rows):
            return None

        points = _regression_points(rows)
        if len(points) < 2:
            return None

        # Deferred import keeps module import cheap for users who keep trend
        # analysis disabled, while still using SciPy for the actual math.
        from scipy.stats import linregress

        x_values = [point[0] for point in points]
        y_values = [point[1] for point in points]
        result = linregress(x_values, y_values)

        if result.pvalue >= _SIGNIFICANCE_P or result.slope == 0:
            return None

        return Trend(
            metric=metric,
            slope=float(result.slope),
            direction="up" if result.slope > 0 else "down",
            period_days=days,
            days_with_data=len({day for day, _ in points}),
            p_value=float(result.pvalue),
            confidence="high" if result.pvalue < _HIGH_CONFIDENCE_P else "medium",
        )


def _has_sufficient_data(rows: list[Any]) -> bool:
    requirements = MINIMUM_DATA_REQUIREMENTS["trend_analysis"]
    days_with_data = {
        _coerce_day(row.day)
        for row in rows
        if getattr(row, "value", None) is not None and getattr(row, "day", None) is not None
    }
    return (
        len(rows) >= requirements["min_observations"]
        and len(days_with_data) >= requirements["min_days"]
    )


def _regression_points(rows: list[Any]) -> list[tuple[int, float]]:
    usable = [
        (_coerce_day(row.day), float(row.value))
        for row in rows
        if getattr(row, "value", None) is not None and getattr(row, "day", None) is not None
    ]
    usable.sort(key=lambda item: item[0])
    if not usable:
        return []
    first_day = usable[0][0]
    return [((day - first_day).days, value) for day, value in usable]


def _coerce_day(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))
