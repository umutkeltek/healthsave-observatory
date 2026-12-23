"""Did the whole week arrive?

A day is missing only when the source sends on almost every day: a scale used
twice a week has no gap on Tuesday.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from .message import joined, near_day, one_line, short_date, weekday

WEEK = timedelta(days=7)
LOOKS_BACK = timedelta(days=28)
SHORTEST_HISTORY = 7
SENDS_EVERY_DAY = 0.85
DEVICE_LINES = 3
# A phone that sent this late has left out no more than the last hour.
DAY_IS_WHOLE_FROM = 23

_PHONE = re.compile(r"apple|healthkit|healthsave|health.?connect|android|samsung", re.I)
_PLUGIN_NAMES = (
    (re.compile(r"apple|healthkit", re.I), "Apple Health"),
    (re.compile(r"health.?connect", re.I), "Health Connect"),
    (re.compile(r"samsung", re.I), "Samsung Health"),
    (re.compile(r"whoop", re.I), "WHOOP"),
    (re.compile(r"oura", re.I), "Oura"),
    (re.compile(r"amazfit|zepp", re.I), "Zepp"),
    (re.compile(r"garmin", re.I), "Garmin"),
    (re.compile(r"health.?auto.?export", re.I), "Health Auto Export"),
)
# Streams that carry the phone's own totals and are no device of their own.
_NOT_A_DEVICE = frozenset({"healthkit statistics", "healthsave"})
_WELL_KNOWN = (
    (re.compile(r"apple\s*watch", re.I), "Apple Watch"),
    (re.compile(r"iphone", re.I), "iPhone"),
    (re.compile(r"ipad", re.I), "iPad"),
    (re.compile(r"galaxy\s*watch", re.I), "Galaxy Watch"),
    (re.compile(r"pixel\s*watch", re.I), "Pixel Watch"),
    (re.compile(r"fitbit", re.I), "Fitbit"),
    (re.compile(r"apple health|healthkit", re.I), "Apple Health"),
    (re.compile(r"health connect", re.I), "Health Connect"),
    (re.compile(r"samsung health", re.I), "Samsung Health"),
    *_PLUGIN_NAMES[3:],
)


class DayHeld(Protocol):
    @property
    def plugin_id(self) -> str: ...
    @property
    def device_label(self) -> str | None: ...
    @property
    def day(self) -> date: ...


@dataclass(frozen=True, slots=True)
class WeekRecord:
    first: date
    after_last: date
    # Sources that send every day, each with the days it left out.
    missing: tuple[tuple[str, tuple[date, ...]], ...]
    arrived: int  # days with a value from anything at all
    empty_days: frozenset[date]
    last_day: date | None
    history_days: int  # days held before this week
    phone_sent_at: datetime | None  # local time of the last send, when it cuts a day short


def source_name(plugin_id: str, device_label: str | None, *, private: bool) -> str:
    """What a message calls a source.

    With ``private`` only names that say nothing about the person are used: a
    label can be somebody's name, or a device that tells what they measure.
    """
    label = one_line(device_label or "")
    if label.lower() in _NOT_A_DEVICE:
        label = ""
    if not label:
        plugin = next((name for match, name in _PLUGIN_NAMES if match.search(plugin_id)), None)
        if plugin is not None:
            return plugin
        label = one_line(plugin_id)
    if not private:
        return label or "Another source"
    return next((name for match, name in _WELL_KNOWN if match.search(label)), "Another device")


def week_record(
    held: Iterable[DayHeld],
    *,
    note_day: date,
    last_phone_send: datetime | None,
    zone: ZoneInfo,
    private: bool,
) -> WeekRecord:
    """The seven whole days before ``note_day``."""
    first, after_last = note_day - WEEK, note_day
    earliest = first - LOOKS_BACK
    by_name: dict[str, set[date]] = {}
    phone_days: set[date] = set()
    for item in held:
        if not earliest <= item.day < after_last:
            continue
        name = source_name(item.plugin_id, item.device_label, private=private)
        by_name.setdefault(name, set()).add(item.day)
        if _PHONE.search(item.plugin_id):
            phone_days.add(item.day)
    everything = set().union(*by_name.values()) if by_name else set()
    week = [first + timedelta(days=offset) for offset in range(7)]

    missing = []
    for name, days in sorted(by_name.items()):
        before = {day for day in days if day < first}
        if not before:
            continue
        span = (first - min(before)).days
        if span >= SHORTEST_HISTORY and len(before) >= SENDS_EVERY_DAY * span:
            missing.append((name, tuple(day for day in week if day not in days)))

    sent = last_phone_send.astimezone(zone) if last_phone_send is not None else None
    cut_short = (
        sent is not None
        and first <= sent.date() < after_last
        and sent.date() in phone_days
        and sent.hour < DAY_IS_WHOLE_FROM
    )
    return WeekRecord(
        first=first,
        after_last=after_last,
        missing=tuple(missing),
        arrived=sum(day in everything for day in week),
        empty_days=frozenset(day for day in week if day not in everything),
        last_day=max(everything, default=None),
        history_days=len({day for day in everything if day < first}),
        phone_sent_at=sent if cut_short else None,
    )


def _days_missing(days: tuple[date, ...]) -> str:
    return f"{joined([weekday(day) for day in days])} {'is' if len(days) == 1 else 'are'} missing."


def record_lines(record: WeekRecord) -> list[str]:
    if record.arrived == 0:
        if record.last_day is None:
            return ["Nothing arrived this week."]
        last = f"{weekday(record.last_day)}, {short_date(record.last_day)}"
        return [f"Nothing arrived this week. The last day with data is {last}."]

    lines: list[str] = []
    gaps: dict[tuple[date, ...], list[str]] = {}
    for name, days in record.missing:
        gaps.setdefault(days, []).append(name)
    if not gaps:
        lines.append(
            "All 7 days arrived."
            if record.arrived == 7
            else f"Data arrived on {record.arrived} of the last 7 days."
        )
    elif len(gaps) == 1 and set(next(iter(gaps))) == record.empty_days:
        days = next(iter(gaps))
        lines.append(
            f"{record.arrived} of 7 days arrived. {_days_missing(days)}"
            if days
            else "All 7 days arrived."
        )
    else:
        lines.extend(_device_lines(gaps))
    if record.phone_sent_at is not None:
        sent = record.phone_sent_at
        day = near_day(sent.date(), record.after_last)
        lines.append(f"{day} arrived only in part: your phone last sent at {sent:%H:%M} that day.")
    return lines


def _device_lines(gaps: dict[tuple[date, ...], list[str]]) -> list[str]:
    with_gap = sorted(((days, names) for days, names in gaps.items() if days), key=lambda g: g[0])
    whole = gaps.get((), [])
    room = DEVICE_LINES - bool(whole)
    shown = with_gap if len(with_gap) <= room else with_gap[: room - 1]
    lines = []
    for days, names in shown:
        what = "nothing arrived this week." if len(days) == 7 else _days_missing(days)
        lines.append(f"{_names(names)}: {what}")
    rest = sum(len(names) for _, names in with_gap[len(shown) :])
    if rest:
        lines.append(f"Days are missing from {rest} more devices.")
    if whole:
        lines.append(f"{_names(whole)}: all 7 days arrived.")
    return lines


def _names(names: list[str]) -> str:
    if len(names) <= 3:
        return joined(names)
    return f"{', '.join(names[:2])} and {len(names) - 2} more"
