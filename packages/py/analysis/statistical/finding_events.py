"""One line per event outside the usual range, for text the server writes itself.

The check stores one row per unusual reading; the Findings page joins them into
one card per event (``apps/web/app/lib/findingGroups.ts``). A message is written
where no browser runs, so the same rule stands here in Python. The rule is one:
both sides are tested against ``tests/fixtures/finding_events.json``, and a
change on one side alone fails there.

Pure: rows in, events out, no database and no clock.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from .finding_cards import metric_name, metric_unit

NIGHT_STARTS = 21
NIGHT_ENDS = 8

_CATALOG_ID = {
    "heart_rate": "vital.heart_rate",
    "hrv": "vital.hrv_sdnn",
    "resting_heart_rate": "vital.resting_heart_rate",
}
_WITH_UNIT = frozenset(
    {"vital.heart_rate", "vital.hrv_sdnn", "vital.hrv_rmssd", "vital.resting_heart_rate"}
)


class StoredWarning(Protocol):
    @property
    def id(self) -> int: ...
    @property
    def metric(self) -> str | None: ...
    @property
    def structured_data(self) -> dict[str, Any]: ...
    @property
    def created_at(self) -> datetime: ...


@dataclass(frozen=True, slots=True)
class FindingEvent:
    """Readings of one signal, on one side of the usual range, on days in a row."""

    finding_id: int  # the strongest reading, which the event is named after
    metric: str
    claim: str
    first_day: date | None
    last_day: date | None
    reading_ids: tuple[int, ...]  # oldest reading first
    first_stored_at: tuple[datetime, ...]  # when each of them was first known
    stored_at: datetime


@dataclass(frozen=True, slots=True)
class _Reading:
    id: int
    metric: str
    stored_metric: str | None
    magnitude: float
    down: bool
    at: datetime | None
    day: date | None
    night: bool
    value: float | None
    low: float | None
    high: float | None
    created_at: datetime
    first_stored_at: datetime


@dataclass(frozen=True, slots=True)
class _Day:
    day: date | None
    lead: _Reading
    readings: tuple[_Reading, ...]


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _instant(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _reading(row: StoredWarning, zone: ZoneInfo) -> _Reading:
    data = row.structured_data or {}
    context = data.get("context") if isinstance(data.get("context"), dict) else {}
    stored = row.metric if row.metric is not None else data.get("metric")
    metric = _CATALOG_ID.get(str(stored or ""), str(stored or ""))
    at = _instant(data.get("detected_at"))
    local = at.astimezone(zone) if at is not None else None
    day = local.date() if local is not None else None
    # A resting heart rate is one value for the whole day, whatever its stored hour.
    night = (
        metric != "vital.resting_heart_rate"
        and local is not None
        and (local.hour >= NIGHT_STARTS or local.hour < NIGHT_ENDS)
    )
    if night and local is not None and day is not None and local.hour >= NIGHT_STARTS:
        day += timedelta(days=1)
    mean, spread = _finite(context.get("baseline_mean")), _finite(context.get("baseline_stddev"))
    known = mean is not None and spread is not None
    return _Reading(
        id=row.id,
        metric=metric,
        stored_metric=row.metric,
        magnitude=_finite(data.get("magnitude")) or 0.0,
        down=data.get("direction") == "down",
        at=at,
        day=day,
        night=night,
        value=_finite(context.get("value")),
        low=mean - spread if known else None,
        high=mean + spread if known else None,
        created_at=row.created_at,
        first_stored_at=row.created_at,
    )


def _once(readings: Iterable[_Reading]) -> list[_Reading]:
    """The regular check and the daily brief can both store the same reading: the
    newest row stands for it, and it keeps the time it was first stored."""
    kept: dict[Any, _Reading] = {}
    for reading in sorted(readings, key=lambda item: item.created_at, reverse=True):
        key = reading.id if reading.at is None else (reading.metric, reading.at, reading.down)
        newer = kept.get(key)
        if newer is None:
            kept[key] = reading
        else:
            kept[key] = _Reading(
                **{
                    name: getattr(newer, name)
                    for name in _Reading.__slots__
                    if name != "first_stored_at"
                },
                first_stored_at=min(newer.first_stored_at, reading.first_stored_at),
            )
    return list(kept.values())


def _strongest(readings: Iterable[_Reading]) -> _Reading:
    best: _Reading | None = None
    for reading in readings:
        if best is None or abs(reading.magnitude) > abs(best.magnitude):
            best = reading
    assert best is not None
    return best


def _events(readings: list[_Reading]) -> list[list[_Day]]:
    days: dict[Any, list[_Reading]] = {}
    for reading in readings:
        key = (reading.metric, reading.day if reading.day is not None else reading.id)
        days.setdefault(key, []).append(reading)
    ordered = sorted(
        (_Day(items[0].day, _strongest(items), tuple(items)) for items in days.values()),
        key=lambda item: item.day or date.min,
    )
    events: list[list[_Day]] = []
    running: dict[tuple[str, bool], list[_Day]] = {}
    for item in ordered:
        track = (item.lead.metric, item.lead.down)
        event = running.get(track)
        last = event[-1].day if event else None
        if event and last and item.day == last + timedelta(days=1):
            event.append(item)
        else:
            running[track] = [item]
            events.append(running[track])
    return events


def _fixed(value: float, digits: int) -> str:
    """The digits a browser's ``toFixed`` prints: a tie goes away from zero."""
    return str(Decimal(value).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))


