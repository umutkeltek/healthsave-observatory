"""When a message is due, and when a failed one is tried again.

Every due time is a clock time in the saved time zone, worked out anew at each
tick, so a change of the zone or of the clock moves the next message and never
repeats the last.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

TICK = timedelta(minutes=15)
CATCH_UP = timedelta(hours=24)
# Two notes closer than this come from a changed day or zone, not from a new week.
NOTES_APART = timedelta(hours=72)
SIDE_CHANGE_HOUR = 8
# Before each further try: five tries in all, the last about 17 hours after the first.
WAITS = (timedelta(minutes=10), timedelta(hours=1), timedelta(hours=4), timedelta(hours=12))


def at_hour(day: date, hour: int, zone: ZoneInfo) -> datetime:
    """An hour the clocks skip that night means the same moment, one hour on."""
    return datetime.combine(day, time(hour), tzinfo=zone).astimezone(UTC)


def weekly_key(note_day: date) -> str:
    return f"weekly:{note_day}"


def note_day_of(key: str) -> date:
    return date.fromisoformat(key.partition(":")[2])


def weekly_due(
    now: datetime, *, weekday: int, hour: int, zone: ZoneInfo, active_since: datetime | None
) -> date | None:
    """The day whose note is due now, or None.

    A server that was off at the hour still sends for a day; after that the note
    waits for the next week. Nothing is sent for an hour before it was asked for.
    """
    today = now.astimezone(zone).date()
    for day in (today, today - timedelta(days=1)):
        due = at_hour(day, hour, zone)
        if day.weekday() != weekday or not due <= now < due + CATCH_UP:
            continue
        return day if active_since is None or active_since <= due else None
    return None


def next_weekly(now: datetime, *, weekday: int, hour: int, zone: ZoneInfo) -> datetime:
    today = now.astimezone(zone).date()
    day = today + timedelta(days=(weekday - today.weekday()) % 7)
    due = at_hour(day, hour, zone)
    return due if due > now else at_hour(day + timedelta(days=7), hour, zone)


def next_attempt(*, attempts: int, first_attempt_at: datetime, now: datetime) -> datetime | None:
    """When to try again after ``attempts`` tries, or None to stop."""
    if attempts > len(WAITS):
        return None
    following = now + WAITS[attempts - 1]
    return following if following < first_attempt_at + CATCH_UP else None
