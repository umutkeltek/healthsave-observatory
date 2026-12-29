"""What a habit test says each day and at the end, without a database."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from analysis import habit_tests
from analysis.statistical import habit_test as rule
from storage.timescale.habit_tests import HabitTestRow

START = date(2026, 3, 2)
ROW = HabitTestRow(
    experiment_id=uuid4(),
    habit="no coffee after 14:00",
    label_with="no coffee after 14:00",
    label_without="coffee as usual",
    outcome_metric_id="vital.resting_heart_rate",
    start_date=START,
    drawn_order=rule.DESIGN.orders[7],
    drawn_at=datetime(2026, 3, 1, 20, tzinfo=UTC),
    rule_version=rule.RULE_VERSION,
    could_find=2.1,
    missed_days=(),
    ended_at=None,
    finished_on=None,
    answer=None,
    result=None,
    status="collecting",
)


def finished(answer: str, **result: object) -> HabitTestRow:
    found = {
        "days_with": 12,
        "days_without": 13,
        "difference": -2.04,
        "chance": 0.028,
        "detectable": 1.9,
        **result,
    }
    return replace(ROW, answer=answer, result=found, finished_on=START + timedelta(days=32))


def test_each_day_says_the_side_until_when_and_whether_it_changed() -> None:
    letters = {"with": "B", "without": "A"}
    seen = []
    previous = None
    for n in range(rule.TEST_DAYS):
        day = START + timedelta(days=n)
        status = habit_tests.status_of(ROW, day)
        assert letters[status.side_today] == ROW.drawn_order[n // 2]
        assert status.side_until >= day
        assert status.changes_today == (ROW.drawn_order[n // 2] != previous)
        assert status.label_today in (ROW.label_with, ROW.label_without)
        assert status.answer is None
        previous = ROW.drawn_order[n // 2]
        seen.append(status.side_today)
    assert seen.count("with") == seen.count("without") == 16


@pytest.mark.parametrize("day", [START - timedelta(days=1), START + timedelta(days=32)])
def test_before_and_after_the_test_no_side_is_in_force(day: date) -> None:
    status = habit_tests.status_of(ROW, day)
    assert (status.side_today, status.side_until, status.label_today) == (None, None, None)
    assert not status.changes_today


def test_a_day_not_managed_is_told_back() -> None:
    row = replace(ROW, missed_days=(START,))
    assert habit_tests.status_of(row, START).missed_today
    assert not habit_tests.status_of(row, START + timedelta(days=1)).missed_today


def test_it_changed_is_said_with_size_and_chance() -> None:
    assert habit_tests.answer_with_numbers(finished(rule.CHANGED)) == (
        "On days with “no coffee after 14:00” your resting heart rate was 2 bpm lower. "
        "Chance alone would give a difference this large about 1 time in 35."
    )
    sleep = replace(finished(rule.CHANGED, difference=1021.6), outcome_metric_id="sleep.duration")
    assert "your sleep was 1,022 minutes longer" in habit_tests.answer_with_numbers(sleep)


@pytest.mark.parametrize(
    ("metric", "with_habit", "without", "difference", "words"),
    [
        ("vital.resting_heart_rate", 55.2727, 60.7273, -5.4545, "was 5.4 bpm lower"),
        ("sleep.duration", 430.4, 409.6, 20.8, "was 20 minutes longer"),
        # The page rounds a half up: 56.3 and 54.0 stand there.
        ("vital.resting_heart_rate", 56.25, 54.0, 2.25, "was 2.3 bpm higher"),
        ("sleep.duration", 412.5, 400.0, 12.5, "was 13 minutes longer"),
        # Two averages that look the same do not hide the difference.
        ("vital.resting_heart_rate", 56.14, 56.06, 0.08, "was 0.1 bpm higher"),
    ],
)
def test_the_note_names_the_same_difference_as_the_page(
    metric: str, with_habit: float, without: float, difference: float, words: str
) -> None:
    found = finished(
        rule.CHANGED, mean_with=with_habit, mean_without=without, difference=difference
    )
    said = habit_tests.answer_with_numbers(replace(found, outcome_metric_id=metric))
    assert words in said


def test_no_clear_difference_says_what_could_have_been_seen() -> None:
    assert habit_tests.answer_with_numbers(finished(rule.NO_CLEAR_DIFFERENCE)) == (
        "No clear difference in your resting heart rate, on 12 days with and 13 days without. "
        "The test could have shown a difference of about 1.9 bpm or more."
    )
    unknown = finished(rule.NO_CLEAR_DIFFERENCE, detectable=None)
    assert "could have shown" not in habit_tests.answer_with_numbers(unknown)


def test_not_enough_days_says_how_many_there_were() -> None:
    row = finished(rule.NOT_ENOUGH_DAYS, days_with=3, difference=None, chance=None)
    assert habit_tests.answer_with_numbers(row) == (
        "Not enough days: 3 days with and 13 days without had a value for resting heart rate. "
        "Each side needs 6."
    )


@pytest.mark.parametrize("answer", sorted(habit_tests.PLAIN_ANSWERS))
def test_the_plain_answer_has_no_number_no_metric_and_none_of_the_words(answer: str) -> None:
    plain = habit_tests.status_of(finished(answer), START + timedelta(days=33)).answer
    assert plain
    assert not any(character.isdigit() for character in plain)
    for private in ("coffee", "14:00", *(result.name for result in habit_tests.RESULTS)):
        assert private not in plain


@pytest.mark.parametrize(("chance", "n"), [(0.05, 20), (0.028, 35), (1 / 3794, 3794), (1.0, 1)])
def test_one_time_in_n_is_never_rounded_up(chance: float, n: int) -> None:
    assert habit_tests.one_in(chance) == n


def test_every_result_is_a_metric_the_ontology_knows() -> None:
    from contracts.ontology import REGISTRY

    assert all(REGISTRY.get(result.metric_id) for result in habit_tests.RESULTS)


@pytest.mark.parametrize("words", ["", "   ", "x" * 201, "two\nlines", "nul\x00"])
def test_words_the_table_would_refuse_stop_at_the_request(words: str) -> None:
    from pydantic import ValidationError
    from server.api.v2_habit_tests import StartHabitTestRequest

    good = {
        "habit": "  no coffee after 14:00 ☕️ ",
        "label_with": "no coffee",
        "label_without": "coffee as usual",
        "outcome_metric_id": "vital.resting_heart_rate",
    }
    assert StartHabitTestRequest(**good).habit == "no coffee after 14:00 ☕️"
    with pytest.raises(ValidationError):
        StartHabitTestRequest(**(good | {"label_without": words}))


async def test_the_worker_keeps_looking_after_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    from worker import habit_answers

    looks = []

    async def finish(_session: object) -> bool:
        looks.append(1)
        if len(looks) == 1:
            raise RuntimeError("the database is away")
        return True

    monkeypatch.setattr(habit_answers, "finish_if_due", finish)
    task = asyncio.create_task(habit_answers.answer_finished_tests(nullcontext_session, every=0))
    try:
        for _ in range(20):
            await asyncio.sleep(0)
        assert len(looks) > 1
        assert not task.done()
    finally:
        task.cancel()
    assert habit_answers.LOOK_EVERY_SECONDS <= 3600


@asynccontextmanager
async def nullcontext_session() -> AsyncIterator[None]:
    yield None
