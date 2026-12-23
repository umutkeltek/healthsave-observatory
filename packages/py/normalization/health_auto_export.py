# SPDX-License-Identifier: Apache-2.0
"""Read the JSON body the iPhone app Health Auto Export sends to a REST API.

Pure: no database, no HTTP. The shapes come from the app's public help pages,
read on 2026-12-23; ``docs/capture/health-auto-export.md`` lists them. The app is
made by another company. What cannot be read with certainty is left out and
named, never guessed.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, timezone
from typing import Any

from contracts.analytical_time import AnalyticalTime, analytical_day_bounds, day_boundary_for
from contracts.ontology import MetricDefinition

from .apple import apple_wire_metric

PLUGIN_ID = "health-auto-export"
SOURCE_LABEL = "Health Auto Export"

# How long one row lasts. ``day`` is a total or average the app made for a date,
# ``sample`` a single record, ``night`` a sleep summary without its stage times.
BUCKETS = {
    "hour": timedelta(hours=1),
    "minute": timedelta(minutes=1),
    "second": timedelta(seconds=1),
}
_GROUPINGS = {
    "none": "sample",
    "off": "sample",
    "seconds": "second",
    "minutes": "minute",
    "hours": "hour",
    "days": "day",
    "weeks": "week",
    "months": "month",
    "years": "year",
}
_TOO_COARSE = {"week", "month", "year"}

# Kinds that belong to a date, not to a moment.
DATED_KINDS = ("day", "sum", "night")

STAND_HOURS = "apple_stand_hour"
SLEEP = "sleep_analysis"
WORKOUTS = "workouts"

# The app's names, where they differ from ours.
_NAMES = {
    "active_energy": "active_energy_burned",
    "basal_energy": "basal_energy_burned",
    "resting_energy": "basal_energy_burned",
    "walking_running_distance": "distance_walking_running",
    "cycling_distance": "distance_cycling",
    "swimming_distance": "distance_swimming",
    "wheelchair_distance": "distance_wheelchair",
    "downhill_snow_sports_distance": "distance_downhill_snow_sports",
    "wheelchair_push_count": "push_count",
    "push_count_wheelchair": "push_count",
    "weight_body_mass": "body_mass",
    "weight": "body_mass",
    "body_mass_index": "bmi",
    "body_fat": "body_fat_percentage",
    "apple_sleeping_wrist_temperature": "wrist_temperature",
    "blood_oxygen_saturation": "blood_oxygen",
    "oxygen_saturation": "blood_oxygen",
    "walking_average_heart_rate": "walking_heart_rate_average",
    "cardio_recovery": "heart_rate_recovery",
    "heart_rate_recovery_one_minute": "heart_rate_recovery",
    "recovery_hrv": "heart_rate_variability_rmssd",
    "walking_asymmetry_percentage": "walking_asymmetry",
    "walking_double_support_percentage": "walking_double_support",
    "six_minute_walking_test_distance": "six_minute_walk_test_distance",
    "stair_speed_up": "stair_ascent_speed",
    "stair_speed_down": "stair_descent_speed",
    "breathing_disturbances": "sleeping_breathing_disturbances",
    "forced_expiratory_volume": "forced_expiratory_volume_1",
    "alcohol_consumption": "number_of_alcoholic_beverages",
    "underwater_temperature": "water_temperature",
    "vo2max": "vo2_max",
    "dietary_energy": "dietary_energy_consumed",
    "total_fat": "dietary_fat_total",
    "saturated_fat": "dietary_fat_saturated",
    "monounsaturated_fat": "dietary_fat_monounsaturated",
    "polyunsaturated_fat": "dietary_fat_polyunsaturated",
}

# what a unit measures -> the unit's size in one base unit
_UNITS: dict[str, dict[str, float]] = {
    "count": {
        "count": 1,
        "counts": 1,
        "score": 1,
        "index": 1,
        "beverages": 1,
        "drinks": 1,
        "steps": 1,
    },
    "rate": {
        "count/min": 1,
        "counts/min": 1,
        "bpm": 1,
        "breaths/min": 1,
        "rpm": 1,
        "count/s": 60,
    },
    "energy": {"kcal": 1, "cal": 1, "kj": 1 / 4.184, "j": 1 / 4184},
    "length": {
        "m": 1,
        "km": 1000,
        "cm": 0.01,
        "mm": 0.001,
        "mi": 1609.344,
        "ft": 0.3048,
        "in": 0.0254,
        "yd": 0.9144,
    },
    "mass": {
        "g": 1,
        "kg": 1000,
        "mg": 1e-3,
        "mcg": 1e-6,
        "ug": 1e-6,
        "lb": 453.59237,
        "lbs": 453.59237,
        "oz": 28.349523125,
        "st": 6350.29318,
    },
    "volume": {
        "ml": 1,
        "l": 1000,
        "dl": 100,
        "cl": 10,
        "fl_oz_us": 29.5735295625,
        "fl oz": 29.5735295625,
        "fl_oz_imp": 28.4130625,
        "cup_us": 236.5882365,
        "pt_us": 473.176473,
    },
    "time": {"min": 1, "s": 1 / 60, "sec": 1 / 60, "ms": 1 / 60000, "hr": 60, "h": 60},
    "speed": {
        "m/s": 1,
        "km/hr": 1 / 3.6,
        "km/h": 1 / 3.6,
        "kmph": 1 / 3.6,
        "mi/hr": 0.44704,
        "mph": 0.44704,
        "ft/s": 0.3048,
    },
    "pressure": {"mmhg": 1, "kpa": 7.50061683, "cmh2o": 0.73555912},
    "glucose": {"mg/dl": 1, "mmol/l": 18.0156, "mmol<180.1558800000541>/l": 18.0156},
    "percent": {"%": 1},
    "sound": {"dbaspl": 1, "db": 1, "dba": 1},
    "power": {"w": 1, "kw": 1000},
    "oxygen use": {
        "ml/kg/min": 1,
        "ml/(kg*min)": 1,
        "ml/min*kg": 1,
        "ml/kg*min": 1,
        "ml/(min*kg)": 1,
    },
    "effort": {
        "kcal/kg/hr": 1,
        "kcal/hr*kg": 1,
        "kcal/(kg*hr)": 1,
        "kcal/(hr*kg)": 1,
        "kcal/kg*hr": 1,
        "met": 1,
    },
    "conductance": {"us": 1, "mcs": 1, "s": 1e6},
    "flow": {"l/min": 1, "l/s": 60},
    "body mass index": {"kg/m^2": 1, "kg/m2": 1, "count": 1},
    "insulin": {"iu": 1},
}

# These are never at or below 1 % in a living person, so such a value is a share
# of one. Others, walking asymmetry for example, can be; they stay as sent.
_SHARE_OF_ONE = {
    "blood_oxygen",
    "body_fat_percentage",
    "walking_double_support",
    "apple_walking_steadiness",
}

_SLEEP_STAGES = {
    "awake": "Awake",
    "asleep": "Asleep",
    "unspecified": "Asleep",
    "asleep unspecified": "Asleep",
    "in bed": "In Bed",
    "inbed": "In Bed",
    "core": "Core",
    "light": "Core",
    "deep": "Deep",
    "rem": "REM",
}
_NIGHT_PARTS = {"deep": "Deep", "core": "Core", "rem": "REM"}
_LONGEST_UNEXPLAINED_GAP = timedelta(hours=3)

_WORKOUT_USED = {
    "id",
    "name",
    "start",
    "end",
    "duration",
    "source",
    "distance",
    "activeEnergyBurned",
    "activeEnergy",
    "heartRate",
    "avgHeartRate",
    "maxHeartRate",
    "elevationUp",
    "elevation",
}

_OTHER_LISTS = (
    "stateOfMind", "medications", "symptoms", "cycleTracking", "ecg", "heartRateNotifications",
)  # fmt: skip

WHY_UNKNOWN_METRIC = "this server does not know this kind of data yet"
WHY_NOT_KEPT = "not taken in by this version"
WHY_COARSE = (
    "a total for a week, month or year cannot be split into days: set Time Grouping to Days"
)
WHY_BAD_ROW = "the row has no usable time or value"
WHY_TWICE = "the same time was sent twice in one request; the larger or later value was kept"


class BodyError(ValueError):
    """The body does not have the app's shape. The text names the field."""


