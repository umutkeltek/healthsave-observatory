"""A sample deleted in Apple Health leaves ``quantity_samples`` (migrations 040 and 041)."""

import asyncio
import hashlib
import os
import secrets
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import asyncpg
import httpx
import pytest

BASE_URL = os.getenv("E2E_BASE_URL")
DATABASE_URL = os.getenv("E2E_DATABASE_URL")
METRIC = "environmental_audio_exposure"
REPAIR = Path(__file__).parents[2] / "db/migrations/041_remove_deleted_quantity_samples.sql"
pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        not BASE_URL or not DATABASE_URL, reason="requires the disposable e2e stack"
    ),
]


async def _accounts():
    connection = await asyncpg.connect(DATABASE_URL)
    accounts = []
    try:
        for _ in range(2):
            owner = uuid4()
            keys = {}
            for scope in ("ingest", "read"):
                key = secrets.token_hex(24)
                await connection.execute(
                    "INSERT INTO api_keys (key_hash, label, scope, owner_id) "
                    "VALUES ($1, $2, $3, $4)",
                    hashlib.sha256(key.encode()).hexdigest(),
                    f"e2e-deleted-quantity-{owner.hex[:8]}",
                    scope,
                    owner,
                )
                keys[scope] = key
            accounts.append((owner, keys))
    finally:
        await connection.close()
    return accounts


async def _run(sql, *args):
    connection = await asyncpg.connect(DATABASE_URL)
    try:
        await connection.execute(sql, *args)
    finally:
        await connection.close()


def _as_before_040(at, owners):
    """The rows as a server older than migration 040 left them."""
    asyncio.run(
        _run(
            "UPDATE quantity_samples SET source_uuid = NULL "
            "WHERE owner_id = ANY($1::uuid[]) AND time = $2",
            owners,
            at,
        )
    )


def _push(client, key, readings=(), deletions=(), *, metric=METRIC):
    response = client.post(
        "/api/v2/apple/batch",
        headers={"X-API-Key": key},
        json={
            "schema_version": 2,
            "metric": metric,
            "batch_index": 0,
            "total_batches": 1,
            "samples": list(readings),
            "deletions": [{"uuid": uid} for uid in deletions],
        },
    )
    assert response.status_code == 200, response.text[:500]
    return response.json()


def _sample(at, *, uid=None, value=63):
    stamp = at.isoformat()
    return {
        "uuid": uid or str(uuid4()).upper(),
        "date": stamp,
        "startDate": stamp,
        "endDate": stamp,
        "qty": value,
        "unit": "dBASPL",
        "source": "Synthetic Test Watch",
    }


def _visible(client, key, at):
    response = client.get(
        "/api/v2/export",
        headers={"X-API-Key": key},
        params={
            "metric": "quantity_samples",
            "from": at.date().isoformat(),
            "to": at.date().isoformat(),
        },
    )
    assert response.status_code == 200, response.text[:500]
    return [row["value"] for row in response.json() if row["metric_name"] == METRIC]


async def _stored(owner, at):
    db = await asyncpg.connect(DATABASE_URL)
    try:
        projected = await db.fetch(
            "SELECT value, source_uuid, tableoid::regclass::text AS relation "
            "FROM quantity_samples WHERE owner_id = $1 AND time = $2",
            owner,
            at,
        )
        canonical = await db.fetch(
            "SELECT numeric_value, status, normalizer_id, "
            "provenance->>'raw_payload_ref' AS raw_ref "
            "FROM canonical_observations WHERE owner_id = $1 AND interval_start = $2",
            owner,
            at,
        )
        return [dict(row) for row in projected], [dict(row) for row in canonical]
    finally:
        await db.close()


