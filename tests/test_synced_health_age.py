from dataclasses import replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from analysis.statistical.health_age import (
    HealthAgeSample,
    HealthHabits,
    read_synced_health_age,
    score_health_age,
)


def test_sync_uses_independent_writers_and_apple_day_totals() -> None:
    now = datetime(2026, 10, 1, 12, tzinfo=UTC)
    samples = []
    for days_ago in range(1, 17):
        day = (now - timedelta(days=days_ago)).replace(hour=0)
        samples.extend(
            (
                HealthAgeSample(
                    "vital.resting_heart_rate", day, day, number=61, writer="com.example.one"
                ),
                HealthAgeSample(
                    "sleep.stage",
                    day,
                    day + timedelta(hours=7),
                    code="deep",
                    writer="com.example.one",
                ),
                HealthAgeSample(
                    "sleep.stage",
                    day,
                    day + timedelta(hours=4),
                    code="core",
                    writer="com.example.one",
                ),
                HealthAgeSample("activity.steps", day, day + timedelta(days=1), number=9000),
                HealthAgeSample(
                    "activity.exercise_minutes", day, day + timedelta(days=1), number=60
                ),
            )
        )
        if days_ago <= 14:
            samples.extend(
                (
                    HealthAgeSample(
                        "vital.resting_heart_rate", day, day, number=84, writer="com.example.two"
                    ),
                    HealthAgeSample(
                        "sleep.stage",
                        day,
                        day + timedelta(hours=4),
                        code="deep",
                        writer="com.example.two",
                    ),
                )
            )

    synced = read_synced_health_age(samples, now=now, age=29)
    assert synced.reading.resting_source == "com.example.one"
    assert synced.reading.sleep_source == "com.example.one"
    assert synced.reading.habits == HealthHabits(61, 9000, 7, 420)
    expected = score_health_age(HealthHabits(61, 9000, 7, 420), age=29)
    assert synced.reading.score.health_age == pytest.approx(expected.health_age)
    assert not synced.writer_backfill_needed

    legacy = HealthAgeSample("vital.resting_heart_rate", now, now, number=67)
    incomplete = read_synced_health_age([*samples, legacy], now=now, age=29)
    assert incomplete.writer_backfill_needed
    assert incomplete.reading.score.health_age is None


def test_resting_writer_does_not_use_timestamps_outside_phone_recent_read():
    now = datetime(2026, 10, 1, 12, tzinfo=UTC)
    samples = []
    for days_ago in range(15, 29):
        midnight = (now - timedelta(days=days_ago)).replace(hour=0)
        for writer, hours, bpm in (("a", 1, 61), ("b", 2, 84)):
            at = midnight + timedelta(hours=hours)
            samples.append(
                HealthAgeSample("vital.resting_heart_rate", at, at, number=bpm, writer=writer)
            )

    reading = read_synced_health_age(samples, now=now, age=29).reading
    assert reading.resting_source == "a"
    assert reading.habits.resting_heart_rate == 61
    assert reading.days["resting_heart_rate"] == 14


def test_read_uses_local_midnight_for_daily_totals_and_noon_for_sleep():
    now = datetime(2026, 10, 1, 16, tzinfo=ZoneInfo("America/Los_Angeles"))
    samples = []
    for days_ago in range(1, 15):
        midnight = (now - timedelta(days=days_ago)).replace(hour=0)
        before_noon = midnight.replace(hour=11, minute=55)
        previous_evening = (midnight - timedelta(days=1)).replace(hour=23)
        samples.extend(
            [
                HealthAgeSample(
                    "sleep.stage",
                    before_noon,
                    before_noon + timedelta(minutes=5),
                    code="core",
                    writer="a",
                ),
                HealthAgeSample(
                    "sleep.stage",
                    previous_evening,
                    previous_evening + timedelta(hours=7),
                    code="deep",
                    writer="a",
                ),
                HealthAgeSample(
                    "activity.steps", midnight, midnight + timedelta(days=1), number=9000
                ),
            ]
        )

    reading = read_synced_health_age(samples, now=now, age=29).reading
    assert reading.days["sleep_hours"] == 14
    assert reading.habits.sleep_hours == pytest.approx(7 + 5 / 60)
    assert reading.habits.steps == 9000


def test_totals_from_a_different_calendar_are_flagged_instead_of_averaged_selectively():
    now = datetime(2026, 10, 29, 16, tzinfo=ZoneInfo("America/Los_Angeles"))
    samples = []
    for days_ago in range(1, 29):
        day = (now - timedelta(days=days_ago)).date()
        zone = now.tzinfo if days_ago <= 14 else ZoneInfo("America/New_York")
        start = datetime.combine(day, datetime.min.time(), zone)
        samples.append(
            HealthAgeSample(
                "activity.steps",
                start,
                start + timedelta(days=1),
                number=9000 if days_ago <= 14 else 4000,
            )
        )

    synced = read_synced_health_age(samples, now=now, age=29)
    assert synced.daily_totals_need_backfill == ("steps",)
    assert synced.reading.habits.steps is None


def test_sleep_uses_complete_nights_then_writer_id_and_excludes_naps_alone():
    now = datetime(2026, 12, 10, 11, tzinfo=UTC)
    samples = []
    for ago in range(15):
        day = (now - timedelta(days=ago)).replace(hour=0)
        for writer, hours in (("b", 9), ("a", 6)):
            if ago or writer == "b":
                samples.append(
                    HealthAgeSample(
                        "sleep.stage", day, day + timedelta(hours=hours), code="core", writer=writer
                    )
                )
        afternoon = day.replace(hour=14)
        samples.append(
            HealthAgeSample(
                "sleep.stage", afternoon, afternoon + timedelta(hours=1), code="deep", writer="nap"
            )
        )
    reading = read_synced_health_age(samples, now=now, age=35).reading
    assert reading.sleep_source == "a"
    assert reading.habits.sleep_hours == 6
    assert reading.days["sleep_hours"] == 14