@dataclass(frozen=True, slots=True)
class Row:
    """One value in our own metric name and unit."""

    wire: str
    kind: str
    day: date
    start: datetime
    end: datetime
    offset_minutes: int
    sample: dict[str, Any]
    label: str = ""
    name: str = ""  # what the app calls it

    @property
    def uid(self) -> str:
        """The row's identity. Never its value, so a later send replaces it.

        Only what belongs to a date carries the date: after a journey the app
        writes the same hour in another zone, and it must stay the same hour.
        """
        start, end = (moment.astimezone(UTC).isoformat() for moment in (self.start, self.end))
        dated = self.kind in DATED_KINDS
        if self.kind in ("day", "sum"):
            when = ""
        else:
            when = start if self.wire == WORKOUTS else f"{start}..{end}"
        day = self.day.isoformat() if dated else ""
        return "|".join((self.kind, self.wire, day, when, self.label))


@dataclass(slots=True)
class MappedBody:
    rows: list[Row] = field(default_factory=list)
    stand_hours: dict[date, int] = field(default_factory=dict)
    received: int = 0
    _left_out: Counter[tuple[str, str]] = field(default_factory=Counter)

    def leave_out(self, name: str, reason: str, count: int = 1) -> None:
        if count > 0:
            self._left_out[(name, reason)] += count

    @property
    def left_out(self) -> list[dict[str, Any]]:
        return [
            {"name": name, "count": count, "reason": reason}
            for (name, reason), count in self._left_out.items()
        ]


