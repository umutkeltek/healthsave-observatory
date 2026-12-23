"""One message, and how it writes days and names."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

LONGEST_NAME = 60


@dataclass(frozen=True, slots=True)
class Message:
    title: str
    lines: tuple[str, ...]

    @property
    def body(self) -> str:
        return "\n".join(self.lines)


def weekday(day: date) -> str:
    return f"{day:%A}"


def short_date(day: date) -> str:
    return f"{day:%b} {day.day}"


def near_day(day: date, today: date) -> str:
    """A weekday while only one such day can be meant, else with its date."""
    name = weekday(day)
    return name if abs((day - today).days) < 7 else f"{name}, {short_date(day)}"


def joined(words: Sequence[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def one_line(words: str) -> str:
    """Words a person or a device typed, kept to one short line."""
    text = " ".join(words.split())
    return text if len(text) <= LONGEST_NAME else f"{text[: LONGEST_NAME - 1].rstrip()}…"