@pytest.mark.parametrize("legacy", [False, True])
def test_a_deleted_amount_leaves_the_export_and_only_for_that_person(legacy):
    (owner_id, owner), (peer_id, peer) = asyncio.run(_accounts())
    at = (datetime.now(UTC) - timedelta(days=80 if legacy else 92)).replace(microsecond=0)
    sample = _sample(at)
    uuid = sample["uuid"]
    with httpx.Client(base_url=BASE_URL, timeout=45) as client:
        _push(client, owner["ingest"], [sample])
        _push(client, peer["ingest"], [sample])
        if legacy:
            _as_before_040(at, [owner_id, peer_id])
        assert _visible(client, owner["read"], at) == [63]
        assert _visible(client, peer["read"], at) == [63]
        assert (
            _push(client, owner["ingest"], deletions=[uuid.lower()])["deletions"][
                "canonical_superseded"
            ]
            == 1
        )
        assert _visible(client, owner["read"], at) == []
        assert _visible(client, peer["read"], at) == [63]
        assert (
            _push(client, owner["ingest"], deletions=[uuid])["deletions"]["canonical_superseded"]
            == 0
        )
        restored = _push(client, owner["ingest"], [sample])
        assert restored["records_accepted"] == 1, restored
        assert _visible(client, owner["read"], at) == [63], (
            restored["records_inserted_new"],
            restored["records_deduped_existing"],
            asyncio.run(_stored(owner_id, at)),
        )
        replacement = str(uuid4()).upper()
        _push(client, owner["ingest"], [{**sample, "uuid": replacement, "qty": 72}])
        _push(client, owner["ingest"], deletions=[uuid])
        assert _visible(client, owner["read"], at) == [72]
        _push(client, owner["ingest"], deletions=[replacement])
        assert _visible(client, owner["read"], at) == []


def test_deleting_latest_legacy_uuid_restores_active_value():
    (owner_id, owner), (peer_id, peer) = asyncio.run(_accounts())
    at = (datetime.now(UTC) - timedelta(days=65)).replace(microsecond=0)
    earlier = _sample(at)
    latest = _sample(at, value=72)
    with httpx.Client(base_url=BASE_URL, timeout=45) as client:
        _push(client, owner["ingest"], [earlier])
        for keys in (owner, peer):
            _push(client, keys["ingest"], [latest])
        _as_before_040(at, [owner_id, peer_id])
        assert _visible(client, owner["read"], at) == [72]
        _push(client, owner["ingest"], deletions=[latest["uuid"]])
        assert _visible(client, owner["read"], at) == [63]
        assert _visible(client, peer["read"], at) == [72]


@pytest.mark.parametrize("sent_value", [63, 72])
def test_deleting_legacy_uuid_that_is_also_replayed_in_the_batch(sent_value):
    (owner_id, owner), _ = asyncio.run(_accounts())
    at = (datetime.now(UTC) - timedelta(days=72)).replace(microsecond=0)
    sample = _sample(at)
    with httpx.Client(base_url=BASE_URL, timeout=45) as client:
        _push(client, owner["ingest"], [sample])
        _as_before_040(at, [owner_id])
        assert _visible(client, owner["read"], at) == [63]
        _push(client, owner["ingest"], [{**sample, "qty": sent_value}], [sample["uuid"]])
        _, canonical = asyncio.run(_stored(owner_id, at))
        assert [row["status"] for row in canonical] == ["superseded"]
        assert _visible(client, owner["read"], at) == []


def test_quantity_replacement_can_restore_a_uuidless_v1_reading():
    (_, owner), _ = asyncio.run(_accounts())
    at = (datetime.now(UTC) - timedelta(days=110)).replace(microsecond=0)
    legacy = _sample(at)
    del legacy["uuid"]
    replacement = _sample(at, value=72)
    with httpx.Client(base_url=BASE_URL, timeout=45) as client:
        old = client.post(
            "/api/apple/batch",
            headers={"X-API-Key": owner["ingest"]},
            json={"metric": METRIC, "batch_index": 0, "total_batches": 1, "samples": [legacy]},
        )
        assert old.status_code == 200, old.text
        _push(client, owner["ingest"], [replacement])
        assert _visible(client, owner["read"], at) == [72]
        _push(client, owner["ingest"], deletions=[replacement["uuid"]])
        assert _visible(client, owner["read"], at) == [63]


def test_quantity_replacement_never_copies_to_a_different_device_slot():
    (_, owner), _ = asyncio.run(_accounts())
    at = (datetime.now(UTC) - timedelta(days=118)).replace(microsecond=0)
    removed = {**_sample(at), "source": "Test Watch"}
    survivor = {**_sample(at, value=72), "source": "TEST WATCH"}
    with httpx.Client(base_url=BASE_URL, timeout=45) as client:
        _push(client, owner["ingest"], [removed])
        _push(client, owner["ingest"], [survivor])
        assert sorted(_visible(client, owner["read"], at)) == [63, 72]
        _push(client, owner["ingest"], deletions=[removed["uuid"]])
        assert _visible(client, owner["read"], at) == [72]


