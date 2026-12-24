"""``/api/v2/habit-tests/*`` — a fair test of one habit in the person's own words.

The order of the days is drawn here and never shown ahead: a view holds the
sides up to today and no more. While a test runs it says how many days count,
never how the numbers look. The answer comes once, from the worker, when the
32 days are over. The flow is ``analysis.habit_tests``.
"""

from __future__ import annotations

import unicodedata
from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID

from analysis import habit_tests
from analysis.statistical import habit_test as rule
from contracts._base import V2Model
from contracts.analytical_time import AnalyticalTime, analytical_day
from fastapi import APIRouter, Depends, HTTPException
from pydantic import AfterValidator, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession
from storage.defaults import habit_test_repository, saved_analytical_time
from storage.ports import HabitTestRepository

from .deps import get_session, verify_api_key

router = APIRouter(prefix="/api/v2/habit-tests", dependencies=[Depends(verify_api_key)])

_REPO: HabitTestRepository = habit_test_repository()


def _plain_line(value: str) -> str:
    if any(unicodedata.category(character) in {"Cc", "Cs"} for character in value):
        raise ValueError("must be one line of text")
    return value


Words = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    AfterValidator(_plain_line),
]


class StartHabitTestRequest(V2Model):
    habit: Words
    label_with: Words
    label_without: Words
    outcome_metric_id: str


class HabitTestChoiceView(V2Model):
    metric_id: str
    days: int
    enough: bool
    could_find: float | None


class HabitTestChoicesResponse(V2Model):
    choices: list[HabitTestChoiceView]
    days_needed: int
    days_looked_at: int


class HabitTestSideView(V2Model):
    side: Literal["with", "without"]
    first: date
    last: date


class HabitTestTodayView(V2Model):
    side: Literal["with", "without"]
    until: date
    changes_today: bool
    missed: bool


class HabitTestStretchView(V2Model):
    side: Literal["with", "without"]
    first: date
    last: date
    with_value: int
    possible: int


class HabitTestResultView(V2Model):
    days_with: int
    days_without: int
    mean_with: float | None
    mean_without: float | None
    difference: float | None
    one_in: int | None
    detectable: float | None
    days_missed: int
    stretches: list[HabitTestStretchView]


class HabitTestView(V2Model):
    id: UUID
    habit: str
    label_with: str
    label_without: str
    outcome_metric_id: str
    status: Literal["running", "finished", "stopped"]
    start_date: date
    last_day: date
    total_days: int
    could_find: float | None
    day: date
    day_number: int
    today: HabitTestTodayView | None
    sides: list[HabitTestSideView]
    counted_with: int | None
    counted_without: int | None
    missed_days: list[date]
    finished_on: date | None
    answer: Literal["changed", "no_clear_difference", "not_enough_days"] | None
    result: HabitTestResultView | None


class HabitTestListResponse(V2Model):
    tests: list[HabitTestView]
    count: int


async def _clock(session: AsyncSession) -> tuple[AnalyticalTime, date]:
    time_basis = await saved_analytical_time(session)
    return time_basis, analytical_day(datetime.now(tz=UTC), time_basis)


def _result_view(result: dict) -> HabitTestResultView:
    chance = result["chance"]
    return HabitTestResultView(
        days_with=result["days_with"],
        days_without=result["days_without"],
        mean_with=result["mean_with"],
        mean_without=result["mean_without"],
        difference=result["difference"],
        one_in=habit_tests.one_in(chance) if chance else None,
        detectable=result["detectable"],
        days_missed=result["days_missed"],
        stretches=[HabitTestStretchView(**stretch) for stretch in result["stretches"]],
    )


async def _view(
    session: AsyncSession, row, time_basis: AnalyticalTime, today: date
) -> HabitTestView:
    now = habit_tests.status_of(row, today)
    counted = (
        await habit_tests.counted_so_far(session, row, today, time_basis) if row.running else None
    )
    day_number = (today - row.start_date).days + 1
    return HabitTestView(
        id=row.experiment_id,
        habit=row.habit,
        label_with=row.label_with,
        label_without=row.label_without,
        outcome_metric_id=row.outcome_metric_id,
        status="stopped" if row.stopped else "running" if row.running else "finished",
        start_date=row.start_date,
        last_day=rule.last_day(row.start_date),
        total_days=rule.TEST_DAYS,
        could_find=row.could_find,
        day=today,
        day_number=max(0, min(day_number, rule.TEST_DAYS + 1)),
        today=(
            HabitTestTodayView(
                side=now.side_today,
                until=now.side_until,
                changes_today=now.changes_today,
                missed=now.missed_today,
            )
            if now.side_today
            else None
        ),
        sides=[
            HabitTestSideView(side=part.side, first=part.first, last=part.last)
            for part in rule.stretches(row.drawn_order, row.start_date)
            if part.first <= today
        ],
        counted_with=counted.with_habit if counted else None,
        counted_without=counted.without_habit if counted else None,
        missed_days=list(row.missed_days),
        finished_on=row.finished_on,
        answer=row.answer,
        result=_result_view(row.result) if row.result else None,
    )


