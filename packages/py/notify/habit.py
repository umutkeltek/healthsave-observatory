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


class HabitTest(Protocol):
    @property
    def experiment_id(self) -> UUID: ...
    @property
    def habit(self) -> str: ...
    @property
    def side_today(self) -> str | None: ...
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
    until = f", until {_last_day(test.side_until, today)}" if test.side_until else ""
    return Message(title, (f"From today: {_side(test)}{until}.",))


def _side(test: HabitTest) -> str:
    """Today's side in the person's words for it. "Without no coffee" is not one."""
    label = getattr(test, "label_today", None)
    return f"“{one_line(label)}”" if label else f"{test.side_today} {one_line(test.habit)}"


def _last_day(day: date, today: date) -> str:
    return "tonight" if day == today else near_day(day, today)


def week_line(
    test: HabitTest | None, *, today: date, include_numbers: bool, note_day: date | None = None
) -> str | None:
    """The test's line in the weekly note, or None when it has nothing to say.

    A late note is sent the day after ``note_day``. Its line is about ``today``,
    but it still tells an answer that is new since the note a week before.
    """
    if test is None:
        return None
    if test.finished_on is not None:
        if not (note_day or today) - ANSWER_STAYS < test.finished_on <= today:
            return None
        return _answer(test, include_numbers=include_numbers)
    if test.side_today is None:
        return None
    until = _last_day(test.side_until, today) if test.side_until else None
    if include_numbers:
        side = f"Your test: {_side(test)}"
        return f"{side} until {until}." if until else f"{side}."
    return (
        f"Your test is running. This part lasts until {until}."
        if until
        else ("Your test is running.")
    )


def _answer(test: HabitTest, *, include_numbers: bool) -> str:
    answer = (test.answer_with_numbers or test.answer) if include_numbers else test.answer
    # The person's own words for the habit stay out while the switch is off.
    named = not include_numbers and test.habit.strip().lower() in (answer or "").lower()
    if not answer or named:
        return "Your test is finished. The answer is on your dashboard."
    told = " ".join(answer.split())
    return told if told.startswith("Your test is ") else f"Your test is finished. {told}"
