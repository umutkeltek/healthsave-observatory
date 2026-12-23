"""A fair test of one habit: the drawn order, the days that count, the answer.

The person tries one habit for 32 days. The server draws which days are "with"
the habit and which are "without" it, and at the end compares one result they
chose before the start. No database and no HTTP in here: every function takes
plain dates and numbers.

Why the answer can be trusted without assuming anything about the data: the
order is drawn at random from a known set, so the difference that was found is
compared with the difference every other order of that set would have shown on
the same days. Days that resemble the day before, a slow trend or a weekly
rhythm are the same under every order, so they cannot raise the share of false
"it changed" answers above :data:`LIMIT`. ``scripts/habit_test_simulation.py``
shows this, and why the design is 16 blocks of 2 days.
"""

from __future__ import annotations

import secrets
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from functools import cached_property, lru_cache
from typing import Any

WITH, WITHOUT = "with", "without"
# The experiment row keeps the order as A/B text, which older versions can read.
LETTER = {WITH: "B", WITHOUT: "A"}
SIDE = {letter: side for side, letter in LETTER.items()}

CHANGED, NO_CLEAR_DIFFERENCE, NOT_ENOUGH_DAYS = "changed", "no_clear_difference", "not_enough_days"

# A later rule gets a new name: a stored answer keeps the rule it was made with.
RULE_VERSION = "habit-1"
LIMIT = 0.05
FOUND_IN = 0.8
_CHECKED_ORDERS = 200


@dataclass(frozen=True)
class Design:
    """Which orders can be drawn, and which of their days are counted."""

    blocks: int
    block_days: int
    most_equal_blocks: int
    most_changes: int
    skip_every_block: bool = False

    @property
    def days(self) -> int:
        return self.blocks * self.block_days

    @cached_property
    def orders(self) -> tuple[str, ...]:
        """Every order that can be drawn: as many blocks with as without."""
        found: list[str] = []

        def grow(order: str, left: dict[str, int], equal: int, changes: int) -> None:
            if len(order) == self.blocks:
                found.append(order)
                return
            for letter in "AB":
                same = bool(order) and order[-1] == letter
                now_equal = equal + 1 if same else 1
                now_changes = changes + (1 if order and not same else 0)
                if (
                    left[letter]
                    and now_equal <= self.most_equal_blocks
                    and now_changes <= self.most_changes
                ):
                    rest = {**left, letter: left[letter] - 1}
                    grow(order + letter, rest, now_equal, now_changes)

        half = self.blocks // 2
        grow("", {"A": half, "B": half}, 0, 0)
        return tuple(found)

    def counts(self, order: str) -> list[bool]:
        """For each day, whether it is compared.

        The first day of a side is left out. A night belongs to the day it ends
        on, so what the devices measured for that day still comes from the
        evening before, when the other side was in force. The very first day of
        the test is left out for the same reason.
        """
        flags: list[bool] = []
        for index, letter in enumerate(order):
            new_side = index == 0 or self.skip_every_block or order[index - 1] != letter
            flags += [not new_side] + [True] * (self.block_days - 1)
        return flags

    @cached_property
    def _weights(self) -> tuple[Any, Any]:
        """For every order, which days are compared as "with" and as "without"."""
        import numpy as np

        letters = np.array([[c == "B" for c in order] for order in self.orders])
        with_side = np.repeat(letters, self.block_days, axis=1)
        counted = np.array([self.counts(order) for order in self.orders])
        return (with_side & counted).astype(float), (~with_side & counted).astype(float)


DESIGN = Design(blocks=16, block_days=2, most_equal_blocks=3, most_changes=9)
TEST_DAYS = DESIGN.days
# With fewer, a difference of two standard deviations of the person's own days
# would be missed more often than 1 time in 5.
FEWEST_DAYS_PER_SIDE = 6
# A result can be chosen when two of three days before the start had a value.
FEWEST_DAYS_BEFORE = 21


@lru_cache(maxsize=1)
def _drawable() -> frozenset[str]:
    return frozenset(DESIGN.orders)


def draw_order() -> str:
    """One order out of :attr:`Design.orders`, each as likely as any other."""
    return secrets.choice(DESIGN.orders)