def metric_for(name: str) -> tuple[str, MetricDefinition] | None:
    """Our wire name and definition for one of the app's metric names."""
    key = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    key = _NAMES.get(key, key)
    for wire in (key, f"dietary_{key}"):
        metric = apple_wire_metric(wire)
        if metric is not None and metric.value_type == "quantity":
            return wire, metric
    return None


def is_summed(metric: MetricDefinition) -> bool:
    return metric.aggregation.kind == "daily_total"


def _unit_key(unit: str) -> str:
    text = unit.strip().lower().replace("µ", "u").replace("μ", "u").replace("·", "*")
    return text.replace("⋅", "*").replace("²", "^2")


def convert(value: float, unit: str, wanted: str) -> float | None:
    """``value`` in ``wanted``, or None when the units do not measure the same."""
    given = _unit_key(unit)
    target = _unit_key(wanted)
    celsius = {"degc": lambda v: v, "c": lambda v: v, "°c": lambda v: v}
    fahrenheit = {"degf", "f", "°f"}
    if target in celsius:
        if given in celsius:
            return value
        return (value - 32) / 1.8 if given in fahrenheit else None
    for sizes in _UNITS.values():
        have, want = sizes.get(given), sizes.get(target)
        if have and want:
            return value if have == want else value * have / want
    return None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


_TIME_FORMATS = ("%Y-%m-%d %H:%M:%S %z", "%Y-%m-%d %I:%M:%S %p %z")


def parse_time(value: Any) -> datetime | None:
    """A moment with its own time zone. Without a zone it is not usable."""
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    for pattern in _TIME_FORMATS:
        try:
            return _in_range(datetime.strptime(text, pattern))
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return _in_range(parsed) if parsed.tzinfo else None


def _in_range(moment: datetime) -> datetime | None:
    return moment if 1900 <= moment.year <= 2200 else None


