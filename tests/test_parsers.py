"""Parser hardening for poison numeric inputs."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
from normalization.parsers import day_total_date  # noqa: E402
from server.ingestion.parsers import to_float, to_int  # noqa: E402


def test_to_float_returns_none_for_overflowing_integer() -> None:
    assert to_float(10**400) is None


def test_to_float_returns_none_for_non_finite_strings() -> None:
    assert to_float("nan") is None
    assert to_float("inf") is None
    assert to_float("-inf") is None


def test_to_float_returns_none_for_non_finite_floats() -> None:
    assert to_float(float("inf")) is None
    assert to_float(float("nan")) is None


def test_to_int_returns_none_for_non_finite_and_overflowing_inputs() -> None:
    assert to_int(float("inf")) is None
    assert to_int(float("nan")) is None
    assert to_int("nan") is None
    assert to_int(10**400) is None


def test_parser_normal_values_are_unchanged() -> None:
    assert to_float("72.5") == 72.5
    assert to_float(72) == 72.0
    assert to_int("72") == 72
    assert to_int(72.9) == 72
    assert to_float(None) is None
    assert to_int(None) is None
    assert to_float("not a number") is None


@pytest.mark.parametrize(
    ("moment", "local_date", "filed"),
    [
        ("2026-05-03T21:00:00Z", "2026-05-04", date(2026, 5, 4)),  # Istanbul
        ("2026-05-04T04:00:00Z", "2026-05-04", date(2026, 5, 4)),  # New York
        ("2026-05-04", "2026-05-04", date(2026, 5, 4)),
        ("2026-12-31T10:00:00Z", "2027-01-01", date(2027, 1, 1)),  # Kiritimati, new year
        # An upload without a day, or with one that cannot be its day, is filed as before.
        ("2026-05-03T21:00:00Z", None, date(2026, 5, 3)),
        ("2026-05-03T21:00:00Z", "2026-05-02", date(2026, 5, 3)),
        ("2026-05-03T21:00:00Z", "2026-05-05", date(2026, 5, 3)),
        ("2026-05-03T21:00:00Z", "2026-05-32", date(2026, 5, 3)),
        ("2026-05-03T21:00:00Z", "4 May 2026", date(2026, 5, 3)),
        ("2026-05-03T21:00:00Z", "٢٠٢٦-٠٥-٠٤", date(2026, 5, 3)),
        ("2026-05-03T21:00:00Z", 20260504, date(2026, 5, 3)),
        ("yesterday", "2026-05-04", None),
    ],
)
def test_a_days_total_is_filed_under_the_day_the_phone_names(moment, local_date, filed) -> None:
    assert day_total_date({"date": moment, "localDate": local_date}) == filed
