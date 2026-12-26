"""An upload without a key, when its receipt cannot be written.

The receipt is stored in one transaction with the readings. If only the receipt fails, the
readings stay. If the database connection is lost, both are lost, and the sender has to hear
"try again" (5xx): after a 422 it gives the readings up.

Skipped unless ``E2E_BASE_URL`` + ``E2E_DATABASE_URL`` are set (``make e2e``).
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from uuid import uuid4

import asyncpg
import httpx
import pytest

from tests.e2e.test_android_numbers_e2e import (  # noqa: F401 - the fixture is used by name
    BASE_URL,
    DATABASE_URL,
    NOON,
    _Person,
    _z,
    person,
    pytestmark,
)

WAYS = ("android", "iphone", "iphone-v2")


def _upload(person: _Person, way: str) -> tuple[str, dict]:  # noqa: F811
    body = {"metric": "body_mass", "batch_index": 0, "total_batches": 1}
    reading = {"source": person.phone, "qty": 70}
    if way == "iphone-v2":
        times = {"startDate": _z(NOON), "endDate": _z(NOON + timedelta(seconds=1))}
        reading |= {"uuid": str(uuid4()), "unit": "kg", **times}
        return "/api/v2/apple/batch", {**body, "schema_version": 2, "samples": [reading]}
    reading["date"] = _z(NOON)
    if way == "android":
        reading["provider_object_id"] = "r1"
        body |= {
            "client_platform": "android-health-connect",
            "client_schema_version": 1,
            "bridge_install_id": str(person.owner),
        }
    return "/api/apple/batch", {**body, "samples": [reading]}


async def _send(person: _Person, path: str, body: dict) -> int:  # noqa: F811
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=60) as client:
        return (await client.post(path, json=body, headers={"X-API-Key": person.key})).status_code


async def _receipts(person: _Person) -> list[str]:  # noqa: F811
    rows = await person.rows(
        "SELECT status FROM healthsave_sync_receipts WHERE owner_id = $1 ORDER BY status",
        person.owner,
    )
    return [status for (status,) in rows]


async def _end_the_connection_that_writes_a_receipt(conn: asyncpg.Connection) -> None:
    for _ in range(200):
        if await conn.fetchval(
            "SELECT pg_terminate_backend(pid) FROM pg_locks WHERE NOT granted "
            "AND relation = 'healthsave_sync_receipts'::regclass AND database = "
            "(SELECT oid FROM pg_database WHERE datname = current_database())"
        ):
            return
        await asyncio.sleep(0.05)
    raise AssertionError("the upload did not get to its receipt")


@pytest.mark.parametrize("way", WAYS)
async def test_a_lost_connection_means_try_again(person: _Person, way: str) -> None:  # noqa: F811
    path, body = _upload(person, way)
    conn = await asyncpg.connect(DATABASE_URL)
    try:
        await conn.execute("BEGIN; LOCK TABLE healthsave_sync_receipts IN SHARE MODE")
        first = asyncio.create_task(_send(person, path, body))
        await _end_the_connection_that_writes_a_receipt(conn)
        await conn.execute("COMMIT")
        assert await first == 500
    finally:
        await conn.close()
    assert await person.active("body.weight") == []

    assert await _send(person, path, body) == 200
    assert [row[1] for row in await person.active("body.weight")] == [70.0]
    assert await _receipts(person) == ["failed", "processed"]


@pytest.mark.parametrize("error", ["P0001", "40P01"], ids=["refused", "deadlock"])
@pytest.mark.parametrize("way", WAYS)
async def test_the_readings_stay_when_only_the_receipt_fails(
    person: _Person,  # noqa: F811
    way: str,
    error: str,
) -> None:
    path, body = _upload(person, way)
    name = f"no_receipt_{person.owner.hex}"
    await person.rows(
        f"CREATE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS "
        f"$$ BEGIN RAISE EXCEPTION 'no receipt' USING ERRCODE = '{error}'; END $$"
    )
    try:
        await person.rows(
            f"CREATE TRIGGER {name} BEFORE INSERT ON healthsave_sync_receipts FOR EACH ROW "
            f"WHEN (NEW.owner_id = '{person.owner}') EXECUTE FUNCTION {name}()"
        )
        assert await _send(person, path, body) == 200
    finally:
        await person.rows(f"DROP FUNCTION {name}() CASCADE")
    assert [row[1] for row in await person.active("body.weight")] == [70.0]
    assert await _receipts(person) == []


@pytest.mark.parametrize("error, answer", [("57014", 500), ("22003", 422)])
@pytest.mark.parametrize("way", WAYS)
async def test_a_database_timeout_means_try_again(
    person: _Person,  # noqa: F811
    way: str,
    error: str,
    answer: int,
) -> None:
    """A cancelled statement says nothing about the reading; a number too large does."""
    path, body = _upload(person, way)
    name = f"no_reading_{person.owner.hex}"
    await person.rows(
        f"CREATE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS "
        f"$$ BEGIN RAISE EXCEPTION 'no reading' USING ERRCODE = '{error}'; END $$"
    )
    try:
        await person.rows(
            f"CREATE TRIGGER {name} BEFORE INSERT ON canonical_observations FOR EACH ROW "
            f"WHEN (NEW.owner_id = '{person.owner}') EXECUTE FUNCTION {name}()"
        )
        assert await _send(person, path, body) == answer
    finally:
        await person.rows(f"DROP FUNCTION {name}() CASCADE")
    assert await person.active("body.weight") == []

    assert await _send(person, path, body) == 200
    assert [row[1] for row in await person.active("body.weight")] == [70.0]
