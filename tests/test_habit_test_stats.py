"""The rules of a habit test: the draw, the calendar, the days that count, the answer."""

from __future__ import annotations

import random
from collections import Counter
from datetime import date, timedelta
from itertools import groupby

import pytest
from analysis.statistical.habit_test import (
    CHANGED,
    DESIGN,
    FEWEST_DAYS_PER_SIDE,
    NO_CLEAR_DIFFERENCE,
    NOT_ENOUGH_DAYS,
    TEST_DAYS,
    WITH,
    WITHOUT,
    counted_days,
    detectable_difference,
    detectable_from_history,
    draw_order,
    judge,
    last_day,
    stretch_on,
    stretches,
)

START = date(2026, 3, 2)
ORDER = "AABBBAABABBBAAAB"


def made_up(seed: int, spread: float = 2.0) -> dict[date, float]:
    source = random.Random(seed)
    return {START + timedelta(days=i): 60 + source.gauss(0, spread) for i in range(TEST_DAYS)}


def with_effect(days: dict[date, float], order: str, size: float) -> dict[date, float]:
    """The habit shows on the night after it, which belongs to the next day."""
    changed = dict(days)
    for i in range(1, TEST_DAYS):
        if order[(i - 1) // DESIGN.block_days] == "B":
            changed[START + timedelta(days=i)] += size
    return changed


# The draw


def test_every_order_is_fair_and_livable():
    assert TEST_DAYS == 32
    assert len(DESIGN.orders) == len(set(DESIGN.orders)) == 3794
    for order in DESIGN.orders:
        assert Counter(order) == {"A": 8, "B": 8}
        runs = [len(list(group)) for _, group in groupby(order)]
        assert max(runs) <= 3
        assert len(runs) - 1 <= 9


def test_the_mirror_of_an_order_can_be_drawn_too():
    swap = str.maketrans("AB", "BA")
    orders = DESIGN.orders
    assert all(orders[-1 - i] == order.translate(swap) for i, order in enumerate(orders))


def test_the_draw_takes_from_the_whole_set(monkeypatch):
    seen = {}

    def choice(options):
        seen["options"] = options
        return options[17]

    monkeypatch.setattr("analysis.statistical.habit_test.secrets.choice", choice)
    assert draw_order() == DESIGN.orders[17]
    assert seen["options"] is DESIGN.orders


# The calendar


def test_stretches_join_equal_blocks():
    found = stretches(ORDER, START)
    assert [(s.side, s.days) for s in found][:4] == [
        (WITHOUT, 4),
        (WITH, 6),
        (WITHOUT, 4),
        (WITH, 2),
    ]
    assert found[0].first == START
    assert found[-1].last == last_day(START) == START + timedelta(days=31)


def test_the_side_of_a_day():
    assert stretch_on(ORDER, START, START - timedelta(days=1)) is None
    assert stretch_on(ORDER, START, START).side == WITHOUT
    assert stretch_on(ORDER, START, START + timedelta(days=4)).side == WITH
    assert stretch_on(ORDER, START, START + timedelta(days=4)).last == START + timedelta(days=9)
    assert stretch_on(ORDER, START, START + timedelta(days=32)) is None


def test_the_first_day_of_every_side_is_not_counted():
    counted = counted_days(ORDER, START)
    firsts = {s.first for s in stretches(ORDER, START)}
    every_day = {START + timedelta(days=i) for i in range(32)}
    assert set(counted) == every_day - firsts
    assert all(stretch_on(ORDER, START, day).side == side for day, side in counted.items())


def test_at_least_eleven_days_count_on_each_side():
    for order in DESIGN.orders:
        assert min(Counter(counted_days(order, START).values()).values()) >= 11


# The answer


def test_a_large_effect_is_found_with_its_direction_and_chance():
    order = DESIGN.orders[1234]
    result = judge(with_effect(made_up(3), order, -6.0), order, START)
    assert result.answer == CHANGED
    assert result.difference == pytest.approx(-6.0, abs=1.5)
    assert result.difference == pytest.approx(result.mean_with - result.mean_without)
    assert 0 < result.chance <= 0.05


def test_no_effect_is_no_clear_difference_and_says_what_could_be_found():
    order = DESIGN.orders[1234]
    result = judge(made_up(3), order, START)
    assert result.answer == NO_CLEAR_DIFFERENCE
    assert result.chance > 0.05
    assert 1.5 < result.detectable < 5.0


def test_what_could_be_found_follows_the_persons_own_days():
    order = DESIGN.orders[1234]
    quiet = judge(made_up(3, spread=1.0), order, START).detectable
    restless = judge(made_up(3, spread=3.0), order, START).detectable
    assert restless == pytest.approx(3 * quiet, rel=0.01)


def test_the_habit_itself_does_not_count_as_restless_days():
    order = DESIGN.orders[1234]
    without_effect = judge(made_up(3), order, START).detectable
    with_large = judge(with_effect(made_up(3), order, -6.0), order, START).detectable
    assert with_large < 1.6 * without_effect


def test_a_difference_of_that_size_is_found_in_about_8_of_10_tests():
    import numpy as np
    from analysis.statistical.habit_test import at_least_as_large, differences

    days = np.array(list(made_up(11).values()))
    size = detectable_difference(list(days))
    picked = random.Random(5).sample(range(len(DESIGN.orders)), 300)
    sides = np.array([[c == "B" for c in DESIGN.orders[i]] for i in picked])
    moved = days + size * np.repeat(sides, DESIGN.block_days, axis=1)
    sizes = np.abs(differences(DESIGN, moved.T))
    chance = at_least_as_large(sizes, sizes[picked, np.arange(300)]).mean(axis=0)
    assert 0.73 <= (chance <= 0.05).mean() <= 0.87


def test_too_few_days_on_one_side_gives_no_answer_and_names_the_stretches():
    order = DESIGN.orders[1234]
    days = with_effect(made_up(3), order, -6.0)
    counted = counted_days(order, START)
    with_days = [day for day, side in counted.items() if side == WITH]
    for day in with_days[: len(with_days) - FEWEST_DAYS_PER_SIDE + 1]:
        del days[day]
    result = judge(days, order, START)
    assert result.answer == NOT_ENOUGH_DAYS
    assert result.days_with == FEWEST_DAYS_PER_SIDE - 1
    assert (result.difference, result.chance, result.detectable) == (None, None, None)
    lacking = [s for s in result.stretches if s.with_value < s.possible]
    assert lacking and all(s.side == WITH for s in lacking)
    assert sum(s.with_value for s in result.stretches) == result.days_with + result.days_without


def test_one_more_day_is_enough():
    order = DESIGN.orders[1234]
    days = made_up(3)
    with_days = [d for d, side in counted_days(order, START).items() if side == WITH]
    for day in with_days[: len(with_days) - FEWEST_DAYS_PER_SIDE]:
        del days[day]
    assert judge(days, order, START).answer != NOT_ENOUGH_DAYS


def test_days_that_are_all_alike_are_no_change():
    order = DESIGN.orders[7]
    days = {START + timedelta(days=i): 55.0 for i in range(32)}
    result = judge(days, order, START)
    assert result.answer == NO_CLEAR_DIFFERENCE
    assert result.difference == 0.0
    assert result.detectable is None


def test_an_order_outside_the_set_is_refused():
    with pytest.raises(ValueError):
        judge(made_up(3), "ABABABABABABABAB", START)


def test_the_share_of_false_answers_is_at_most_5_percent_for_any_days():
    """Of all orders that could have been drawn, count those that would say "changed"."""
    import numpy as np
    from analysis.statistical.habit_test import at_least_as_large, differences

    source = random.Random(9)
    for trial in range(12):
        row, value = [], 0.0
        for i in range(32):
            value = 0.6 * value + source.gauss(0, 1)
            missing = source.random() < 0.1
            row.append(float("nan") if missing else value + 0.1 * i * (trial % 3))
        sizes = np.abs(differences(DESIGN, np.array(row)))
        says_changed = sum(at_least_as_large(sizes, size).mean() <= 0.05 for size in sizes)
        assert says_changed / len(sizes) <= 0.05


# Before the start


def test_history_gives_the_size_a_test_could_find():
    source = random.Random(2)
    today = date(2026, 3, 2)
    history = {today - timedelta(days=i): 60 + source.gauss(0, 2) for i in range(1, 97)}
    assert 1.5 < detectable_from_history(history, today) < 5.0


def test_too_little_history_gives_no_size():
    today = date(2026, 3, 2)
    history = {today - timedelta(days=i): 60.0 + i % 5 for i in range(1, 15)}
    assert detectable_from_history(history, today) is None
