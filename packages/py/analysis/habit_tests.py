"""A fair test of one habit, from the start to the answer.

The person writes a habit in their own words and chooses one result. The server
draws the order of the days, says each day which side is in force, and gives one
of three answers when the 32 days are over. The rule is pure and lives in
:mod:`analysis.statistical.habit_test`; this module reads the data, keeps the
state and writes the sentences. ``docs/habit-tests.md`` says it in plain words.

The habit is private. It is never logged and never given to an AI prompt.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from typing import TYPE_CHECKING, Any
from uuid import UUID

from contracts._base import DEFAULT_OWNER_ID, DEFAULT_WORKSPACE_ID
from contracts.aggregation import AggregationScope
from contracts.analytical_time import AnalyticalTime, analytical_day, analytical_window
from normalization.fusion import preferred_read_scope

from .statistical import habit_test as rule
from .statistical.habit_test import (
    CHANGED,
    NO_CLEAR_DIFFERENCE,
    NOT_ENOUGH_DAYS,
    TEST_DAYS,
    WITH,
)
from .statistical.metric_days import metric_window
from .statistical.nights import minutes_asleep_by_day

if TYPE_CHECKING:
    from storage.timescale.habit_tests import HabitTestRow

SLEEP = "sleep.duration"
_STAGE_ROWS = 200_000

# With no later data the devices may have been off: the answer does not wait
# longer than this after the last day.
WAIT_FOR_DATA_DAYS = 2
_HISTORY_PERIODS = 3


@dataclass(frozen=True)
class Result:
    """Something a test can measure, and how a sentence speaks of it."""

    metric_id: str
    name: str
    unit: str
    decimals: int = 0
    more: str = "higher"
    less: str = "lower"


# Measures that come by themselves on most days and can differ from one day to
# the next. Weight moves too slowly for sides of two days. Blood sugar is left
# out because people act on it on medical advice.
RESULTS: tuple[Result, ...] = (
    Result("vital.resting_heart_rate", "resting heart rate", "bpm", 1),
    Result("vital.hrv_sdnn", "heart rate variability", "ms", 1),
    Result("vital.hrv_rmssd", "heart rate variability (RMSSD)", "ms", 1),
    Result(SLEEP, "sleep", "minutes", 0, "longer", "shorter"),
    Result("vital.respiratory_rate", "breathing rate", "breaths per minute", 1),
    Result("vital.walking_heart_rate_average", "heart rate while walking", "bpm", 1),
    Result("activity.steps", "step count", "steps"),
    Result("activity.active_energy", "active energy", "kcal"),
    Result("activity.exercise_minutes", "exercise time", "minutes", 0, "longer", "shorter"),
)
_BY_ID = {result.metric_id: result for result in RESULTS}


class HabitTestError(ValueError):
    """The request cannot be carried out; the text says why and is safe to show."""


class AnotherTestRunsError(HabitTestError):
    pass


class TestEndedError(HabitTestError):
    def __init__(self) -> None:
        super().__init__("This test has ended.")


def result_for(metric_id: str) -> Result:
    known = _BY_ID.get(metric_id)
    if known is not None:
        return known
    # A result a later version offered and this one does not know.
    return Result(metric_id, metric_id.rsplit(".", 1)[-1].replace("_", " "), "")


# ──────────────────────────────────────────────────────────────────────
#  One value per day
# ──────────────────────────────────────────────────────────────────────


def _most_days(by_source: dict[str, dict[date, float]], until: date) -> dict[date, float]:
    """The device with the most days before ``until``.

    Two devices measure the same body differently, so a day averaged over both
    would move when one of them was off. Which device it is depends only on the
    days that have a value, never on the values or on the drawn order.
    """
    if not by_source:
        return {}
    return max(by_source.items(), key=lambda item: (sum(day < until for day in item[1]), item[0]))[
        1
    ]


async def daily_values(
    session: Any,
    metric_id: str,
    first: date,
    after_last: date,
    time_basis: AnalyticalTime,
    *,
    chosen_before: date | None = None,
) -> dict[date, float]:
    """One value per local day from ``first`` until ``after_last``, from one device.

    ``chosen_before``: only days before it decide which device that is.
    """
    from storage.defaults import daily_bucket_query, time_series_query_service

    owner = {"owner_id": DEFAULT_OWNER_ID, "workspace_id": DEFAULT_WORKSPACE_ID}
    by_source: dict[str, dict[date, float]] = {}
    if metric_id == SLEEP:
        start, end = analytical_window(first - timedelta(days=1), after_last, time_basis)
        points = await time_series_query_service().query_series(
            session, **owner, metric_id="sleep.stage", start=start, end=end, limit=_STAGE_ROWS
        )
        stages: dict[str, list] = {}
        for point in points:
            if point.code:
                source = point.stream_id or point.source_id
                stages.setdefault(source, []).append((point.t, point.interval_end, point.code))
        by_source = {s: minutes_asleep_by_day(found, time_basis) for s, found in stages.items()}
    else:
        start, end = metric_window(metric_id, first, after_last, time_basis)
        scope = preferred_read_scope(metric_id)
        buckets = await daily_bucket_query().query_daily_buckets(
            session,
            **owner,
            metric_id=metric_id,
            start=start,
            end=end,
            time_zone=time_basis.time_zone,
            day_boundary_minutes=time_basis.day_boundary_minutes,
        )
        for bucket in buckets:
            if bucket.aggregation_scope != scope:
                continue
            total = scope != AggregationScope.INTERVAL_COMPONENT
            value = bucket.latest if total else bucket.mean
            if value is not None:
                source = bucket.stream_id or bucket.source_id
                by_source.setdefault(source, {})[bucket.day] = value
    inside = {
        source: {day: value for day, value in days.items() if first <= day < after_last}
        for source, days in by_source.items()
    }
    return _most_days(inside, chosen_before or after_last)


# ──────────────────────────────────────────────────────────────────────
#  Before the start
# ──────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Choice:
    """A result the person can choose, or could if it came more often."""

    result: Result
    days: int  # with a value, out of the last 32
    could_find: float | None

    @property
    def enough(self) -> bool:
        return self.days >= rule.FEWEST_DAYS_BEFORE and self.could_find is not None


@lru_cache(maxsize=64)
def _could_find(values: tuple[tuple[date, float], ...], today: date) -> float | None:
    return rule.detectable_from_history(dict(values), today)


async def _choice(session: Any, result: Result, today: date, time_basis: AnalyticalTime) -> Choice:
    first = today - timedelta(days=TEST_DAYS * _HISTORY_PERIODS)
    values = await daily_values(session, result.metric_id, first, today, time_basis)
    days = sum(1 for day in values if day >= today - timedelta(days=TEST_DAYS))
    could_find = None
    if days >= rule.FEWEST_DAYS_BEFORE:
        # Some tenths of a second of arithmetic per result: not on the event loop.
        could_find = await asyncio.to_thread(_could_find, tuple(sorted(values.items())), today)
    return Choice(result, days, could_find)


async def choices(session: Any, today: date, time_basis: AnalyticalTime) -> list[Choice]:
    """Every result that has data, the ones with enough days first."""
    found = [await _choice(session, result, today, time_basis) for result in RESULTS]
    return sorted((c for c in found if c.days), key=lambda c: not c.enough)


async def start(
    session: Any,
    *,
    habit: str,
    label_with: str,
    label_without: str,
    outcome_metric_id: str,
    today: date,
    time_basis: AnalyticalTime,
) -> HabitTestRow:
    """Draw the order and write the test. The first day is tomorrow."""
    from storage.defaults import habit_test_repository

    result = _BY_ID.get(outcome_metric_id)
    if result is None:
        raise HabitTestError("Choose one of the results in the list.")
    if label_with.casefold() == label_without.casefold():
        raise HabitTestError("The two sides need different words.")
    choice = await _choice(session, result, today, time_basis)
    if not choice.enough:
        raise HabitTestError(
            f"This result had a value on {choice.days} of the last {TEST_DAYS} days. "
            f"A test needs at least {rule.FEWEST_DAYS_BEFORE}."
        )
    row = await habit_test_repository().start(
        session,
        habit=habit,
        label_with=label_with,
        label_without=label_without,
        outcome_metric_id=outcome_metric_id,
        # Today is partly over: the person could not live a whole day by it.
        start_date=today + timedelta(days=1),
        drawn_order=rule.draw_order(),
        block_days=rule.DESIGN.block_days,
        rule_version=rule.RULE_VERSION,
        could_find=choice.could_find,
    )
    if row is None:
        await session.rollback()
        raise AnotherTestRunsError("One test at a time: stop the test that runs, or let it end.")
    await session.commit()
    return row


# ──────────────────────────────────────────────────────────────────────
#  While it runs
# ──────────────────────────────────────────────────────────────────────


def after_test(row: HabitTestRow) -> date:
    return row.start_date + timedelta(days=TEST_DAYS)


@dataclass(frozen=True)
class CountedDays:
    """Days that count and already have a value. No values: nobody peeks."""

    with_habit: int
    without_habit: int


async def counted_so_far(
    session: Any, row: HabitTestRow, today: date, time_basis: AnalyticalTime
) -> CountedDays:
    until = min(today, after_test(row))
    if until <= row.start_date:
        return CountedDays(0, 0)
    values = await daily_values(session, row.outcome_metric_id, row.start_date, until, time_basis)
    sides = [
        side
        for day, side in rule.counted_days(row.drawn_order, row.start_date).items()
        if day in values
    ]
    return CountedDays(sides.count(WITH), len(sides) - sides.count(WITH))


async def mark_day(
    session: Any, row: HabitTestRow, *, day: date, missed: bool, today: date
) -> None:
    from storage.defaults import habit_test_repository

    if not row.start_date <= day <= min(today, rule.last_day(row.start_date)):
        raise HabitTestError("Only days of the test up to today can be marked.")
    changed = await habit_test_repository().mark_day(
        session, experiment_id=row.experiment_id, day=day, missed=missed
    )
    if not changed:
        raise TestEndedError
    await session.commit()


async def stop(session: Any, row: HabitTestRow) -> None:
    from storage.defaults import habit_test_repository

    if not await habit_test_repository().stop(session, experiment_id=row.experiment_id):
        raise TestEndedError
    await session.commit()


# ──────────────────────────────────────────────────────────────────────
#  The answer
# ──────────────────────────────────────────────────────────────────────


def _stored(judgement: rule.Judgement, row: HabitTestRow, time_basis: AnalyticalTime) -> dict:
    data: dict[str, Any] = asdict(judgement)
    data.pop("answer")
    data["stretches"] = [
        {**stretch, "first": stretch["first"].isoformat(), "last": stretch["last"].isoformat()}
        for stretch in data["stretches"]
    ]
    data["days_missed"] = len(row.missed_days)
    data["analytical_time"] = {
        "time_zone": time_basis.time_zone,
        "day_boundary": time_basis.boundary_label,
    }
    return data


async def finish_if_due(session: Any, now: datetime | None = None) -> bool:
    """Give the running test its answer, once its last day is complete.

    A value of a later day shows that the devices have sent everything until the
    end. Without one the answer still comes two days after the end.
    """
    from storage.defaults import (
        experiment_repository,
        habit_test_repository,
        saved_analytical_time,
    )

    rows = await habit_test_repository().list(session)
    row = next((r for r in rows if r.running), None)
    if row is None:
        return False
    time_basis = await saved_analytical_time(session)
    today = analytical_day(now or datetime.now(tz=UTC), time_basis)
    end = after_test(row)
    if today < end:
        return False
    # A server that was off can come back weeks later, to a person with a new
    # device: only the days of the test decide which device is read.
    values = await daily_values(
        session,
        row.outcome_metric_id,
        row.start_date,
        today + timedelta(days=1),
        time_basis,
        chosen_before=end,
    )
    if today < end + timedelta(days=WAIT_FOR_DATA_DAYS) and not any(day >= end for day in values):
        return False

    judgement = await asyncio.to_thread(rule.judge, values, row.drawn_order, row.start_date)
    stored = _stored(judgement, row, time_basis)
    finished = await habit_test_repository().finish(
        session,
        experiment_id=row.experiment_id,
        finished_on=today,
        answer=judgement.answer,
        result=stored,
    )
    if not finished:
        await session.rollback()
        return False
    # The place where earlier versions look for the result of an experiment.
    await experiment_repository().insert_result(
        session,
        experiment_id=row.experiment_id,
        kind="controlled",
        direction=_direction(judgement),
        diff=judgement.difference,
        effect_size=None,
        p_value=judgement.chance,
        inference={
            CHANGED: "significant",
            NO_CLEAR_DIFFERENCE: "not_significant",
            NOT_ENOUGH_DAYS: "insufficient",
        }[judgement.answer],
        summary=PLAIN_ANSWERS[judgement.answer],
        structured_data={
            "outcome": {
                "n_a": judgement.days_without,
                "n_b": judgement.days_with,
                "mean_a": judgement.mean_without,
                "mean_b": judgement.mean_with,
            },
            "rule_version": row.rule_version,
        },
    )
    await session.commit()
    return True


def _direction(judgement: rule.Judgement) -> str:
    if judgement.answer != CHANGED:
        return "unknown" if judgement.answer == NOT_ENOUGH_DAYS else "flat"
    return "increase" if (judgement.difference or 0.0) > 0 else "decrease"


# ──────────────────────────────────────────────────────────────────────
#  Sentences
# ──────────────────────────────────────────────────────────────────────

# No number, no metric and none of the person's words: a message may pass
# through a service that others run.
PLAIN_ANSWERS = {
    CHANGED: "Your test is over. It changed: the days with the habit were different.",
    NO_CLEAR_DIFFERENCE: "Your test is over. No clear difference between the two sides.",
    NOT_ENOUGH_DAYS: "Your test is over. Too few days had data for an answer.",
}


def _rounded(value: float, result: Result) -> Decimal:
    """As the page rounds it: a half goes up, where Python's own rounding goes to the even digit."""
    return Decimal(value).quantize(Decimal(1).scaleb(-result.decimals), ROUND_HALF_UP)


