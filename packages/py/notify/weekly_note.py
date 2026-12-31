"""The weekly note: at most twelve lines, written from stored facts by fixed
rules, so it says the same thing every time it is asked."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Protocol

from .habit import HabitTest, answer_line, side_line
from .message import Message, short_date
from .record import SHORTEST_HISTORY, WeekRecord, record_lines

LONGEST_NOTE = 12
MOST_EVENTS = 5
OLDEST_EVENT = timedelta(days=14)


class Event(Protocol):
    @property
    def claim(self) -> str: ...
    @property
    def last_day(self) -> date | None: ...
    @property
    def first_stored_at(self) -> Sequence[datetime]: ...


@dataclass(frozen=True, slots=True)
class WeekFacts:
    note_day: date
    record: WeekRecord
    events: Sequence[Event]  # new since the last note, newest first
    range_checked: bool  # readings were compared with the usual range this week
    habit: HabitTest | None = None
    answer: HabitTest | None = None  # a finished test this note tells about
    sent_on: date | None = None  # later than note_day when the server was off at the hour


def new_events(events: Iterable[Event], *, since: datetime, note_day: date) -> list[Event]:
    """Events no earlier note told. A history send can bring readings that are
    months old; they are new to the server, not news about this week."""
    return [
        event
        for event in events
        if any(stored > since for stored in event.first_stored_at)
        and (event.last_day is None or event.last_day >= note_day - OLDEST_EVENT)
    ]


def weekly_note(facts: WeekFacts, *, include_numbers: bool, dashboard_url: str | None) -> Message:
    first, last = facts.record.first, facts.record.after_last - timedelta(days=1)
    until = str(last.day) if first.month == last.month else short_date(last)
    title = f"Your week, {short_date(first)} to {until}"

    top = record_lines(facts.record)
    answer = answer_line(facts.answer, include_numbers=include_numbers) if facts.answer else None
    side = side_line(
        facts.habit,
        today=facts.sent_on or facts.note_day,
        include_numbers=include_numbers,
        after_answer=answer is not None,
    )
    end = [line for line in (answer, side, _dashboard_line(dashboard_url)) if line]
    room = LONGEST_NOTE - 1 - len(top) - len(end)
    middle = _range_lines(facts, include_numbers=include_numbers, room=room)
    return Message(title, tuple(top + middle + end))


def _dashboard_line(url: str | None) -> str | None:
    return f"Your dashboard: {url}" if url else None


def _range_lines(facts: WeekFacts, *, include_numbers: bool, room: int) -> list[str]:
    count = len(facts.events)
    if count:
        heading = f"{count} {'thing' if count == 1 else 'things'} left your usual range this week."
        if not include_numbers:
            return [heading]
        most = min(MOST_EVENTS, room - 1)
        shown = facts.events if count <= most else facts.events[: min(most, room - 2)]
        lines = [heading, *(f"• {event.claim}" for event in shown)]
        if len(shown) < count:
            lines.append(f"• And {count - len(shown)} more, on the Findings page.")
        return lines
    if facts.record.arrived == 0:
        return []
    if facts.record.history_days < SHORTEST_HISTORY:
        return ["Your usual range is not known yet: it needs 7 days of readings."]
    if not facts.range_checked:
        return ["Your usual range was not checked this week: the daily analysis did not run."]
    return ["Nothing left your usual range."]
