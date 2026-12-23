"""How often a habit test is wrong, and how small a difference it finds.

Made-up days only. Prints the table in docs/habit-tests.md:

    python -m scripts.habit_test_simulation

Every number uses the code that judges a real test
(``analysis.statistical.habit_test``) with a fixed seed. Differences are in
standard deviations of the person's own days ("SD").
"""

from __future__ import annotations

import argparse
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "packages" / "py")]

from analysis.statistical.habit_test import (  # noqa: E402
    DESIGN,
    FEWEST_DAYS_PER_SIDE,
    LIMIT,
    Design,
    at_least_as_large,
    detectable_difference,
    differences,
)

SEED = 20261223
DESIGNS = {
    "8 blocks of 4, first day of each block left out": Design(8, 4, 3, 7, skip_every_block=True),
    "8 blocks of 4, first day after a change left out": Design(8, 4, 3, 7),
    "16 blocks of 2, at most 9 changes (used)": DESIGN,
}
LIKENESS = (0.0, 0.3, 0.6)
CASES = {
    "nothing else": {},
    "slow trend": {"trend": 1.5},
    "weekly rhythm": {"weekly": 0.7},
    "10% of days missing": {"missing": 0.1},
    "30% of days missing": {"missing": 0.3},
    "all of it": {"trend": 1.5, "weekly": 0.7, "missing": 0.1},
}


def made_up_days(rng, tests, days, likeness, trend=0.0, weekly=0.0, missing=0.0):
    """``days`` x ``tests`` values with SD 1 that resemble the day before by ``likeness``."""
    noise = rng.standard_normal((days, tests))
    values = np.empty_like(noise)
    values[0] = noise[0]
    for day in range(1, days):
        values[day] = likeness * values[day - 1] + np.sqrt(1 - likeness**2) * noise[day]
    values += trend * (np.linspace(-0.5, 0.5, days))[:, None] * rng.choice([-1, 1], tests)
    phase = rng.integers(0, 7, tests)
    weekend = (np.arange(days)[:, None] + phase) % 7 < 2
    values += weekly * (weekend - 2 / 7) / np.sqrt(10 / 49)
    values /= np.sqrt(1 + trend**2 / 12 + weekly**2)
    return np.where(rng.random((days, tests)) < missing, np.nan, values)


def made_up_tests(design: Design, likeness: float, case: dict, tests: int, seed: int):
    """Days without any effect, the order drawn for each test, and its sides."""
    rng = np.random.default_rng(seed)
    days = made_up_days(rng, tests, design.days, likeness, **case)
    drawn = rng.integers(0, len(design.orders), tests)
    sides = np.array([[c == "B" for c in design.orders[i]] for i in drawn])
    sides = np.repeat(sides, design.block_days, axis=1).T
    present = ~np.isnan(days) & np.array([design.counts(design.orders[i]) for i in drawn]).T
    fewest = np.minimum((present & sides).sum(0), (present & ~sides).sum(0))
    return days, drawn, sides, fewest >= FEWEST_DAYS_PER_SIDE


def says_changed(design: Design, days, drawn):
    every = np.abs(differences(design, days))
    own = every[drawn, np.arange(len(drawn))]
    judged = np.isfinite(own)
    larger = at_least_as_large(every, np.where(judged, own, 0.0))
    return judged & (larger.mean(0) <= LIMIT), every


def false_answers(design: Design, likeness: float, case: dict, tests: int, seed: int) -> dict:
    days, drawn, _, enough = made_up_tests(design, likeness, case, tests, seed)
    wrong, every = says_changed(design, days, drawn)
    # Counted, not estimated: of all orders, how many would call these days "changed"?
    ranked = np.sort(every, axis=0)
    allowed = int(np.floor(LIMIT * len(design.orders) + 1e-9))
    limit = ranked[len(design.orders) - allowed - 1]
    share = (every > limit + 1e-9 * (1 + limit)).mean(0)
    return {
        "false": float((wrong & enough).mean()),
        "exact": float(share.max()),
        "too_few": float(1 - enough.mean()),
    }


def smallest_found(design: Design, likeness: float, case: dict, tests: int, seed: int) -> dict:
    days, drawn, sides, enough = made_up_tests(design, likeness, case, tests, seed)
    # The devices measure at night, so a habit shows on the day after it.
    works = np.vstack([np.zeros((1, tests), bool), sides[:-1]])
    sizes = np.arange(0.6, 3.61, 0.15)
    found = np.empty(len(sizes))
    for i, size in enumerate(sizes):
        found[i] = says_changed(design, days + size * works, drawn)[0][enough].mean()
        if found[i] >= 0.8:
            break
    said = [
        detectable_difference([None if np.isnan(v) else v for v in days[:, i]], design)
        for i in range(60)
    ]
    return {
        "size": float(np.interp(0.8, found[: i + 1], sizes[: i + 1])),
        "said": float(np.median([s for s in said if s is not None] or [np.inf])),
    }


def _job(args):
    what, name, likeness, case, tests, seed = args
    return (name, likeness, case), what(DESIGNS[name], likeness, CASES[case], tests, seed)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--false-tests", type=int, default=10_000, help="without an effect, a line")
    parser.add_argument("--found-tests", type=int, default=1_000, help="with an effect, a line")
    parser.add_argument("--processes", type=int, default=8)
    options = parser.parse_args()
    part = 2_000
    jobs = []
    for name in DESIGNS:
        for j, case in enumerate(CASES):
            for k, likeness in enumerate(LIKENESS):
                seed = SEED + 1000 * j + 100 * k
                jobs.append((smallest_found, name, likeness, case, options.found_tests, seed))
                jobs += [
                    (false_answers, name, likeness, case, part, seed + 1 + n)
                    for n in range(max(1, options.false_tests // part))
                ]
    parts: dict = {}
    with ProcessPoolExecutor(options.processes) as pool:
        for key, result in pool.map(_job, jobs):
            for field, value in result.items():
                parts.setdefault(key, {}).setdefault(field, []).append(value)
    results = {
        key: {f: max(v) if f == "exact" else float(np.mean(v)) for f, v in fields.items()}
        for key, fields in parts.items()
    }
    for name, design in DESIGNS.items():
        counted = [sum(design.counts(order)) for order in design.orders]
        print(f"\n### {name}\n")
        print(
            f"{len(design.orders)} orders can be drawn, {min(counted)}-{max(counted)} days count.\n"
        )
        print(
            '| Days | Like the day before | False "it changed" | At most, exact | '
            "Found in 8 of 10 (SD) | Page says (SD) | Not enough days |"
        )
        print("|---|---|---|---|---|---|---|")
        for case in CASES:
            for likeness in LIKENESS:
                r = results[(name, likeness, case)]
                print(
                    f"| {case} | {likeness:.1f} | {r['false']:.1%} | {r['exact']:.1%} | "
                    f"{r['size']:.2f} | {r['said']:.2f} | {r['too_few']:.1%} |"
                )


if __name__ == "__main__":
    main()