def _offset(moment: datetime) -> int:
    offset = moment.utcoffset() or timedelta()
    return int(offset.total_seconds() // 60)


def _is_midnight(moment: datetime) -> bool:
    return moment.time() == time(0)


def _midnight(moment: datetime) -> datetime:
    return moment.replace(hour=0, minute=0, second=0, microsecond=0)


def _row_time(row: Mapping[str, Any]) -> datetime | None:
    return parse_time(row.get("date") or row.get("start") or row.get("startDate"))


def _row_end(row: Mapping[str, Any]) -> datetime | None:
    return parse_time(row.get("end") or row.get("endDate"))


def _label(row: Mapping[str, Any]) -> str:
    source = row.get("source")
    if isinstance(source, Mapping):
        source = source.get("name")
    return " ".join(source.split())[:200] if isinstance(source, str) else ""


# ── the shape of the body ──────────────────────────────────────────


def _list_at(data: Mapping[str, Any], key: str) -> list[Any]:
    value = data.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise BodyError(f'"data.{key}" must be a list.')
    return value


def _metrics(data: Mapping[str, Any]) -> list[tuple[str, str, list[Any]]]:
    read = []
    for index, metric in enumerate(_list_at(data, "metrics")):
        where = f"data.metrics[{index}]"
        if not isinstance(metric, Mapping):
            raise BodyError(f'"{where}" must be an object with "name", "units" and "data".')
        name = metric.get("name")
        if not isinstance(name, str) or not name.strip():
            raise BodyError(f'"{where}.name" must be the name of a metric.')
        units = metric.get("units")
        if units is not None and not isinstance(units, str):
            raise BodyError(f'"{where}.units" must be text.')
        rows = metric.get("data")
        if not isinstance(rows, list):
            raise BodyError(f'"{where}.data" must be a list.')
        read.append((name.strip()[:100], units or "", rows))
    return read


def _data(body: Any) -> Mapping[str, Any]:
    if not isinstance(body, Mapping):
        raise BodyError('The body must be a JSON object with "data".')
    data = body.get("data")
    if not isinstance(data, Mapping):
        raise BodyError('"data" must be an object with "metrics" or "workouts".')
    if not any(key in data for key in ("metrics", "workouts", *_OTHER_LISTS)):
        raise BodyError('"data" must have "metrics" or "workouts".')
    return data


def count_rows(body: Any) -> int:
    """How many rows the body holds, for the size limit. Raises :class:`BodyError`."""
    data = _data(body)
    rows = sum(len(rows) for _, _, rows in _metrics(data))
    workouts = _list_at(data, "workouts")
    series = sum(
        len(value)
        for workout in workouts
        if isinstance(workout, Mapping)
        for key, value in workout.items()
        if isinstance(value, list) and key != "route"
    )
    return rows + len(workouts) + series


def without_routes(body: Mapping[str, Any]) -> dict[str, Any]:
    """The body as it may be kept: where a person went is never stored."""
    data = dict(body["data"])
    if isinstance(data.get("workouts"), list):
        data["workouts"] = [
            {key: value for key, value in workout.items() if key != "route"}
            if isinstance(workout, Mapping)
            else workout
            for workout in data["workouts"]
        ]
    return {**body, "data": data}


# ── how the rows are grouped ───────────────────────────────────────


def _grouping(header: str | None, metrics: list[tuple[str, str, list[Any]]]) -> str | None:
    """``day``, ``hour``, ... or None when neither the header nor the times say it.

    An hour's total kept as the day's total is the worst mistake here, so only
    rows that all stand at the phone's midnight are read as days. The store
    keeps the larger of that and of the hours it has, so a lone midnight hour
    read as a day does no harm once the other hours arrive.
    """
    if header:
        word = header.strip().lower()
        stated = _GROUPINGS.get(word) or _GROUPINGS.get(f"{word}s")
        if stated:
            return stated
    summed: list[datetime] = []
    other: list[datetime] = []
    for name, _, rows in metrics:
        found = metric_for(name)
        if found is None and name != STAND_HOURS:
            continue
        rows = [row for row in rows if isinstance(row, Mapping)]
        if any(_is_short(row) for row in rows):
            return None
        times = [t for row in rows if (t := _row_time(row))]
        (summed if found is None or is_summed(found[1]) else other).extend(times)
    times = summed or other
    if not times or not all(_is_midnight(t) for t in times):
        return None
    dates = sorted({t.date() for t in times})
    if len(dates) > 1:
        gaps = {(later - dates[0]).days % 7 for later in dates[1:]}
        if gaps == {0}:
            return "week"
        if all(day.day == 1 for day in dates):
            return "month"
    return "day"


def _is_short(row: Mapping[str, Any]) -> bool:
    start, end = _row_time(row), _row_end(row)
    return bool(start and end and timedelta() < end - start < timedelta(hours=23))


def _bucket_width(times: list[datetime]) -> str:
    if any(t.second for t in times):
        return "sample"
    return "minute" if any(t.minute for t in times) else "hour"


# ── one metric ─────────────────────────────────────────────────────


def _value(wire: str, metric: MetricDefinition, raw: Any, units: str) -> tuple[float | None, str]:
    number = _number(raw)
    if number is None:
        return None, WHY_BAD_ROW
    if is_summed(metric) and number < 0:
        return None, "a total cannot be below zero"
    converted = convert(number, units, metric.canonical_unit or "")
    if converted is None:
        named = units[:40] or "no unit"
        return None, f"unit not known for this metric: {named}"
    if wire in _SHARE_OF_ONE and 0 < converted <= 1:
        converted *= 100
    # A conversion leaves noise far behind the comma; the app sends far less.
    return (number if converted == number else round(converted, 6)), ""


def _values(
    wire: str, metric: MetricDefinition, row: Mapping[str, Any]
) -> list[tuple[str, MetricDefinition, Any]]:
    raw = row.get("qty")
    if raw is None and not is_summed(metric):
        raw = row.get("Avg", row.get("avg"))
    return [(wire, metric, raw)]


def _pressure(row: Mapping[str, Any]) -> list[tuple[str, MetricDefinition, Any]]:
    pair = []
    for part in ("systolic", "diastolic"):
        wire = f"blood_pressure_{part}"
        metric = apple_wire_metric(wire)
        assert metric is not None
        pair.append((wire, metric, row.get(part)))
    return pair


def _day_stamp(metric: MetricDefinition, midnight: datetime, config: AnalyticalTime) -> datetime:
    """Where a date's value stands so every reader puts it on that date.

    A total is read by its phone's midnight. An average is read like any other
    reading, by the server's own start of the day, which can be later.
    """
    if is_summed(metric):
        return midnight
    boundary = day_boundary_for(metric.id, config.day_boundary_minutes)
    begins, _ = analytical_day_bounds(midnight.date(), AnalyticalTime(config.time_zone, boundary))
    return max(midnight, begins)


def _map_metric(
    out: MappedBody,
    name: str,
    units: str,
    rows: list[Any],
    grouping: str | None,
    config: AnalyticalTime,
) -> None:
    is_pressure = name == "blood_pressure"
    found = metric_for(name)
    if found is None and not is_pressure:
        reason = WHY_NOT_KEPT if name in _KNOWN_NOT_KEPT else WHY_UNKNOWN_METRIC
        out.leave_out(name, reason, max(len(rows), 1))
        return
    if grouping in _TOO_COARSE:
        out.leave_out(name, WHY_COARSE, len(rows))
        return

    times = [t for row in rows if isinstance(row, Mapping) and (t := _row_time(row))]
    guessed = _bucket_width(times)
    for row in rows:
        start = _row_time(row) if isinstance(row, Mapping) else None
        if start is None:
            out.leave_out(name, WHY_BAD_ROW)
            continue
        stated_end = _row_end(row)
        kind = grouping
        if kind is None:
            made_by_app = found is not None and (is_summed(found[1]) or "Avg" in row)
            has_length = stated_end is not None and stated_end > start
            kind = guessed if made_by_app and not has_length else "sample"
        end = start + BUCKETS[kind] if kind in BUCKETS else max(stated_end or start, start)
        if end - start > timedelta(hours=25):
            out.leave_out(name, "one row covers more than a day")
            continue
        values = _pressure(row) if found is None else _values(*found, row)
        read = [(wire, metric, *_value(wire, metric, raw, units)) for wire, metric, raw in values]
        problem = next((reason for _, _, value, reason in read if value is None), None)
        if problem is not None:
            out.leave_out(name, problem)
            continue
        for wire, metric, value, _ in read:
            begins, ends = start, end
            if kind == "day":
                begins = ends = _day_stamp(metric, _midnight(start), config)
            out.rows.append(
                Row(
                    wire=wire,
                    kind=kind,
                    day=start.date(),
                    start=begins,
                    end=ends,
                    offset_minutes=_offset(start),
                    sample={"qty": value, "unit": metric.canonical_unit},
                    # The app joins the devices of a group ("Watch|iPhone") and
                    # that text changes while the day goes on. As part of the
                    # identity it would keep two totals for one hour.
                    label=_label(row) if kind == "sample" else "",
                    name=name,
                )
            )
        for extra in ("mealTime", "reason", "foodType"):
            if row.get(extra):
                out.leave_out(f"{name}: {extra}", "only the value and its time are kept")


_KNOWN_NOT_KEPT = {
    "sexual_activity", "handwashing", "toothbrushing", "mindful_minutes", "mindful_session",
    "mindfulness_session",
}  # fmt: skip


def _map_stand_hours(out: MappedBody, rows: list[Any], grouping: str | None) -> None:
    if grouping in _TOO_COARSE:
        out.leave_out(STAND_HOURS, WHY_COARSE, len(rows))
        return
    if grouping != "day":
        out.leave_out(STAND_HOURS, "kept only when Time Grouping is Days", len(rows))
        return
    for row in rows:
        start = _row_time(row) if isinstance(row, Mapping) else None
        hours = _number(row.get("qty")) if start else None
        if start is None or hours is None or not 0 <= hours <= 25:
            out.leave_out(STAND_HOURS, WHY_BAD_ROW)
            continue
        out.stand_hours[start.date()] = max(int(hours), out.stand_hours.get(start.date(), 0))


# ── sleep ──────────────────────────────────────────────────────────


def _sleep_row(kind: str, day: date, start: datetime, end: datetime, stage: str, label: str) -> Row:
    return Row(
        wire=SLEEP,
        kind=kind,
        day=day,
        start=start,
        end=end,
        offset_minutes=_offset(start),
        sample={"value": stage},
        label=label,
        name=SLEEP,
    )


def night_of(start: datetime) -> date:
    """The date a night belongs to: nights run from noon to noon."""
    return (start + timedelta(hours=12)).date()


def _night_blocks(
    start: datetime, end: datetime, parts: list[tuple[str, timedelta]], awake: timedelta
) -> list[tuple[str, datetime, datetime]]:
    """Lay a night's sums between its two ends.

    The lengths are the app's own. Their order is not known from the sums.
    """
    asleep = sum((length for _, length in parts), timedelta())
    pause = max(end - start - asleep, timedelta())
    if pause - awake > _LONGEST_UNEXPLAINED_GAP:
        pause = awake
    pause = max(pause, awake)
    if pause and len(parts) == 1:
        stage, length = parts[0]
        parts = [(stage, length / 2), (stage, length - length / 2)]
    blocks = []
    at = min(start, end - asleep - pause) if end - start < asleep + pause else start
    for index, (stage, length) in enumerate(parts):
        blocks.append((stage, at, at + length))
        at += length
        if index == 0:
            if awake:
                blocks.append(("Awake", at, at + awake))
            at += pause
    return blocks


def _map_night(out: MappedBody, row: Mapping[str, Any]) -> bool:
    start, end = parse_time(row.get("sleepStart")), parse_time(row.get("sleepEnd"))
    if start is None or end is None or not timedelta() < end - start <= timedelta(days=1):
        return False

    def length(key: str) -> timedelta:
        hours = _number(row.get(key)) or 0.0
        return timedelta(hours=hours) if 0 < hours <= 24 else timedelta()

    parts = [(stage, length(key)) for key, stage in _NIGHT_PARTS.items()]
    staged = sum((part for _, part in parts), timedelta())
    unstaged = max(length("totalSleep") - staged, timedelta())
    if "totalSleep" not in row:
        unstaged = length("asleep")
    if unstaged >= timedelta(seconds=30):
        parts.append(("Asleep", unstaged))
    parts = [(stage, part) for stage, part in parts if part]
    if not parts:
        return False
    date_sent = parse_time(row.get("date"))
    day = date_sent.date() if date_sent else night_of(start)
    blocks = _night_blocks(start, end, parts, length("awake"))
    bed_start, bed_end = parse_time(row.get("inBedStart")), parse_time(row.get("inBedEnd"))
    if length("inBed") and bed_start and bed_end and bed_start < bed_end:
        blocks.append(("In Bed", bed_start, bed_end))
    out.rows.extend(
        _sleep_row("night", day, begins, ends, stage, stage) for stage, begins, ends in blocks
    )
    return True


def _map_sleep(out: MappedBody, name: str, rows: list[Any]) -> None:
    for row in rows:
        if not isinstance(row, Mapping):
            out.leave_out(name, WHY_BAD_ROW)
            continue
        if "value" not in row:
            if not _map_night(out, row):
                out.leave_out(name, "the night has no usable start, end or length")
            continue
        start = parse_time(row.get("startDate") or row.get("start") or row.get("date"))
        end = _row_end(row)
        stage = _SLEEP_STAGES.get(str(row["value"]).strip().lower())
        if stage is None:
            out.leave_out(name, f"sleep stage not known: {str(row['value'])[:40]}")
        elif start is None or end is None or not timedelta() < end - start <= timedelta(days=1):
            out.leave_out(name, WHY_BAD_ROW)
        else:
            out.rows.append(_sleep_row("sample", night_of(start), start, end, stage, _label(row)))


# ── workouts ───────────────────────────────────────────────────────


def _measure(value: Any, wanted: str) -> float | None:
    if not isinstance(value, Mapping):
        return None
    number = _number(value.get("qty"))
    if number is None or number < 0:
        return None
    converted = convert(number, str(value.get("units") or ""), wanted)
    return None if converted is None else round(converted, 6)


def _heart(workout: Mapping[str, Any]) -> tuple[float | None, float | None]:
    summary = workout.get("heartRate")
    summary = summary if isinstance(summary, Mapping) else {}
    average = _measure(workout.get("avgHeartRate") or summary.get("avg"), "bpm")
    highest = _measure(workout.get("maxHeartRate") or summary.get("max"), "bpm")
    series = workout.get("heartRateData")
    rows = [row for row in series if isinstance(row, Mapping)] if isinstance(series, list) else []
    if average is None:
        values = [v for row in rows if (v := _number(row.get("Avg", row.get("qty")))) is not None]
        average = round(sum(values) / len(values), 1) if values else None
    if highest is None:
        values = [v for row in rows if (v := _number(row.get("Max", row.get("qty")))) is not None]
        highest = max(values) if values else None
    return average, highest


def _map_workout(out: MappedBody, workout: Any) -> None:
    if not isinstance(workout, Mapping):
        out.leave_out(WORKOUTS, WHY_BAD_ROW)
        return
    start, end = parse_time(workout.get("start")), parse_time(workout.get("end"))
    if start is None or end is None or not timedelta() <= end - start <= timedelta(days=7):
        out.leave_out(WORKOUTS, "the workout has no usable start and end")
        return
    seconds = _number(workout.get("duration"))
    length = (end - start).total_seconds()
    average, highest = _heart(workout)
    climbed = workout.get("elevationUp")
    if climbed is None and isinstance(workout.get("elevation"), Mapping):
        old = workout["elevation"]
        climbed = {"qty": old.get("ascent"), "units": old.get("units")}
    measures = {
        "activeEnergy": _measure(
            workout.get("activeEnergyBurned") or workout.get("activeEnergy"), "kcal"
        ),
        "distance": _measure(workout.get("distance"), "m"),
        "elevationGain": _measure(climbed, "m"),
    }
    sent = {
        "activeEnergy": workout.get("activeEnergyBurned"),
        "distance": workout.get("distance"),
        "elevationGain": workout.get("elevationUp"),
    }
    for key, value in sent.items():
        if isinstance(value, Mapping) and measures[key] is None:
            out.leave_out(f"workouts: {key}", "value or unit not known")
    sample: dict[str, Any] = {
        "name": str(workout.get("name") or "Workout").strip()[:200] or "Workout",
        "duration": seconds if seconds is not None and 0 < seconds <= length + 60 else length,
        "avgHeartRate": average,
        "maxHeartRate": highest,
        **measures,
    }
    out.rows.append(
        Row(
            wire=WORKOUTS,
            kind="sample",
            day=start.date(),
            start=start,
            end=end,
            offset_minutes=_offset(start),
            sample={key: value for key, value in sample.items() if value is not None},
            name=WORKOUTS,
        )
    )
    for key, value in workout.items():
        if value in (None, "", [], {}):
            continue
        if key not in _WORKOUT_USED or (key == "activeEnergy" and isinstance(value, list)):
            out.leave_out(f"workouts: {key}", WHY_NOT_KEPT)


# ── the whole body ─────────────────────────────────────────────────


def _drop_twins(out: MappedBody) -> None:
    kept: dict[str, Row] = {}
    for row in out.rows:
        twin = kept.get(row.uid)
        if twin is not None:
            out.leave_out(row.name, WHY_TWICE)
            metric = apple_wire_metric(row.wire)
            if metric is not None and is_summed(metric):
                row = max(twin, row, key=lambda r: r.sample["qty"])
        kept[row.uid] = row
    out.rows = list(kept.values())


def map_body(body: Any, *, grouping: str | None = None, config: AnalyticalTime) -> MappedBody:
    """Every row of one request in our names and units, and what was left out.

    ``grouping`` is the app's own ``automation-aggregation`` header.
    """
    data = _data(body)
    metrics = _metrics(data)
    out = MappedBody(received=sum(len(rows) for _, _, rows in metrics))
    how = _grouping(grouping, metrics)
    for name, units, rows in metrics:
        if name == SLEEP:
            _map_sleep(out, name, rows)
        elif name == STAND_HOURS:
            _map_stand_hours(out, rows, how)
        else:
            _map_metric(out, name, units, rows, how, config)
    workouts = _list_at(data, "workouts")
    out.received += len(workouts)
    for workout in workouts:
        _map_workout(out, workout)
    for key in _OTHER_LISTS:
        out.leave_out(key, WHY_NOT_KEPT, len(_list_at(data, key)))
    _drop_twins(out)
    return out


def row_of_sum(wire: str, day: date, offset_minutes: int, total: float, unit: str | None) -> Row:
    """The day's total the server adds up from the hours or records it holds."""
    midnight = datetime.combine(day, time(0), tzinfo=timezone(timedelta(minutes=offset_minutes)))
    return Row(
        wire=wire,
        kind="sum",
        day=day,
        start=midnight,
        end=midnight,
        offset_minutes=offset_minutes,
        sample={"qty": total, "unit": unit},
    )