def _name_history():
    now = datetime(2026, 10, 1, 12, tzinfo=UTC)
    samples = []
    for ago in range(1, 31):
        day = (now - timedelta(days=ago)).replace(hour=0)
        samples.extend(
            (
                HealthAgeSample("vital.resting_heart_rate", day, day, number=64, name_key="watch"),
                HealthAgeSample(
                    "sleep.stage", day, day + timedelta(hours=7), code="core", name_key="watch"
                ),
                HealthAgeSample("activity.steps", day, day + timedelta(days=1), number=9000),
                HealthAgeSample(
                    "activity.exercise_minutes", day, day + timedelta(days=1), number=60
                ),
            )
        )
    return now, samples


def test_source_conflicts_affect_only_the_habit_with_the_collision():
    now, rows = _name_history()
    day = rows[0].start
    later = day + timedelta(hours=10)
    rate = HealthAgeSample("vital.resting_heart_rate", later, later, number=74, name_key="watch")
    sleep = HealthAgeSample(
        "sleep.stage", day + timedelta(hours=6), later, code="rem", name_key="watch"
    )
    for extra, missing in [(rate, "resting_heart_rate"), (sleep, "sleep_hours")]:
        for writer in (None, "org.watch"):
            alternatives = [
                replace(
                    extra,
                    writer=writer,
                    start=extra.start - timedelta(days=i),
                    end=extra.end - timedelta(days=i),
                    number=90 if extra.number else None,
                )
                for i in range(30)
            ]
            mixed = read_synced_health_age([*rows, *alternatives], now=now, age=42)
            assert mixed.writer_match_ambiguous
            assert mixed.reading.score.missing == (
                (missing, "cardio_minutes") if missing == "resting_heart_rate" else (missing,)
            )


def test_adjacent_stages_and_equal_resting_values_are_not_a_collision():
    now, rows = _name_history()
    rows.append(
        replace(rows[1], start=rows[1].end, end=rows[1].end + timedelta(hours=1), code="rem")
    )
    rows.append(replace(rows[0], writer="org.watch"))
    reading = read_synced_health_age(rows, now=now, age=42)
    assert reading.used_source_names
    assert not reading.writer_match_ambiguous
    assert reading.reading.habits.sleep_hours == pytest.approx(7 + 1 / 30)
    assert reading.reading.score.health_age is not None


def test_one_watch_with_a_few_short_nights_still_has_an_estimate():
    now, rows = _name_history()
    for index in range(1, len(rows), 12):
        rows[index] = replace(rows[index], end=rows[index].start + timedelta(hours=5))
    result = read_synced_health_age(rows, now=now, age=42)
    assert not result.writer_match_ambiguous
    assert result.reading.score.health_age is not None


def test_tie_between_names_cannot_be_broken_by_an_arbitrary_stream_key():
    now, rows = _name_history()
    other = [
        replace(row, name_key="ring", number=90)
        for row in rows
        if row.metric == "vital.resting_heart_rate"
    ]
    result = read_synced_health_age([*rows, *other], now=now, age=42)
    assert result.reading.score.health_age is None
    assert result.writer_match_ambiguous


@pytest.mark.parametrize(("second", "shown"), [(71, True), (73, False)])
def test_compare_both_resting_sources_with_each_other_not_only_the_combined_mean(second, shown):
    now, rows = _name_history()
    # The two possible rates lie on opposite sides of the limit. Each
    # rate by itself is less than half a year away from the combined mean.
    extra = [
        replace(
            row,
            number=second,
            start=row.start + timedelta(hours=10),
            end=row.end + timedelta(hours=10),
        )
        for row in rows
        if row.metric == "vital.resting_heart_rate"
    ]
    result = read_synced_health_age([*rows, *extra], now=now, age=42)
    assert (result.reading.score.health_age is not None) == shown
    assert result.writer_match_ambiguous != shown


def test_large_sleep_overlap_is_independent_of_an_identified_resting_source():
    now, rows = _name_history()
    rows = [
        replace(row, writer="org.watch") if row.metric == "vital.resting_heart_rate" else row
        for row in rows
    ]
    extra = [
        replace(row, end=row.start + timedelta(hours=4))
        for row in rows
        if row.metric == "sleep.stage"
    ]
    result = read_synced_health_age([*rows, *extra], now=now, age=42)
    assert result.reading.score.missing == ("sleep_hours",)
    assert result.reading.habits.resting_heart_rate == 64
    assert result.reading.habits.cardio_minutes == 420


def test_slightly_overlapping_stages_under_a_sleep_block_do_not_erase_the_night():
    now, rows = _name_history()
    extra = []
    for row in rows:
        if row.metric == "sleep.stage":
            extra.extend(
                [
                    replace(row, code="asleep"),
                    replace(row, code="deep", end=row.start + timedelta(hours=2, seconds=1)),
                    replace(row, code="rem", start=row.start + timedelta(hours=2)),
                ]
            )
    result = read_synced_health_age([*rows, *extra], now=now, age=42)
    assert result.reading.habits.sleep_hours == 7
    assert result.reading.score.health_age is not None
