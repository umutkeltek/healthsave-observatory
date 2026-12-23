"""When a message is due: the saved zone, clock changes, and a server that was off."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from notify.schedule import (
    CATCH_UP,
    TICK,
    at_hour,
    next_attempt,
    next_weekly,
    note_day_of,
    weekly_due,
    weekly_key,
)

ISTANBUL, BERLIN = ZoneInfo("Europe/Istanbul"), ZoneInfo("Europe/Berlin")
SUNDAY = date(2026, 12, 20)


def due(now: datetime, *, zone=ISTANBUL, weekday=6, hour=18, active_since=None):
    return weekly_due(now, weekday=weekday, hour=hour, zone=zone, active_since=active_since)


def test_due_from_the_hour_for_one_day() -> None:
    hour = datetime(2026, 12, 20, 18, tzinfo=ISTANBUL)
    assert due(hour - timedelta(seconds=1)) is None
    assert due(hour) == SUNDAY
    assert due(hour + CATCH_UP - timedelta(seconds=1)) == SUNDAY
    assert due(hour + CATCH_UP) is None


def test_every_tick_of_a_week_names_one_note() -> None:
    now = datetime(2026, 12, 14, 16, tzinfo=UTC)
    days = {due(now + index * TICK) for index in range(7 * 96)}
    assert days - {None} == {SUNDAY}


def test_setting_it_up_after_the_hour_waits_for_the_next_week() -> None:
    now = datetime(2026, 12, 20, 19, tzinfo=ISTANBUL)
    assert due(now, active_since=now - timedelta(minutes=1)) is None
    assert due(now + timedelta(days=7), active_since=now) == SUNDAY + timedelta(days=7)


def test_the_hour_follows_the_clock_change() -> None:
    before, after = date(2027, 3, 21), date(2027, 3, 28)
    assert at_hour(before, 18, BERLIN) == datetime(2027, 3, 21, 17, tzinfo=UTC)
    assert at_hour(after, 18, BERLIN) == datetime(2027, 3, 28, 16, tzinfo=UTC)
    # 02:00 does not exist that night, and 02:00 comes twice in October.
    assert at_hour(after, 2, BERLIN) == datetime(2027, 3, 28, 1, tzinfo=UTC)
    assert at_hour(date(2027, 10, 31), 2, BERLIN) == datetime(2027, 10, 31, 0, tzinfo=UTC)


def test_a_new_zone_keeps_the_same_note() -> None:
    sent = datetime(2026, 12, 20, 18, tzinfo=ISTANBUL)
    los_angeles = ZoneInfo("America/Los_Angeles")
    assert due(sent + timedelta(hours=12), zone=los_angeles) == SUNDAY
    assert weekly_key(SUNDAY) == "weekly:2026-12-20"
    assert note_day_of(weekly_key(SUNDAY)) == SUNDAY


def test_the_card_can_say_when_the_next_one_goes() -> None:
    choice = {"weekday": 6, "hour": 18, "zone": ISTANBUL}
    hour = datetime(2026, 12, 20, 18, tzinfo=ISTANBUL)
    assert next_weekly(hour - timedelta(days=3), **choice) == hour
    assert next_weekly(hour - timedelta(minutes=1), **choice) == hour
    assert next_weekly(hour, **choice) == hour + timedelta(days=7)


def test_five_tries_in_a_day_and_no_more() -> None:
    first = now = datetime(2026, 12, 20, 15, tzinfo=UTC)
    tries = 1
    while (following := next_attempt(attempts=tries, first_attempt_at=first, now=now)) is not None:
        assert following > now
        now, tries = following, tries + 1
    assert tries == 5
    assert now - first < CATCH_UP
    # A server that was off between two tries does not start a second day of them.
    assert next_attempt(attempts=2, first_attempt_at=first, now=first + timedelta(hours=23)) is None
