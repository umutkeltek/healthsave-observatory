"""The first uploads of a new device often arrive together: none of them may be refused.

Each one registers the device's name and opens a new chunk of its table. The database
used to stop all but one of them, because they waited for each other.
"""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest

BASE_URL = os.environ.get("E2E_BASE_URL", "")
API_KEY = os.environ.get("E2E_API_KEY", "")

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not BASE_URL, reason="set E2E_BASE_URL to run e2e (see `make e2e`)"),
]


def _z(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


@pytest.mark.parametrize(("devices", "year"), [(1, 2011), (4, 2012)])
async def test_first_uploads_that_arrive_together_are_all_stored(devices: int, year: int) -> None:
    refused = []
    headers = {"X-API-Key": API_KEY} if API_KEY else {}
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=60, headers=headers) as client:

        async def send(metric: str, sample: dict) -> None:
            answer = await client.post(
                "/api/apple/batch",
                headers={"X-User-Id": str(uuid4())},
                json={
                    "metric": metric,
                    "batch_index": 0,
                    "total_batches": 1,
                    "samples": [sample],
                },
            )
            if answer.status_code != 200:
                refused.append((metric, answer.status_code))

        for month in range(4):
            start = datetime(year, 1, 1, 10, tzinfo=UTC) + timedelta(days=60 * month)
            new = [f"Watch {uuid4()}" for _ in range(devices)]
            uploads = [
                ("body_mass", {"date": _z(start), "qty": 70}),
                ("heart_rate_variability", {"date": _z(start), "qty": 40}),
                ("heart_rate", {"date": _z(start), "qty": 60}),
                (
                    "sleep_analysis",
                    {
                        "startDate": _z(start),
                        "endDate": _z(start + timedelta(hours=1)),
                        "value": "Core",
                    },
                ),
            ]
            await asyncio.gather(
                *(
                    send(metric, {**sample, "source": new[place % devices]})
                    for place, (metric, sample) in enumerate(uploads)
                )
            )
    assert refused == []
