"""The reminder when the phone stops sending.

"Sync Latest Changes" carries today and the six days before it. The day of the
last send is held only up to that moment, so it is the first day that can be
lost: a send six days later still carries it, a send seven days later does not.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from .message import Message, near_day, short_date, weekday
from .schedule import at_hour

SEND_CARRIES = 7
REMINDER_AFTER = timedelta(days=SEND_CARRIES - 2)
LAST_WHOLE_SEND = timedelta(days=SEND_CARRIES - 1)
# A phone silent for longer was put away; one message about it is no help.
LONGEST_STOP = timedelta(days=30)
NOT_BEFORE_HOUR = 8


@dataclass(frozen=True, slots=True)
class Stop:
    """The phone sent last on ``sent_on`` and it is time to say so."""

    sent_on: date
    today: date
    due_at: datetime
    key: str
    # Another app than HealthSave that did the sending, by its name.
    app: str | None = None


def feed_stop(
    now: datetime,
    *,
    last_phone_send: datetime | None,
    note_hour: int,
    zone: ZoneInfo,
    app: str | None = None,
) -> Stop | None:
    if last_phone_send is None:
        return None
    today = now.astimezone(zone).date()
    sent_on = last_phone_send.astimezone(zone).date()
    silent = today - sent_on
    if silent < REMINDER_AFTER or silent > LONGEST_STOP:
        return None
    # On the last day that loses nothing the reminder is a day late already.
    hour = min(note_hour, NOT_BEFORE_HOUR) if silent == LAST_WHOLE_SEND else note_hour
    due_at = at_hour(today, hour, zone)
    # In UTC, so that a new time zone does not make a second stop of the same one.
    key = f"gap:{last_phone_send.astimezone(UTC).date()}"
    return Stop(sent_on, today, due_at, key, app) if now >= due_at else None


def feed_message(stop: Stop) -> Message:
    since = near_day(stop.sent_on, stop.today)
    title = "Your phone has stopped sending"
    if stop.app is not None:
        return Message(
            title,
            (
                f"Nothing has arrived from {stop.app} since {since}.",
                "Open the app and check that its automation is on. "
                "Its Manual Upload sends the days in between.",
            ),
        )
    last_chance = stop.sent_on + LAST_WHOLE_SEND
    if stop.today <= last_chance:
        until = "today" if stop.today == last_chance else "tomorrow"
        return Message(
            title,
            (
                f"Nothing has arrived since {since}. "
                f"Open HealthSave and send by {until} and no day is lost.",
            ),
        )
    lost_until = stop.today - timedelta(days=SEND_CARRIES)
    lost = f"{weekday(stop.sent_on)}, {short_date(stop.sent_on)}"
    if lost_until > stop.sent_on:
        lost = f"{short_date(stop.sent_on)} to {short_date(lost_until)}"
    return Message(
        title,
        (
            f"Nothing has arrived since {since}.",
            f"Sync Latest Changes carries 7 days, so today it leaves out {lost}.",
            f"Backfill Past Data sends the full history and fills "
            f"{'it' if lost_until <= stop.sent_on else 'them'}.",
        ),
    )