def _shown_difference(found: dict[str, Any], result: Result) -> float | Decimal:
    """The difference of the two averages as the page shows them, so that note and page agree."""
    difference, on, off = found["difference"], found.get("mean_with"), found.get("mean_without")
    if on is None or off is None:
        return difference
    shown = _rounded(on, result) - _rounded(off, result)
    return shown if shown * Decimal(difference) > 0 else difference


def _amount(size: float | Decimal, result: Result) -> str:
    text = f"{_rounded(size, result):,}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return f"{text} {result.unit}".strip()


def one_in(chance: float) -> int:
    """N in "about 1 time in N", rounded down so that it never oversells."""
    return max(1, int(1 / chance + 1e-9))


def answer_with_numbers(row: HabitTestRow) -> str | None:
    """The answer in one or two sentences, as part of a message."""
    if row.answer is None or row.result is None:
        return None
    found, result = row.result, result_for(row.outcome_metric_id)
    days = f"{found['days_with']} days with and {found['days_without']} days without"
    if row.answer == NOT_ENOUGH_DAYS:
        return (
            f"Not enough days: {days} had a value for {result.name}. "
            f"Each side needs {rule.FEWEST_DAYS_PER_SIDE}."
        )
    difference = found["difference"]
    if row.answer == CHANGED:
        word = result.more if difference > 0 else result.less
        size = _amount(abs(_shown_difference(found, result)), result)
        return (
            f"On days with “{row.label_with}” your {result.name} was "
            f"{size} {word}. Chance alone would give a "
            f"difference this large about 1 time in {one_in(found['chance']):,}."
        )
    could = found["detectable"]
    tail = (
        f" The test could have shown a difference of about {_amount(could, result)} or more."
        if could is not None
        else ""
    )
    return f"No clear difference in your {result.name}, on {days}.{tail}"


