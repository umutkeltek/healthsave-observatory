"""What a running habit test has to say.

The test itself lives in ``analysis.habit_tests``. A server without that module
has no test running, so every caller gets ``None`` and leaves the line out.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from importlib import import_module
from typing import Any, Protocol
from uuid import UUID

from .message import Message, near_day, one_line

_MODULE = "analysis.habit_tests"
# The preview shows last week's answer again.
ANSWER_STAYS = timedelta(days=7)
# An answer no note could tell waits this long. A test takes longer, so one waits at most.
ANSWER_WAITS = timedelta(days=30)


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
    @property
    def ended_at(self) -> datetime | None: ...


def _module() -> Any | None:
    try:
        return import_module(_MODULE)
    except ModuleNotFoundError as error:
        if error.name != _MODULE:
            raise
        return None


async def habit_test(session: Any, today: date) -> HabitTest | None:
    module = _module()
    return await module.habit_test_status(session, today) if module else None


async def last_answer(session: Any, today: date) -> HabitTest | None:
    module = _module()
    return await module.last_answer(session, today) if module else None


def in_window(test: HabitTest, *, note_day: date, sent_on: date) -> bool:
    """Whether the answer came in the week of a note, counted in whole days."""
    finished = test.finished_on
    return finished is not None and note_day - ANSWER_STAYS < finished <= sent_on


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


def side_line(
    test: HabitTest | None, *, today: date, include_numbers: bool, after_answer: bool = False
) -> str | None:
    """Where a running test stands, or None. ``after_answer``: the line above it
    gives the answer of an older test."""
    if test is None or test.finished_on is not None or test.side_today is None:
        return None
    until = _last_day(test.side_until, today) if test.side_until else None
    name = "Your new test" if after_answer else "Your test"
    if include_numbers:
        side = f"{name}: {_side(test)}"
        return f"{side} until {until}." if until else f"{side}."
    return f"{name} is running." + (f" This part lasts until {until}." if until else "")


def answer_line(test: HabitTest, *, include_numbers: bool) -> str:
    answer = (test.answer_with_numbers or test.answer) if include_numbers else test.answer
    # The person's own words for the habit stay out while the switch is off.
    named = not include_numbers and test.habit.strip().lower() in (answer or "").lower()
    if not answer or named:
        return "Your test is finished. The answer is on your dashboard."
    told = " ".join(answer.split())
    return told if told.startswith("Your test is ") else f"Your test is finished. {told}"
