"""A reading sent before version 1.7.2 has no id. Sent again it has one, and counts once.

Every number here is made up. Skipped unless ``E2E_BASE_URL`` + ``E2E_DATABASE_URL``
are set (``make e2e``).
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import asyncpg
import httpx
import pytest
from server.api.ingest import _write_canonical_observations
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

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
        self, beats=BEATS, late=timedelta(), source=WATCH, metric="heart_rate", lasts=None
    ) -> None:
        """``lasts``: the app also told when each reading ended."""
        samples = [
            {"date": (START + late + STEP * n).isoformat(), "qty": bpm, "source": source}
            | ({} if lasts is None else {"endDate": (START + late + STEP * n + lasts).isoformat()})
            for n, bpm in enumerate(beats)
        ]
        await self._post(
            "/api/apple/batch",
            {"metric": metric, "batch_index": 0, "total_batches": 1, "samples": samples},
        )

    async def send(
        self,
        beats=BEATS,
        one_id=None,
        deletions=(),
        lasts=timedelta(),
        metric="heart_rate",
        writer=None,
    ) -> list[str]:
        """``one_id``: every reading comes out of one packed sample and has its id."""
        samples = [
            {
                "uuid": str(one_id or uuid4()).upper(),
                "startDate": (START + STEP * n).isoformat(),
                "endDate": (START + STEP * n + lasts).isoformat(),
                "qty": bpm,
                "unit": "count/min",
                "source": WATCH,
            }
            | ({"writerBundleId": writer} if writer else {})
            for n, bpm in enumerate(beats)
        ]
        await self._post(
            "/api/v2/apple/batch",
            {
                "schema_version": 2,
                "metric": metric,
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

    async def ends_without_id(self) -> list[int]:
        """The seconds each reading without an id lasts, of those that count."""
        rows = await self.db.fetch(
            """
            SELECT extract(epoch FROM interval_end - interval_start)::int AS lasts
              FROM canonical_observations
             WHERE owner_id = $1 AND status = 'active' AND source_record_uid IS NULL
             ORDER BY 1
            """,
            self.owner,
        )
        return [row["lasts"] for row in rows]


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


_UPLOADS = (
    "SELECT (provenance->>'raw_payload_ref')::bigint FROM canonical_observations "
    "WHERE owner_id = $1"
)
_ANDROID_FORM = {
    "marked": """raw_payload || '{"client_platform": "android-health-connect"}'""",
    "the mark is gone": """raw_payload || '{"bridge_install_id": "e2e"}'""",
    "only the record ids": """jsonb_set(raw_payload, '{samples}', (
        SELECT jsonb_agg(sample || jsonb_build_object('provider_object_id', gen_random_uuid()))
          FROM jsonb_array_elements(raw_payload->'samples') AS sample))""",
}


async def _android_history_stays(phone) -> None:
    ids = await phone.send()
    assert await phone.counted() == (240, 240, 0)
    await phone.send(beats=[], deletions=ids)
    assert await phone.counted() == (0, 240, 240)


@pytest.mark.parametrize("form", _ANDROID_FORM.values(), ids=_ANDROID_FORM)
async def test_a_reading_of_an_android_phone_stays(phone, form):
    """An older server kept no id for these. The kept upload shows who sent them."""
    await phone.send_without_ids()
    await phone.db.execute(
        f"UPDATE raw_ingestion_log SET raw_payload = {form} WHERE id IN ({_UPLOADS})",
        phone.owner,
    )
    await _android_history_stays(phone)


async def test_a_reading_whose_upload_is_gone_stays(phone):
    await phone.send_without_ids()
    uploads = [row[0] for row in await phone.db.fetch(f"{_UPLOADS} GROUP BY 1", phone.owner)]
    await phone.db.execute(
        "DELETE FROM healthsave_sync_receipts WHERE raw_log_id = ANY($1::bigint[])", uploads
    )
    await phone.db.execute("DELETE FROM raw_ingestion_log WHERE id = ANY($1::bigint[])", uploads)
    await _android_history_stays(phone)


async def test_a_reading_that_names_no_upload_stays(phone):
    await phone.send_without_ids()
    await phone.db.execute(
        "UPDATE canonical_observations SET provenance = provenance - 'raw_payload_ref' "
        "WHERE owner_id = $1",
        phone.owner,
    )
    await _android_history_stays(phone)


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


async def test_another_watch_takes_the_row_over_meanwhile(phone):
    """Without an id a row belongs to the watch that sent it last."""
    other_watch = "Another Watch"
    await phone.send_without_ids(beats=[120])
    await phone.send_without_ids(beats=[121], source=other_watch)
    upload = await phone.db.fetchval(
        "SELECT max((provenance->>'raw_payload_ref')::bigint) FROM canonical_observations "
        "WHERE owner_id = $1",
        phone.owner,
    )
    engine = create_async_engine(DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://", 1))
    async with AsyncSession(engine) as other:
        await _write_canonical_observations(
            other,
            metric="heart_rate",
            samples=[{"date": START.isoformat(), "qty": 120, "source": other_watch}],
            owner_id=phone.owner,
            raw_log_id=upload,
        )
        writer = (await other.execute(text("SELECT pg_backend_pid()"))).scalar()
        resend = asyncio.create_task(phone.send(beats=[120]))
        async with asyncio.timeout(30):
            while not await phone.db.fetchval(
                "SELECT EXISTS (SELECT 1 FROM pg_stat_activity "
                "WHERE $1 = ANY(pg_blocking_pids(pid)))",
                writer,
            ):
                assert not resend.done()
                await asyncio.sleep(0.05)
        await other.commit()
        await resend
    await engine.dispose()
    assert await phone.counted() == (1, 2, 0)


async def test_half_the_readings_sent_again(phone):
    await phone.send_without_ids()
    await phone.send(beats=BEATS[:100])
    assert await phone.counted() == (100, 140, 100)


def _seconds(*many) -> list[timedelta]:
    return [timedelta(seconds=seconds) for seconds in many]


async def test_two_readings_that_only_end_at_different_times(phone):
    five, ten = _seconds(5, 10)
    await phone.send_without_ids(beats=[120], lasts=five)
    await phone.send_without_ids(beats=[120], lasts=ten)
    one = uuid4()
    for _ in range(3):
        ids = await phone.send(beats=[120], one_id=one, lasts=five)
        assert await phone.counted() == (1, 1, 1)
        assert await phone.ends_without_id() == [10]
    await phone.send(beats=[], deletions=ids)
    assert await phone.counted() == (0, 1, 2)
    assert await phone.ends_without_id() == [10]


async def test_a_reading_of_another_app_stays(phone):
    resting = {"beats": [52], "metric": "resting_heart_rate"}
    await phone.send_without_ids(**resting)
    await phone.db.execute(
        "UPDATE canonical_observations SET provenance = "
        'provenance || \'{"writer_bundle_id": "com.example.other"}\' WHERE owner_id = $1',
        phone.owner,
    )
    await phone.send(**resting)
    await phone.send(**resting, writer="com.example.watch")
    assert await phone.counted() == (2, 1, 0)
    await phone.send(**resting, writer="com.example.other")
    assert await phone.counted() == (3, 0, 1)


async def test_an_old_reading_did_not_tell_its_end(phone):
    await phone.send_without_ids()
    await phone.send(lasts=timedelta(seconds=5))
    assert await phone.counted() == (240, 0, 240)


@pytest.mark.parametrize("stored", [(10,), (0, 10)], ids=["another end", "two that fit"])
async def test_nobody_knows_which_old_reading_it_is(phone, stored):
    for lasts in _seconds(*stored):
        await phone.send_without_ids(beats=[120], lasts=lasts)
    await phone.send(beats=[120], lasts=timedelta(seconds=5))
    assert await phone.ends_without_id() == list(stored)


async def test_only_the_readings_that_came_in_replace_an_old_one(phone):
    await phone.send(beats=[120])
    await phone.send_without_ids(beats=[120])
    await phone.send(beats=[121])
    assert await phone.counted() == (2, 1, 0)