# ──────────────────────────────────────────────────────────────────────
#  For the daily and weekly message
# ──────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class HabitTestStatus:
    experiment_id: UUID
    habit: str
    side_today: str | None  # "with" | "without" | None before the start and after the end
    side_until: date | None  # last day of the present side
    changes_today: bool
    finished_on: date | None  # the day the answer was given
    answer: str | None  # no numbers, no metric names, none of the person's words
    answer_with_numbers: str | None
    label_today: str | None = None  # the person's words for today's side
    missed_today: bool = False
    ended_at: datetime | None = None


def status_of(row: HabitTestRow, today: date) -> HabitTestStatus:
    side = rule.stretch_on(row.drawn_order, row.start_date, today) if row.running else None
    return HabitTestStatus(
        experiment_id=row.experiment_id,
        habit=row.habit,
        side_today=side.side if side else None,
        side_until=side.last if side else None,
        changes_today=bool(side and side.first == today),
        finished_on=row.finished_on,
        answer=PLAIN_ANSWERS[row.answer] if row.answer else None,
        answer_with_numbers=answer_with_numbers(row),
        label_today=(row.label_with if side.side == WITH else row.label_without) if side else None,
        missed_today=today in row.missed_days,
        ended_at=row.ended_at,
    )


async def habit_test_status(session: Any, today: date) -> HabitTestStatus | None:
    """The test that runs, else the last one that got an answer, else None."""
    from storage.defaults import habit_test_repository

    rows = await habit_test_repository().list(session)
    row = next((r for r in rows if r.running), None) or next((r for r in rows if r.answer), None)
    return status_of(row, today) if row is not None else None


async def last_answer(session: Any, today: date) -> HabitTestStatus | None:
    """The last test that got an answer, also while a newer one runs."""
    from storage.defaults import habit_test_repository

    rows = await habit_test_repository().list(session)
    row = next((r for r in rows if r.answer), None)
    return status_of(row, today) if row is not None else None
