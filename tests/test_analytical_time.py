from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from contracts.analytical_time import (
    AnalyticalTime,
    analytical_day,
    analytical_day_bounds,
    analytical_window,
    day_total_day,
    day_total_window,
    sleep_day,
)

ZONES = ("America/Los_Angeles", "Europe/Istanbul", "Asia/Kolkata")


def test_boundary_keeps_after_midnight_reading_on_previous_physiological_day() -> None:
    config = AnalyticalTime("Europe/Istanbul", 4 * 60)
    assert analytical_day(datetime(2026, 7, 10, 0, 30, tzinfo=UTC), config) == date(2026, 7, 9)
    assert analytical_day(datetime(2026, 7, 10, 1, 30, tzinfo=UTC), config) == date(2026, 7, 10)


def test_same_instant_maps_differently_by_person_timezone() -> None:
    instant = datetime(2026, 7, 10, 6, 0, tzinfo=UTC)
    assert analytical_day(instant, AnalyticalTime("Pacific/Honolulu", 0)) == date(2026, 7, 9)
    assert analytical_day(instant, AnalyticalTime("Asia/Tokyo", 0)) == date(2026, 7, 10)


def test_sleep_session_is_assigned_by_wake_time() -> None:
    config = AnalyticalTime("Europe/Istanbul", 4 * 60)
    wake = datetime(2026, 7, 10, 4, 30, tzinfo=UTC)  # 07:30 local
    assert sleep_day(wake, config) == date(2026, 7, 10)


def test_dst_bounds_are_23_or_25_real_hours_without_changing_local_boundary() -> None:
    config = AnalyticalTime("Europe/Berlin", 4 * 60)
    # With a 04:00 boundary, the DST transition belongs to the preceding
    # analytical date because the civil-clock jump occurs before 04:00.
    spring_start, spring_end = analytical_day_bounds(date(2026, 3, 28), config)
    fall_start, fall_end = analytical_day_bounds(date(2026, 10, 24), config)
    assert (spring_end - spring_start).total_seconds() == 23 * 3600
    assert (fall_end - fall_start).total_seconds() == 25 * 3600
    assert spring_start.astimezone(config.zone).hour == 4
    assert fall_start.astimezone(config.zone).hour == 4


def test_invalid_timezone_boundary_and_naive_timestamp_fail_loudly() -> None:
    with pytest.raises(ValueError, match="unknown IANA"):
        AnalyticalTime("Mars/Olympus")
    with pytest.raises(ValueError, match="day_boundary_minutes"):
        AnalyticalTime("UTC", 12 * 60 + 1)
    with pytest.raises(ValueError, match="timezone-aware"):
        analytical_day(datetime(2026, 7, 10, 8), AnalyticalTime())


def test_boundary_label_is_stable_for_ui_and_evidence_metadata() -> None:
    assert AnalyticalTime("UTC", 270).boundary_label == "04:30"


@pytest.mark.parametrize("zone", ZONES)
def test_half_past_midnight_and_half_past_eleven_are_on_the_same_local_day(zone: str) -> None:
    config = AnalyticalTime(zone, 0)
    early = datetime(2026, 12, 23, 0, 30, tzinfo=config.zone)
    late = datetime(2026, 12, 23, 23, 30, tzinfo=config.zone)
    assert analytical_day(early, config) == date(2026, 12, 23)
    assert analytical_day(late, config) == date(2026, 12, 23)
    assert analytical_day(early - timedelta(hours=1), config) == date(2026, 12, 22)
    assert analytical_day(late + timedelta(hours=1), config) == date(2026, 12, 24)


@pytest.mark.parametrize("zone", ZONES)
def test_a_window_of_days_starts_and_ends_at_local_midnight(zone: str) -> None:
    config = AnalyticalTime(zone, 0)
    start, end = analytical_window(date(2026, 12, 1), date(2026, 12, 23), config)
    assert start == datetime(2026, 12, 1, tzinfo=config.zone)
    assert end == datetime(2026, 12, 23, tzinfo=config.zone)


def test_a_window_over_a_clock_change_keeps_both_ends_at_local_midnight() -> None:
    config = AnalyticalTime("America/Los_Angeles", 0)
    spring = analytical_window(date(2026, 3, 8), date(2026, 3, 9), config)
    autumn = analytical_window(date(2026, 11, 1), date(2026, 11, 2), config)
    assert spring[1] - spring[0] == timedelta(hours=23)
    assert autumn[1] - autumn[0] == timedelta(hours=25)


@pytest.mark.parametrize("zone", ZONES)
def test_a_day_total_keeps_the_date_the_phone_gave_it(zone: str) -> None:
    for boundary in (0, 240):
        config = AnalyticalTime(zone, boundary)
        stored = datetime(2026, 12, 23, tzinfo=config.zone).astimezone(UTC)
        assert day_total_day(stored, config) == date(2026, 12, 23)
        start, end = day_total_window(date(2026, 12, 23), date(2026, 12, 24), config)
        assert start <= stored < end


def test_a_day_total_from_a_trip_stays_on_its_date() -> None:
    home = AnalyticalTime("Europe/Istanbul", 0)
    for away in ("America/Los_Angeles", "Asia/Kolkata", "Asia/Tokyo"):
        stored = datetime(2026, 12, 23, tzinfo=ZoneInfo(away))
        assert day_total_day(stored, home) == date(2026, 12, 23)


@pytest.mark.parametrize("day", [date(2026, 3, 8), date(2026, 11, 1)])
def test_a_day_total_on_a_clock_change_day_is_in_exactly_one_window(day: date) -> None:
    config = AnalyticalTime("America/Los_Angeles", 0)
    stored = datetime(day.year, day.month, day.day, tzinfo=config.zone).astimezone(UTC)
    hits = [
        shift
        for shift in range(-2, 3)
        if (first := day + timedelta(days=shift))
        and day_total_window(first, first + timedelta(days=1), config)[0]
        <= stored
        < day_total_window(first, first + timedelta(days=1), config)[1]
    ]
    assert hits == [0]
