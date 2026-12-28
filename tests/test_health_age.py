from datetime import UTC, date, datetime, timedelta

import pytest
from analysis.statistical.health_age import (
    DailyWriter,
    HealthHabits,
    WorkoutMinute,
    project_health_age,
    read_health_age,
    score_health_age,
)


# Shared with HealthAgeTests.swift and the original HealthSave calculator spec.
@pytest.mark.parametrize(
    ("resting", "steps", "sleep", "cardio", "expected"),
    [
        (60, 9_000, 7.0, 420, -2.9978),
        (55, 12_000, 7.5, 600, -3.2905),
        (68, 5_000, 6.5, 90, 2.2655),
        (68, 7_000, 6.5, 90, 1.0452),
        (68, 7_000, 6.5, 150, 0.5317),
        (68, 5_000, 5.5, 90, 3.0668),
        (60, 8_000, 6.0, 114, 0.0),
        (70, 8_000, 9.0, 115, 0.5438),
        (90, 0, 10.0, 245, 7.5615),
        (100, 20_000, 4.0, 418, 2.9655),
        (61, 8_500, 5.0, 500, -1.3284),
        (75, 3_000, 9.5, 300, 3.1909),
    ],
)
def test_reference_rows_match_iphone(resting, steps, sleep, cardio, expected):
    result = score_health_age(HealthHabits(resting, steps, sleep, cardio), age=29)

    assert result.difference == pytest.approx(expected, abs=0.0005)
    assert result.health_age == pytest.approx(29 + expected, abs=0.0005)


def test_missing_habit_keeps_parts_but_withholds_the_total():
    result = score_health_age(HealthHabits(60, 9_000, None, 420), age=29)

    assert result.missing == ("sleep_hours",)
    assert set(result.parts) == {"resting_heart_rate", "steps", "cardio_minutes"}
    assert result.difference is None
    assert result.health_age is None


def test_floor_changes_the_displayed_difference():
    result = score_health_age(HealthHabits(55, 12_000, 7.5, 600), age=19)

    assert result.health_age == 18
    assert result.difference == pytest.approx(-3.2905, abs=0.0005)
    assert result.shown_difference == -1


TODAY = date(2026, 11, 12)


def days(first, last, value):
    return {TODAY - timedelta(days=offset): value for offset in range(first, last + 1)}


def test_the_same_ninety_day_account_matches_the_iphone_and_projects_two_futures():
    reading = read_health_age(
        today=TODAY,
        age=29,
        resting_writers=[
            DailyWriter("watch", days(1, 90, 60)),
            DailyWriter("ring", days(31, 70, 50)),
        ],
        sleep_writers=[DailyWriter("watch", days(1, 20, 5)), DailyWriter("ring", days(1, 90, 7))],
        steps=days(1, 90, 9_000) | days(0, 0, 1_000_000) | days(91, 91, 1_000_000),
        exercise=days(1, 90, 60),
        workout_minutes=[],
    )

    assert reading.resting_source == "watch"
    assert reading.sleep_source == "ring"
    assert reading.days == dict.fromkeys(reading.days, 90)
    assert reading.habits == HealthHabits(60, 9_000, 7, 420)
    assert reading.score.health_age == pytest.approx(26.0022, abs=0.0005)

    projected = project_health_age(
        reading.habits, 29, steps=12_000, sleep_hours=7.5, cardio_minutes=600
    )

    assert projected.health_age == pytest.approx(25.7095, abs=0.0005)
    assert projected.parts["resting_heart_rate"] == reading.score.parts["resting_heart_rate"]


def test_fourteen_days_are_required_and_exercise_rest_days_count():
    reading = read_health_age(
        today=TODAY,
        age=None,
        resting_writers=[DailyWriter("watch", days(1, 14, 60))],
        sleep_writers=[DailyWriter("watch", days(1, 13, 7))],
        steps=days(1, 14, 9_000),
        exercise=days(1, 6, 40),
        workout_minutes=[],
    )

    assert reading.habits.cardio_minutes == pytest.approx(120)
    assert reading.hard_minutes_counted is None
    assert reading.days["sleep_hours"] == 13
    assert reading.score.health_age is None
    assert reading.score.difference is None


def test_workout_minute_threshold_deduplication_and_daily_cap():
    day = TODAY - timedelta(days=1)
    start = datetime.combine(day, datetime.min.time(), tzinfo=UTC)
    workout = [
        WorkoutMinute(start, day, 132),
        WorkoutMinute(start, day, 150),
        WorkoutMinute(start + timedelta(minutes=1), day, 140),
        WorkoutMinute(start + timedelta(minutes=2), day, 131),
        WorkoutMinute(start + timedelta(minutes=3), day, 140),
    ]
    reading = read_health_age(
        today=TODAY,
        age=40,
        resting_writers=[DailyWriter("watch", days(1, 14, 60))],
        sleep_writers=[],
        steps={},
        exercise={day: 2.5},
        workout_minutes=workout,
    )

    assert reading.hard_minutes_counted == 2
    assert reading.habits.cardio_minutes == pytest.approx(2.5)


def test_equal_source_coverage_uses_the_latest_sample_before_id():
    newer = datetime(2026, 11, 11, 18, tzinfo=UTC)
    earlier = newer - timedelta(hours=1)
    reading = read_health_age(
        today=TODAY,
        age=None,
        resting_writers=[
            DailyWriter("a", days(1, 14, 65), earlier),
            DailyWriter("b", days(1, 14, 61), newer),
        ],
        sleep_writers=[],
        steps={},
        exercise={},
        workout_minutes=[],
    )

    assert reading.resting_source == "b"
    assert reading.habits.resting_heart_rate == 61


@pytest.mark.parametrize("age", [17, 111])
def test_age_outside_iphone_supported_range_does_not_drive_cardio_or_health_age(age):
    reading = read_health_age(
        today=TODAY,
        age=age,
        resting_writers=[DailyWriter("r", days(1, 14, 60))],
        sleep_writers=[DailyWriter("s", days(1, 14, 7))],
        steps=days(1, 14, 9000),
        exercise=days(1, 14, 60),
        workout_minutes=[],
    )
    assert reading.score.age is None
    assert reading.score.health_age is None
    assert reading.hard_minutes_counted is None
    assert reading.score.difference is not None


def test_changing_one_future_habit_keeps_the_remaining_iphone_readings():
    habits = HealthHabits(65, 5000, 7, 150)
    future = project_health_age(habits, 40, steps=8000)
    assert future == score_health_age(HealthHabits(65, 8000, 7, 150), 40)