def _with_unit(text: str, metric: str) -> str:
    unit = metric_unit(metric) if metric in _WITH_UNIT else None
    return f"{text} {unit}" if unit else text


def day_text(day: date) -> str:
    return f"{day:%b} {day.day}"


def _claim(event: list[_Day]) -> str:
    lead = _strongest(item.lead for item in event)
    name = re.sub(r" \([^)]*\)$", "", metric_name(lead.stored_metric, start=True))
    if lead.value is None or lead.low is None or lead.high is None:
        return f"{name} was {'below' if lead.down else 'above'} your usual range."
    digits = 1 if _fixed(lead.low, 0) == _fixed(lead.high, 0) else 0
    values = [
        reading.value
        for item in event
        for reading in item.readings
        if reading.down == lead.down and reading.value is not None
    ]
    value = _with_unit(_fixed(min(values) if lead.down else max(values), digits), lead.metric)
    usual = (
        f"Your usual range is {_fixed(lead.low, digits)} to "
        f"{_with_unit(_fixed(lead.high, digits), lead.metric)}."
    )
    first, last = event[0].day, event[-1].day
    if first is None or last is None:
        return f"{name} was {value}. {usual}"
    night = all(item.lead.night for item in event)
    if len(event) == 1:
        return f"{name} was {value} on {'the night to ' if night else ''}{day_text(first)}. {usual}"
    reached = f"as {'low' if lead.down else 'high'} as {value}"
    same_month = (first.year, first.month) == (last.year, last.month)
    until = str(last.day) if same_month else day_text(last)
    if len(event) > 2:
        when = f"between {day_text(first)} and {until}"
    else:
        when = f"on {'the nights to ' if night else ''}{day_text(first)} and {until}"
    return f"{name} went {reached} {when}. {usual}"


def finding_events(rows: Iterable[StoredWarning], time_zone: str) -> list[FindingEvent]:
    """Stored warnings as the events the Findings page shows, newest first."""
    zone = ZoneInfo(time_zone)
    events = []
    for event in _events(_once(_reading(row, zone) for row in rows)):
        readings = sorted(
            (reading for item in event for reading in item.readings),
            key=lambda item: item.at.timestamp() if item.at else 0.0,
        )
        lead = _strongest(item.lead for item in event)
        events.append(
            FindingEvent(
                finding_id=lead.id,
                metric=lead.metric,
                claim=_claim(event),
                first_day=event[0].day,
                last_day=event[-1].day,
                reading_ids=tuple(reading.id for reading in readings),
                first_stored_at=tuple(reading.first_stored_at for reading in readings),
                stored_at=max(reading.created_at for reading in readings),
            )
        )
    events.sort(key=lambda item: (item.stored_at, item.last_day or date.min), reverse=True)
    return events