async def _found(session: AsyncSession, experiment_id: UUID):
    row = await _REPO.get(session, experiment_id=experiment_id)
    if row is None:
        raise HTTPException(status_code=404, detail="habit test not found")
    return row


@router.get("", response_model=HabitTestListResponse)
async def list_habit_tests(
    session: AsyncSession = Depends(get_session, scope="function"),
) -> HabitTestListResponse:
    """The test that runs and those before it, newest first."""
    time_basis, today = await _clock(session)
    rows = await _REPO.list(session)
    views = [await _view(session, row, time_basis, today) for row in rows]
    return HabitTestListResponse(tests=views, count=len(views))


@router.get("/choices", response_model=HabitTestChoicesResponse)
async def habit_test_choices(
    session: AsyncSession = Depends(get_session, scope="function"),
) -> HabitTestChoicesResponse:
    """Results a test can measure, with the difference each could find."""
    time_basis, today = await _clock(session)
    return HabitTestChoicesResponse(
        choices=[
            HabitTestChoiceView(
                metric_id=choice.result.metric_id,
                days=choice.days,
                enough=choice.enough,
                could_find=choice.could_find,
            )
            for choice in await habit_tests.choices(session, today, time_basis)
        ],
        days_needed=rule.FEWEST_DAYS_BEFORE,
        days_looked_at=rule.TEST_DAYS,
    )


@router.post("", response_model=HabitTestView, status_code=201)
async def start_habit_test(
    body: StartHabitTestRequest, session: AsyncSession = Depends(get_session, scope="function")
) -> HabitTestView:
    """Draw the order of the days and start tomorrow. One test at a time."""
    time_basis, today = await _clock(session)
    try:
        row = await habit_tests.start(
            session,
            habit=body.habit,
            label_with=body.label_with,
            label_without=body.label_without,
            outcome_metric_id=body.outcome_metric_id,
            today=today,
            time_basis=time_basis,
        )
    except habit_tests.AnotherTestRunsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except habit_tests.HabitTestError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return await _view(session, row, time_basis, today)


@router.post("/{experiment_id}/stop", response_model=HabitTestView)
async def stop_habit_test(
    experiment_id: UUID, session: AsyncSession = Depends(get_session, scope="function")
) -> HabitTestView:
    """End a running test now. A stopped test gives no answer."""
    row = await _found(session, experiment_id)
    try:
        await habit_tests.stop(session, row)
    except habit_tests.TestEndedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    time_basis, today = await _clock(session)
    return await _view(session, await _found(session, experiment_id), time_basis, today)


async def _mark(
    session: AsyncSession, experiment_id: UUID, day: date, missed: bool
) -> HabitTestView:
    row = await _found(session, experiment_id)
    time_basis, today = await _clock(session)
    try:
        await habit_tests.mark_day(session, row, day=day, missed=missed, today=today)
    except habit_tests.TestEndedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except habit_tests.HabitTestError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return await _view(session, await _found(session, experiment_id), time_basis, today)


@router.put("/{experiment_id}/missed-days/{day}", response_model=HabitTestView)
async def mark_day_missed(
    experiment_id: UUID, day: date, session: AsyncSession = Depends(get_session, scope="function")
) -> HabitTestView:
    """Mark a day "I did not manage it". It still counts and is shown at the end."""
    return await _mark(session, experiment_id, day, True)


@router.delete("/{experiment_id}/missed-days/{day}", response_model=HabitTestView)
async def unmark_day_missed(
    experiment_id: UUID, day: date, session: AsyncSession = Depends(get_session, scope="function")
) -> HabitTestView:
    """Take the mark back."""
    return await _mark(session, experiment_id, day, False)
