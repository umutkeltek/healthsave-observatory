"""A reading sent before version 1.7.2 has no id. Sent again it has one, and counts once.

Every number here is made up. Skipped unless ``E2E_BASE_URL`` + ``E2E_DATABASE_URL``
are set (``make e2e``).
"""

from __future__ import annotations

import hashlib
import os
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import asyncpg
import httpx
import pytest

BASE_URL = os.getenv("E2E_BASE_URL")
DATABASE_URL = os.getenv("E2E_DATABASE_URL")

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        not BASE_URL or not DATABASE_URL,
        reason="set E2E_BASE_URL + E2E_DATABASE_URL to run e2e (see `make e2e`)",
    ),
]

START = datetime(2026, 5, 4, 7, 30, tzinfo=UTC)
STEP = timedelta(seconds=5)
BEATS = [120 + index % 30 for index in range(240)]
WATCH = "Synthetic Test Watch"


class _Phone:
    def __init__(self) -> None:
        self.owner = uuid4()
        self.key = secrets.token_hex(24)
        self.db: asyncpg.Connection

    async def _post(self, route: str, body: dict) -> None:
        async with httpx.AsyncClient(base_url=BASE_URL, timeout=60) as client:
            answer = await client.post(route, headers={"X-API-Key": self.key}, json=body)
        assert answer.status_code == 200, answer.text[:500]

    async def send_without_ids(
        self, beats=BEATS, late=timedelta(), source=WATCH, metric="heart_rate"
    ) -> None:
        samples = [
            {"date": (START + late + STEP * n).isoformat(), "qty": bpm, "source": source}
            for n, bpm in enumerate(beats)
        ]
        await self._post(
            "/api/apple/batch",
            {"metric": metric, "batch_index": 0, "total_batches": 1, "samples": samples},
        )

    async def send(self, beats=BEATS, one_id=None, deletions=()) -> list[str]:
        """``one_id``: every reading comes out of one packed sample and has its id."""
        samples = [
            {
                "uuid": str(one_id or uuid4()).upper(),
                "startDate": (START + STEP * n).isoformat(),
                "endDate": (START + STEP * n).isoformat(),
                "qty": bpm,
                "unit": "count/min",
                "source": WATCH,
            }
            for n, bpm in enumerate(beats)
        ]
        await self._post(
            "/api/v2/apple/batch",
            {
                "schema_version": 2,
                "metric": "heart_rate",
                "batch_index": 0,
                "total_batches": 1,
                "samples": samples,
                "deletions": [{"uuid": uid} for uid in deletions],
            },
        )
        return [sample["uuid"] for sample in samples]

    async def counted(self) -> tuple[int, int, int]:
        """Rows that count: with an id, without one. Then the rows switched off."""
        row = await self.db.fetchrow(
            """
            SELECT count(*) FILTER (WHERE status = 'active' AND source_record_uid IS NOT NULL),
                   count(*) FILTER (WHERE status = 'active' AND source_record_uid IS NULL),
                   count(*) FILTER (WHERE status = 'superseded')
              FROM canonical_observations WHERE owner_id = $1
            """,
            self.owner,
        )
        return tuple(row)


@pytest.fixture
async def phone():
    phone = _Phone()
    phone.db = await asyncpg.connect(DATABASE_URL)
    await phone.db.execute(
        "INSERT INTO api_keys (key_hash, label, scope, owner_id) VALUES ($1, $2, 'ingest', $3)",
        hashlib.sha256(phone.key.encode()).hexdigest(),
        f"e2e-without-id-{phone.owner.hex[:8]}",
        phone.owner,
    )
    yield phone
    await phone.db.close()


@pytest.mark.parametrize("one_id", [None, uuid4()], ids=["own ids", "one packed sample"])
async def test_a_reading_sent_again_with_its_id_counts_once(phone, one_id):
    await phone.send_without_ids()
    assert await phone.counted() == (0, 240, 0)
    await phone.send(one_id=one_id)
    assert await phone.counted() == (240, 0, 240)
    await phone.send(one_id=one_id)
    assert (await phone.counted())[1] == 0


async def test_a_reading_of_an_android_phone_stays(phone):
    """An older server kept no id for these. The kept upload shows who sent them."""
    await phone.send_without_ids()
    await phone.db.execute(
        "UPDATE raw_ingestion_log SET raw_payload = raw_payload || "
        '\'{"client_platform": "android-health-connect"}\' WHERE id IN ('
        "SELECT (provenance->>'raw_payload_ref')::bigint "
        "FROM canonical_observations WHERE owner_id = $1)",
        phone.owner,
    )
    await phone.send()
    assert await phone.counted() == (240, 240, 0)


async def test_a_deleted_reading_does_not_come_back_without_its_id(phone):
    await phone.send_without_ids()
    ids = await phone.send()
    await phone.send(beats=[], deletions=ids[:40])
    assert await phone.counted() == (200, 0, 280)


async def test_a_reading_that_differs_stays(phone):
    await phone.send_without_ids(beats=[bpm + 1 for bpm in BEATS])
    await phone.send_without_ids(late=timedelta(milliseconds=7))
    await phone.send_without_ids(late=timedelta(hours=1), source="Another Watch")
    await phone.send_without_ids(metric="resting_heart_rate")
    before = await phone.counted()
    await phone.send()
    assert await phone.counted() == (240, before[1], 0)


async def test_another_watch_and_another_person_stay(phone):
    stranger = _Phone()
    stranger.db = phone.db
    await phone.db.execute(
        "INSERT INTO api_keys (key_hash, label, scope, owner_id) VALUES ($1, $2, 'ingest', $3)",
        hashlib.sha256(stranger.key.encode()).hexdigest(),
        f"e2e-without-id-{stranger.owner.hex[:8]}",
        stranger.owner,
    )
    await stranger.send_without_ids()
    await phone.send_without_ids(source="Another Watch")
    await phone.send()
    assert await stranger.counted() == (0, 240, 0)
    assert await phone.counted() == (240, 240, 0)


async def test_half_the_readings_sent_again(phone):
    await phone.send_without_ids()
    await phone.send(beats=BEATS[:100])
    assert await phone.counted() == (100, 140, 100)
