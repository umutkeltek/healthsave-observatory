"""The server and the Findings page must tell the same events from the same rows.

The web runs the same file in ``apps/web/app/lib/findingEvents.test.ts``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from analysis.statistical.finding_events import finding_events

CASES = json.loads((Path(__file__).parent / "fixtures" / "finding_events.json").read_text())


@dataclass(frozen=True)
class Row:
    id: int
    metric: str | None
    structured_data: dict[str, Any]
    created_at: datetime


def rows(case: dict[str, Any]) -> list[Row]:
    return [
        Row(
            id=finding["id"],
            metric=finding["metric"],
            structured_data=finding["structured_data"],
            created_at=datetime.fromisoformat(finding["created_at"]),
        )
        for finding in case["findings"]
    ]


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_the_same_events_as_on_the_findings_page(case: dict[str, Any]) -> None:
    events = finding_events(rows(case), case["time_zone"])

    assert [
        {
            "finding_id": event.finding_id,
            "claim": event.claim,
            "reading_ids": list(event.reading_ids),
        }
        for event in events
    ] == case["events"]


def test_a_reading_stored_twice_is_as_old_as_its_first_row() -> None:
    case = next(case for case in CASES if "again by the daily brief" in case["name"])

    (event,) = finding_events(rows(case), case["time_zone"])

    assert event.first_stored_at == (datetime(2026, 12, 23, 5, tzinfo=UTC),)
    assert event.stored_at == datetime(2026, 12, 23, 7, tzinfo=UTC)
    assert (event.first_day, event.last_day) == (date(2026, 12, 23), date(2026, 12, 23))


def test_nothing_stored_is_no_event() -> None:
    assert finding_events([], "UTC") == []