def test_projection_restores_the_last_reading_in_the_prior_batch():
    (owner_id, owner), _ = asyncio.run(_accounts())
    at = (datetime.now(UTC) - timedelta(days=133)).replace(microsecond=0)

    async def put_first_sample_first_by_id():
        connection = await asyncpg.connect(DATABASE_URL)
        try:
            await connection.execute(
                """
                UPDATE canonical_observations
                SET id = CASE WHEN numeric_value = 61
                              THEN '00000000-0000-4000-8000-000000000001'::uuid
                              ELSE '00000000-0000-4000-8000-000000000002'::uuid END
                WHERE owner_id = $1 AND interval_start = $2
                """,
                owner_id,
                at,
            )
        finally:
            await connection.close()

    with httpx.Client(base_url=BASE_URL, timeout=45) as client:
        _push(client, owner["ingest"], [_sample(at, value=61), _sample(at, value=62)])
        asyncio.run(put_first_sample_first_by_id())
        newest = _sample(at, value=72)
        _push(client, owner["ingest"], [newest])
        _push(client, owner["ingest"], deletions=[newest["uuid"]])
        assert _visible(client, owner["read"], at) == [62]


async def test_repeated_delete_and_concurrent_restore_keep_projection_and_canonical_aligned(
    monkeypatch,
):
    from server.api import deps
    from server.db.session import get_session
    from server.main import app
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from storage.timescale.measurements import default_projection_repository

    (owner_id, keys), _ = await _accounts()
    at = (datetime.now(UTC) - timedelta(days=37)).replace(microsecond=0)
    sample = _sample(at)
    uid = sample["uuid"]
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=10) as http:
        body = {
            "schema_version": 2,
            "metric": METRIC,
            "batch_index": 0,
            "total_batches": 1,
        }
        headers = {"X-API-Key": keys["ingest"]}
        assert (
            await http.post(
                "/api/v2/apple/batch", headers=headers, json={**body, "samples": [sample]}
            )
        ).status_code == 200
        deleted = {**body, "samples": [], "deletions": [{"uuid": uid}]}
        assert (
            await http.post("/api/v2/apple/batch", headers=headers, json=deleted)
        ).status_code == 200

    lookup_finished, release_delete = asyncio.Event(), asyncio.Event()

    class Session(AsyncSession):
        async def execute(self, statement, *args, **kwargs):
            rows = await super().execute(statement, *args, **kwargs)
            if "remove_deleted_quantity_samples" in str(statement):
                lookup_finished.set()
                await release_delete.wait()
            return rows

    engine = create_async_engine(DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://", 1))
    sessions = async_sessionmaker(engine, class_=Session)

    async def session():
        async with sessions() as transaction:
            yield transaction

    monkeypatch.setattr(deps, "API_KEY", os.getenv("API_KEY", "test"))
    monkeypatch.setattr(
        app.state, "measurement_projection", default_projection_repository, raising=False
    )
    monkeypatch.setitem(app.dependency_overrides, get_session, session)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test.invalid"
        ) as client:
            deletion = asyncio.create_task(
                client.post("/api/v2/apple/batch", headers=headers, json=deleted)
            )
            restoration = None
            try:
                await asyncio.wait_for(lookup_finished.wait(), timeout=5)
                restoration = asyncio.create_task(
                    client.post(
                        "/api/v2/apple/batch", headers=headers, json={**body, "samples": [sample]}
                    )
                )
                await asyncio.wait({restoration}, timeout=0.5)
            finally:
                release_delete.set()
            both = [deletion] if restoration is None else [deletion, restoration]
            for response in await asyncio.wait_for(asyncio.gather(*both), timeout=8):
                assert response.status_code == 200, response.text[:500]
        projected, canonical = await _stored(owner_id, at)
        assert [row["status"] for row in canonical] == ["active"]
        assert [row["value"] for row in projected] == [sample["qty"]]
    finally:
        await engine.dispose()


