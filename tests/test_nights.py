"""Hours slept per night, from what a device sends."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from analysis.statistical.nights import minutes_asleep_by_day
from contracts.analytical_time import AnalyticalTime

ZONE = ZoneInfo("Europe/Berlin")
BERLIN = AnalyticalTime("Europe/Berlin")


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=ZONE)


def test_a_night_belongs_to_the_day_it_ends_on() -> None:
    night = [(at(3, 23), at(4, 3), "core"), (at(4, 3), at(4, 7), "deep")]
    assert minutes_asleep_by_day(night, BERLIN) == {date(2026, 11, 4): 480}


def test_time_awake_is_not_sleep_and_overlaps_count_once() -> None:
    night = [
        (at(4, 0), at(4, 6), "asleep"),
        (at(4, 1), at(4, 3), "REM"),
        (at(4, 4), at(4, 5), "awake"),
        (at(4, 0), at(4, 8), "in_bed"),
    ]
    assert minutes_asleep_by_day(night, BERLIN) == {date(2026, 11, 4): 300}


def test_the_longest_sleep_of_a_day_counts_and_a_doze_does_not() -> None:
    night = [
        (at(4, 0), at(4, 7), "core"),
        (at(4, 13), at(4, 14, 30), "core"),
        (at(5, 13), at(5, 13, 40), "core"),
    ]
    assert minutes_asleep_by_day(night, BERLIN) == {date(2026, 11, 4): 420}


def test_the_night_the_clock_goes_back_has_its_real_length() -> None:
    start = datetime(2026, 10, 25, 0, 0, tzinfo=ZONE)
    end = datetime(2026, 10, 25, 7, 0, tzinfo=ZONE)
    real = timedelta(hours=8)
    assert end.timestamp() - start.timestamp() == real.total_seconds()
    assert minutes_asleep_by_day([(start, end, "core")], BERLIN) == {date(2026, 10, 25): 480}


def test_nothing_sent_gives_no_night() -> None:
    assert minutes_asleep_by_day([], BERLIN) == {}
    assert minutes_asleep_by_day([(at(4, 7), at(4, 7), "core")], BERLIN) == {}
