"""What a running habit test has to say.

The test itself lives in ``analysis.habit_tests``. A server without that module
has no test running, so every caller gets ``None`` and leaves the line out.
"""

from __future__ import annotations

from datetime import date, timedelta
from importlib import import_module
from typing import Any, Protocol
from uuid import UUID

from .message import Message, near_day, one_line

_MODULE = "analysis.habit_tests"
ANSWER_STAYS = timedelta(days=7)
OVER = "Your test is over."


class HabitTest(Protocol):
    @property
    def experiment_id(self) -> UUID: ...
    @property
    def habit(self) -> str: ...
    @property
    def side_today(self) -> str | None: ...
    @property
    def label_today(self) -> str | None: ...
    @property
    def side_until(self) -> date | None: ...
    @property
    def changes_today(self) -> bool: ...
    @property
    def finished_on(self) -> date | None: ...
    @property
    def answer(self) -> str | None: ...
    @property
    def answer_with_numbers(self) -> str | None: ...


async def habit_test(session: Any, today: date) -> HabitTest | None:
    try:
        module: Any = import_module(_MODULE)
    except ModuleNotFoundError as error:
        if error.name != _MODULE:
            raise
        return None
    return await module.habit_test_status(session, today)


def side_change(test: HabitTest, *, today: date, include_numbers: bool) -> Message:
    """The line for the morning a test changes sides."""
    title = "Your habit test"
    if not include_numbers:
        return Message(title, ("Your test changes sides today.",))
    until = f", until {near_day(test.side_until, today)}" if test.side_until else ""
    return Message(title, (f"From today: {_side(test)}{until}.",))


def week_line(test: HabitTest | None, *, today: date, include_numbers: bool) -> str | None:
    """The test's line in the weekly note, or None when it has nothing to say."""
    if test is None:
        return None
    if test.finished_on is not None:
        if not today - ANSWER_STAYS < test.finished_on <= today:
            return None
        return _answer(test, include_numbers=include_numbers)
    if test.side_today is None:
        return None
    until = near_day(test.side_until, today) if test.side_until else None
    if include_numbers:
        side = f"Your test: today {_side(test)}"
        return f"{side}, until {until}." if until else f"{side}."
    return (
        f"Your test is running. This part lasts until {until}."
        if until
        else ("Your test is running.")
    )


def _side(test: HabitTest) -> str:
    """The person's own words for this side: "without no coffee" says nothing."""
    return f"“{one_line(test.label_today or '')}”"


def _answer(test: HabitTest, *, include_numbers: bool) -> str:
    answer = (test.answer_with_numbers or test.answer) if include_numbers else test.answer
    # The person's own words for the habit stay out while the switch is off.
    named = not include_numbers and test.habit.strip().lower() in (answer or "").lower()
    if not answer or named:
        return f"{OVER} The answer is on your dashboard."
    return f"{OVER} {' '.join(answer.split()).removeprefix(OVER).lstrip()}"