def test_the_update_takes_out_amounts_deleted_before_it_and_nothing_else():
    (owner_id, owner), (peer_id, peer) = asyncio.run(_accounts())
    at = (datetime.now(UTC) - timedelta(days=81)).replace(microsecond=0)
    gone, kept = _sample(at), _sample(at + timedelta(minutes=5), value=64)
    covered = _sample(at + timedelta(minutes=9), value=65)
    on_top = _sample(at + timedelta(minutes=9), value=75)
    ecg = [
        {
            "uuid": str(uuid4()).upper(),
            "start": (at + timedelta(minutes=minute)).isoformat(),
            "end": (at + timedelta(minutes=minute, seconds=30)).isoformat(),
            "averageHeartRate": rate,
            "source": "Synthetic Test Watch",
        }
        for minute, rate in ((1, 58), (2, 59))
    ]

    def everything(owner):
        async def read():
            connection = await asyncpg.connect(DATABASE_URL)
            try:
                rows = await connection.fetch(
                    "SELECT value FROM quantity_samples WHERE owner_id = $1 ORDER BY value", owner
                )
                return [row["value"] for row in rows]
            finally:
                await connection.close()

        return asyncio.run(read())

    with httpx.Client(base_url=BASE_URL, timeout=45) as client:
        for keys in (owner, peer):
            _push(client, keys["ingest"], [gone, kept, covered])
            _push(client, keys["ingest"], [on_top])
            _push(client, keys["ingest"], ecg, metric="ecg")
        before = [58, 59, 63, 64, 75]
        assert everything(owner_id) == everything(peer_id) == before
        _push(client, owner["ingest"], deletions=[gone["uuid"], on_top["uuid"]])
        _push(client, owner["ingest"], deletions=[ecg[0]["uuid"]], metric="ecg")
        after = [59, 64, 65]
        assert everything(owner_id) == after

    async def put_back_what_1_9_0_left():
        connection = await asyncpg.connect(DATABASE_URL)
        try:
            await connection.execute("DELETE FROM quantity_samples WHERE owner_id = $1", owner_id)
            await connection.execute(
                "INSERT INTO quantity_samples "
                "(time, device_id, metric_name, value, unit, source_id, owner_id) "
                "SELECT time, device_id, metric_name, value, unit, source_id, $1 "
                "FROM quantity_samples WHERE owner_id = $2",
                owner_id,
                peer_id,
            )
            await connection.execute(
                "UPDATE quantity_samples SET source_uuid = NULL WHERE owner_id = $1", peer_id
            )
        finally:
            await connection.close()

    asyncio.run(put_back_what_1_9_0_left())
    assert everything(owner_id) == before
    for _ in range(2):
        asyncio.run(_run(REPAIR.read_text()))
        assert everything(owner_id) == after
        assert everything(peer_id) == before
    with httpx.Client(base_url=BASE_URL, timeout=45) as client:
        _push(client, owner["ingest"], deletions=[ecg[1]["uuid"]], metric="ecg")
        assert everything(owner_id) == [64, 65]
        _push(client, peer["ingest"], deletions=[ecg[1]["uuid"]], metric="ecg")
        assert everything(peer_id) == [58, 63, 64, 75]


def test_a_reading_written_over_by_the_version_before_can_still_be_deleted():
    (owner_id, owner), _ = asyncio.run(_accounts())
    at = (datetime.now(UTC) - timedelta(days=57)).replace(microsecond=0)
    first, second = _sample(at), _sample(at, value=72)
    with httpx.Client(base_url=BASE_URL, timeout=45) as client:
        _push(client, owner["ingest"], [first])
        _push(client, owner["ingest"], [second])
        asyncio.run(
            _run(
                "UPDATE quantity_samples SET source_uuid = $1 WHERE owner_id = $2",
                first["uuid"].lower(),
                owner_id,
            )
        )
        _push(client, owner["ingest"], deletions=[second["uuid"]])
        assert _visible(client, owner["read"], at) == [63]
        _push(client, owner["ingest"], deletions=[first["uuid"]])
        assert _visible(client, owner["read"], at) == []


def test_thousands_of_deletions_at_once_answer_within_the_phones_minute():
    (owner_id, owner), _ = asyncio.run(_accounts())
    start = (datetime.now(UTC) - timedelta(days=200)).replace(microsecond=0)
    samples = [_sample(start + timedelta(minutes=n)) for n in range(5000)]
    with httpx.Client(base_url=BASE_URL, timeout=60) as client:
        _push(client, owner["ingest"], samples)
        asyncio.run(
            _run("UPDATE quantity_samples SET source_uuid = NULL WHERE owner_id = $1", owner_id)
        )
        began = time.monotonic()
        _push(client, owner["ingest"], deletions=[sample["uuid"] for sample in samples[1:]])
        assert time.monotonic() - began < 30
        assert _visible(client, owner["read"], start) == [63]