# ──────────────────────────────────────────────────────────────────────
#  Calendar
# ──────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Stretch:
    """Days in a row on the same side, ``first`` and ``last`` included."""

    side: str
    first: date
    last: date

    @property
    def days(self) -> int:
        return (self.last - self.first).days + 1


def stretches(order: str, start: date, design: Design = DESIGN) -> list[Stretch]:
    found: list[Stretch] = []
    for index, letter in enumerate(order):
        first = start + timedelta(days=index * design.block_days)
        last = first + timedelta(days=design.block_days - 1)
        if found and found[-1].side == SIDE[letter]:
            found[-1] = Stretch(SIDE[letter], found[-1].first, last)
        else:
            found.append(Stretch(SIDE[letter], first, last))
    return found


def stretch_on(order: str, start: date, day: date) -> Stretch | None:
    """The side in force on ``day``; None before the start and after the end."""
    return next((s for s in stretches(order, start) if s.first <= day <= s.last), None)


def last_day(start: date) -> date:
    return start + timedelta(days=TEST_DAYS - 1)


def counted_days(order: str, start: date, design: Design = DESIGN) -> dict[date, str]:
    """The days that are compared, each with its side."""
    return {
        start + timedelta(days=i): SIDE[order[i // design.block_days]]
        for i, counts in enumerate(design.counts(order))
        if counts
    }


# ──────────────────────────────────────────────────────────────────────
#  The answer
# ──────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class StretchDays:
    """How many of a stretch's days that could count have a value."""

    side: str
    first: date
    last: date
    with_value: int
    possible: int


@dataclass(frozen=True)
class Judgement:
    answer: str
    days_with: int
    days_without: int
    mean_with: float | None
    mean_without: float | None
    difference: float | None  # with minus without
    chance: float | None  # share of the drawable orders with a difference this large
    detectable: float | None  # the true difference found in 8 of 10 such tests
    stretches: tuple[StretchDays, ...]


def differences(design: Design, values: Any) -> Any:
    """For every drawable order: average "with" minus average "without".

    ``values`` holds one number per day, NaN where a day has none. An order that
    leaves one side without a value gets infinity: it counts as "at least as
    large", which can only make "it changed" rarer.
    """
    import numpy as np

    with_days, without_days = design._weights
    present = ~np.isnan(values)
    filled = np.where(present, values, 0.0)
    n_with, n_without = with_days @ present, without_days @ present
    with np.errstate(divide="ignore", invalid="ignore"):
        found = (with_days @ filled) / n_with - (without_days @ filled) / n_without
    return np.where((n_with == 0) | (n_without == 0), np.inf, found)


def at_least_as_large(all_sizes: Any, size: Any) -> Any:
    # Two orders that split the days alike can differ in the last digit.
    return all_sizes >= size - 1e-9 * (1.0 + abs(size))


def detectable_difference(values: Sequence[float | None], design: Design = DESIGN) -> float | None:
    """The true difference that would be found in 8 of 10 tests on days like these.

    The days are taken as they are, a difference is added to the "with" days of
    a sample of the drawable orders, and the smallest one that passes the test
    is searched for each. The 80th of 100 is the answer.
    """
    import numpy as np

    days = np.array([np.nan if v is None else v for v in values], dtype=float)
    if len(days) != design.days or np.isnan(days).all():
        return None
    spread = float(np.nanstd(days))
    if spread == 0.0:
        return None

    base = differences(design, days)
    with_days, without_days = design._weights
    present = (~np.isnan(days)).astype(float)
    n_with, n_without = with_days @ present, without_days @ present
    usable = np.flatnonzero((n_with > 0) & (n_without > 0))
    # Every order's mirror image can be drawn too, so taking both covers a
    # difference up and a difference down.
    half = usable[usable < len(design.orders) // 2]
    step = max(1, len(half) // (_CHECKED_ORDERS // 2))
    picked = np.concatenate([half[::step], len(design.orders) - 1 - half[::step]])
    sides = np.array([[c == "B" for c in design.orders[i]] for i in picked])
    affected = np.repeat(sides, design.block_days, axis=1).astype(float) * present
    with np.errstate(divide="ignore", invalid="ignore"):
        moved = (affected @ with_days.T) / n_with - (affected @ without_days.T) / n_without
    moved = np.where(np.isfinite(moved), moved, 0.0)

    low, high = np.zeros(len(picked)), np.full(len(picked), 8.0 * spread)

    def passes(size: Any) -> Any:
        sizes = np.abs(base[None, :] + size[:, None] * moved)
        own = np.abs(base[picked] + size)
        return at_least_as_large(sizes, own[:, None]).mean(axis=1) <= LIMIT

    reached = passes(high)
    for _ in range(14):
        middle = (low + high) / 2
        ok = passes(middle)
        high, low = np.where(ok, middle, high), np.where(ok, low, middle)
    needed = np.sort(np.where(reached, high, np.inf))
    found = float(needed[int(np.ceil(FOUND_IN * len(needed))) - 1])
    return found if np.isfinite(found) else None


def judge(values: Mapping[date, float], order: str, start: date) -> Judgement:
    """One of the three answers, from one value per day."""
    import numpy as np

    if order not in _drawable():
        raise ValueError("this order cannot be drawn, so it cannot be tested")
    days = [start + timedelta(days=i) for i in range(TEST_DAYS)]
    side_of = counted_days(order, start)
    present = {day: values[day] for day in side_of if day in values}
    by_side = {
        side: [v for day, v in present.items() if side_of[day] == side] for side in (WITH, WITHOUT)
    }
    per_stretch = tuple(
        StretchDays(
            side=s.side,
            first=s.first,
            last=s.last,
            with_value=sum(1 for day in present if s.first <= day <= s.last),
            possible=sum(1 for day in side_of if s.first <= day <= s.last),
        )
        for s in stretches(order, start)
    )
    n_with, n_without = len(by_side[WITH]), len(by_side[WITHOUT])
    if min(n_with, n_without) < FEWEST_DAYS_PER_SIDE:
        return Judgement(
            NOT_ENOUGH_DAYS, n_with, n_without, None, None, None, None, None, per_stretch
        )

    row = np.array([values.get(day, np.nan) for day in days], dtype=float)
    every = differences(DESIGN, row)
    difference = float(every[DESIGN.orders.index(order)])
    chance = float(at_least_as_large(np.abs(every), abs(difference)).mean())

    # Without its own effect the person's data show how much their days vary.
    own = [
        None if day not in values else values[day] - (difference if _is_with(order, i) else 0.0)
        for i, day in enumerate(days)
    ]
    return Judgement(
        answer=CHANGED if chance <= LIMIT and difference != 0.0 else NO_CLEAR_DIFFERENCE,
        days_with=n_with,
        days_without=n_without,
        mean_with=sum(by_side[WITH]) / n_with,
        mean_without=sum(by_side[WITHOUT]) / n_without,
        difference=difference,
        chance=chance,
        detectable=detectable_difference(own),
        stretches=per_stretch,
    )


def _is_with(order: str, day_index: int) -> bool:
    return SIDE[order[day_index // DESIGN.block_days]] == WITH


def detectable_from_history(values: Mapping[date, float], today: date) -> float | None:
    """What a test could find, judged on the person's last weeks before it starts.

    The middle one of up to three 32-day periods, so that one unusual month does
    not decide it. None when no period has enough days.
    """
    found: list[float] = []
    for period in range(3):
        last = today - timedelta(days=1 + period * TEST_DAYS)
        row = [values.get(last - timedelta(days=TEST_DAYS - 1 - i)) for i in range(TEST_DAYS)]
        if sum(v is not None for v in row) < FEWEST_DAYS_BEFORE:
            continue
        size = detectable_difference(row)
        if size is not None:
            found.append(size)
    return sorted(found)[len(found) // 2] if found else None


__all__ = [
    "CHANGED",
    "DESIGN",
    "Design",
    "FEWEST_DAYS_BEFORE",
    "FEWEST_DAYS_PER_SIDE",
    "Judgement",
    "LIMIT",
    "NOT_ENOUGH_DAYS",
    "NO_CLEAR_DIFFERENCE",
    "RULE_VERSION",
    "Stretch",
    "StretchDays",
    "TEST_DAYS",
    "WITH",
    "WITHOUT",
    "at_least_as_large",
    "counted_days",
    "detectable_difference",
    "detectable_from_history",
    "differences",
    "draw_order",
    "judge",
    "last_day",
    "stretch_on",
    "stretches",
]
