import asyncio
import hashlib
import json
import os
import secrets
import subprocess
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import asyncpg
import httpx
import pytest

BASE_URL = os.getenv("E2E_BASE_URL")
DATABASE_URL = os.getenv("E2E_DATABASE_URL")
pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        not BASE_URL or not DATABASE_URL, reason="requires the disposable e2e stack"
    ),
]


async def _participants():
    peoples_keys = []
    connection = await asyncpg.connect(DATABASE_URL)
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
                    f"e2e-health-age-{owner.hex[:8]}",
                    scope,
                    owner,
                )
                keys[scope] = key
            peoples_keys.append((owner, keys))
    finally:
        await connection.close()
    return peoples_keys


def _wire_date(instant):
    return instant.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _interval(start, end, *, writer=None, **fields):
    sample = {
        "uuid": str(uuid4()),
        "startDate": _wire_date(start),
        "endDate": _wire_date(end),
        "source": "Same Test Watch",
        "tzOffsetMinutes": int(start.utcoffset().total_seconds() / 60),
        **fields,
    }
    if writer is not None:
        sample["writerBundleId"] = writer
    return sample


def _all_source_day(start, number, unit):
    wire_start = _wire_date(start)
    return {
        "date": wire_start,
        "localDate": start.date().isoformat(),
        "startDate": wire_start,
        "endDate": _wire_date(start + timedelta(days=1)),
        "tzOffsetMinutes": int(start.utcoffset().total_seconds() / 60),
        "source": "HealthKit Statistics",
        "aggregation": "day_total",
        "qty": number,
        "unit": unit,
    }


def _batches():
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    first, second = "com.example.watch-a", "com.example.watch-b"
    batches = defaultdict(list)
    for days_ago in range(1, 17):
        day = today - timedelta(days=days_ago)
        batches["resting_heart_rate"].append(
            _interval(day, day, writer=first, qty=61, unit="count/min")
        )
        batches["sleep_analysis"].extend(
            [
                _interval(day, day + timedelta(hours=7), writer=first, value="Deep"),
                _interval(day, day + timedelta(hours=4), writer=first, value="Core"),
            ]
        )
        if days_ago <= 14:
            batches["resting_heart_rate"].append(
                _interval(day, day, writer=second, qty=84, unit="count/min")
            )
            batches["sleep_analysis"].append(
                _interval(day, day + timedelta(hours=4), writer=second, value="Deep")
            )
        batches["step_count"].append(_all_source_day(day, 9000, "count"))
        batches["apple_exercise_time"].append(_all_source_day(day, 60, "min"))
        workout = day + timedelta(hours=9)
        workout_end = workout + timedelta(minutes=20)
        batches["workouts"].extend(
            [_interval(workout, workout_end, name="Running", duration=1200) for _ in range(2)]
        )
        for seconds, rate in ((5, 155), (25, 150)):
            at = workout + timedelta(seconds=seconds)
            batches["heart_rate"].append(_interval(at, at, qty=rate, unit="count/min"))
    return batches


def _post_batches(client, batches, key, *, send_writers):
    for metric, samples in batches.items():
        if not send_writers:
            samples = [
                {name: value for name, value in row.items() if name != "writerBundleId"}
                for row in samples
            ]
        response = client.post(
            "/api/v2/apple/batch",
            headers={"X-API-Key": key},
            json={
                "schema_version": 2,
                "metric": metric,
                "batch_index": 0,
                "total_batches": 1,
                "source_bundle_id": "com.healthsave.ios",
                "samples": samples,
            },
        )
        assert response.status_code == 200, response.text[:500]
        assert response.json()["records_received"] == len(samples)


def _post_sync_plan(client, batches, key, *, metrics=None):
    response = client.put(
        f"/api/v2/sync/runs/{uuid4()}/summary",
        headers={"X-API-Key": key},
        json={
            "outcome": "completed",
            "delivery": "foreground",
            "intent": "latest_changes",
            "records_sent": sum(map(len, batches.values())),
            "metrics_checked": metrics
            if metrics is not None
            else [
                "activity_summaries" if metric == "apple_exercise_time" else metric
                for metric in batches
            ],
            "client_platform": "ios",
        },
    )
    assert response.status_code == 200, response.text[:500]


def _post_android(client, metric, samples, key):
    phone = {
        "source": "Pixel Test Phone",
        "source_bundle_id": "com.google.android.apps.fitness",
        "device_manufacturer": "Google",
        "device_model": "Pixel Test Phone",
        "source_revision_operating_system": "Android 16",
    }
    response = client.post(
        "/api/apple/batch",
        headers={"X-API-Key": key},
        json={
            "metric": metric,
            "batch_index": 0,
            "total_batches": 1,
            "client_schema_version": 1,
            "client_platform": "android-health-connect",
            "bridge_install_id": key[:16],
            "samples": [
                {**phone, **sample, "provider_object_id": f"{metric}-{n}"}
                for n, sample in enumerate(samples)
            ],
        },
    )
    assert response.status_code == 200, response.text[:500]


@pytest.mark.parametrize("android_days", [range(1, 17), range(17, 60)])
def test_an_android_phone_in_the_same_home_does_not_change_the_estimate(android_days):
    (_, owner), _ = asyncio.run(_participants())
    batches = _batches()
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    nights = [today - timedelta(days=n) for n in android_days]
    with httpx.Client(base_url=BASE_URL, timeout=30) as client:

        def estimate():
            read = client.post(
                "/api/v2/health-age", headers={"X-API-Key": owner["read"]}, json={"age": 29}
            )
            assert read.status_code == 200, read.text[:500]
            return read.json()

        _post_batches(client, batches, owner["ingest"], send_writers=True)
        iphone_only = estimate()
        assert iphone_only["health_age"] is not None

        _post_android(
            client,
            "resting_heart_rate",
            [
                {"date": _wire_date(day + timedelta(hours=7)), "qty": 90, "unit": "count/min"}
                for day in nights
            ],
            owner["ingest"],
        )
        _post_android(
            client,
            "sleep_analysis",
            [
                {
                    "startDate": _wire_date(day + timedelta(minutes=30)),
                    "endDate": _wire_date(day + timedelta(hours=5)),
                    "value": "Deep",
                }
                for day in nights
            ],
            owner["ingest"],
        )
        assert estimate() == iphone_only


def test_a_reading_that_an_android_phone_sends_again_still_counts():
    (person, owner), _ = asyncio.run(_participants())
    batches = _batches()
    by_the_iphone = [
        {
            "date": sample["startDate"],
            "qty": sample["qty"],
            "unit": sample["unit"],
            "source": sample["source"],
        }
        for sample in batches.pop("resting_heart_rate")
        if sample["qty"] == 61
    ]
    with httpx.Client(base_url=BASE_URL, timeout=30) as client:

        def resting():
            read = client.post(
                "/api/v2/health-age", headers={"X-API-Key": owner["read"]}, json={"age": 29}
            )
            assert read.status_code == 200, read.text[:500]
            return read.json()["habits"]["resting_heart_rate"], read.json()["days"]

        response = client.post(
            "/api/apple/batch",
            headers={"X-API-Key": owner["ingest"]},
            json={
                "metric": "resting_heart_rate",
                "batch_index": 0,
                "total_batches": 1,
                "samples": by_the_iphone,
            },
        )
        assert response.status_code == 200, response.text[:500]
        _post_batches(client, batches, owner["ingest"], send_writers=True)
        before = resting()
        assert before[0] == 61
        _post_android(client, "resting_heart_rate", by_the_iphone, owner["ingest"])

        async def taken_over():
            connection = await asyncpg.connect(DATABASE_URL)
            try:
                return await connection.fetchval(
                    "SELECT count(*) FROM canonical_observations WHERE owner_id = $1 "
                    "AND metric_id = 'vital.resting_heart_rate' "
                    "AND provenance ? 'phone_record_id'",
                    person,
                )
            finally:
                await connection.close()

        assert asyncio.run(taken_over()) == len(by_the_iphone)
        assert resting() == before


def test_exercise_that_was_never_sent_is_not_zero_minutes():
    (_, never_said), (_, said_none) = asyncio.run(_participants())
    batches = _batches()
    del batches["apple_exercise_time"]
    with httpx.Client(base_url=BASE_URL, timeout=30) as client:

        def estimate(owner):
            read = client.post(
                "/api/v2/health-age", headers={"X-API-Key": owner["read"]}, json={"age": 29}
            )
            assert read.status_code == 200, read.text[:500]
            return read.json()

        _post_batches(client, batches, never_said["ingest"], send_writers=True)
        unknown = estimate(never_said)
        assert unknown["cardio_sync_coverage"] == "unverified"
        assert unknown["habits"]["cardio_minutes"] is None
        assert unknown["missing"] == ["cardio_minutes"]
        assert unknown["health_age"] is None

        _post_batches(client, batches, said_none["ingest"], send_writers=True)
        _post_sync_plan(
            client, batches, said_none["ingest"], metrics=[*batches, "activity_summaries"]
        )
        told = estimate(said_none)
        assert told["cardio_sync_coverage"] == "included"
        assert told["habits"]["cardio_minutes"] == 0
        assert told["health_age"] is not None


def test_unrecognized_writer_never_rejects_a_batch_or_identifies_a_source():
    (_, owner), _ = asyncio.run(_participants())
    batches = _batches()
    for metric in ("resting_heart_rate", "sleep_analysis"):
        for sample, writer in zip(
            batches[metric], ("com.example.my_app", "", "a" * 256, 42), strict=False
        ):
            sample["writerBundleId"] = writer
    with httpx.Client(base_url=BASE_URL, timeout=30) as client:
        _post_batches(client, batches, owner["ingest"], send_writers=True)
        result = client.post(
            "/api/v2/health-age", headers={"X-API-Key": owner["read"]}, json={"age": 29}
        )
        assert result.status_code == 200
        assert result.json()["writer_backfill_needed"]
        assert result.json()["health_age"] is None
        assert result.json()["habits"]["steps"] == 9000


def test_same_label_writers_match_iphone_for_a_test_owner():
    (_, first), (peer_owner, peer) = asyncio.run(_participants())
    batches = _batches()

    with httpx.Client(base_url=BASE_URL, timeout=30) as client:
        params = {"age": 29}
        authored = {"X-API-Key": first["read"]}
        _post_batches(client, batches, first["ingest"], send_writers=False)
        legacy = client.post("/api/v2/health-age", headers=authored, json=params)
        assert legacy.status_code == 200, legacy.text[:500]
        assert legacy.json()["health_age"] is None
        assert legacy.json()["writer_backfill_needed"]

        _post_batches(client, batches, first["ingest"], send_writers=True)
        result = client.post("/api/v2/health-age", headers=authored, json=params)
        assert result.status_code == 200, result.text[:500]
        assert result.headers["Cache-Control"] == "private, no-store"
        fresh = result.json()
        assert fresh["habits"] == {
            "resting_heart_rate": 61,
            "steps": 9000,
            "sleep_hours": 7,
            "cardio_minutes": 427,
        }
        assert round(fresh["health_age"], 3) == 26.031
        assert not fresh["writer_backfill_needed"]

        _post_batches(client, batches, first["ingest"], send_writers=False)
        replay = client.post("/api/v2/health-age", headers=authored, json=params)
        assert replay.status_code == 200
        assert replay.json() == fresh

        future = client.post("/api/v2/health-age", headers=authored, json={**params, "steps": 8000})
        assert future.status_code == 200
        assert future.json()["health_age"] == fresh["health_age"]
        assert future.json()["future_age"] > fresh["health_age"]

        foreign = client.post(
            "/api/v2/health-age", headers=authored, params={"owner": str(peer_owner)}, json=params
        )
        assert foreign.status_code == 403
        empty_peer = client.post(
            "/api/v2/health-age", headers={"X-API-Key": peer["read"]}, json=params
        )
        assert empty_peer.status_code == 200
        assert empty_peer.json()["health_age"] is None


def test_legacy_uuidless_sleep_only_reconciles_when_one_writer_matches():
    (_, first), (_, peer) = asyncio.run(_participants())
    batches = _batches()
    legacy = batches["sleep_analysis"][0]
    legacy = {key: value for key, value in legacy.items() if key not in {"uuid", "writerBundleId"}}
    ambiguous = {
        **batches,
        "sleep_analysis": [
            *batches["sleep_analysis"],
            {
                **batches["sleep_analysis"][0],
                "uuid": str(uuid4()),
                "writerBundleId": "com.example.watch-b",
            },
        ],
    }
    with httpx.Client(base_url=BASE_URL, timeout=30) as client:
        for owner, v2 in [(first, batches), (peer, ambiguous)]:
            v1 = client.post(
                "/api/apple/batch",
                headers={"X-API-Key": owner["ingest"]},
                json={
                    "metric": "sleep_analysis",
                    "batch_index": 0,
                    "total_batches": 1,
                    "samples": [legacy],
                },
            )
            assert v1.status_code == 200, v1.text[:500]
            _post_batches(client, v2, owner["ingest"], send_writers=True)
        for owner, unresolved in [(first, False), (peer, True)]:
            read = client.post(
                "/api/v2/health-age", headers={"X-API-Key": owner["read"]}, json={"age": 29}
            )
            assert read.status_code == 200, read.text[:500]
            summary = read.json()
            assert summary["writer_backfill_needed"] is unresolved
            assert (summary["health_age"] is None) is unresolved
            if not unresolved:
                assert summary["habits"]["sleep_hours"] == 7


def test_v1_uuidless_resting_rate_recovers_after_unambiguous_v2_backfill():
    (_, owner), _ = asyncio.run(_participants())
    batches = _batches()
    sample = batches["resting_heart_rate"][0]
    legacy = {
        "date": sample["startDate"],
        "qty": sample["qty"],
        "unit": sample["unit"],
        "source": sample["source"],
    }
    sample["endDate"] = _wire_date(
        datetime.fromisoformat(sample["startDate"]) + timedelta(minutes=3)
    )
    with httpx.Client(base_url=BASE_URL, timeout=30) as client:
        response = client.post(
            "/api/apple/batch",
            headers={"X-API-Key": owner["ingest"]},
            json={
                "metric": "resting_heart_rate",
                "batch_index": 0,
                "total_batches": 1,
                "samples": [legacy],
            },
        )
        assert response.status_code == 200, response.text[:500]
        _post_batches(client, batches, owner["ingest"], send_writers=True)
        read = client.post(
            "/api/v2/health-age", headers={"X-API-Key": owner["read"]}, json={"age": 29}
        )
        assert read.status_code == 200, read.text[:500]
        assert read.json()["days"]["resting_heart_rate"] == 16
        assert read.json()["habits"]["resting_heart_rate"] == 61
        assert read.json()["health_age"] is not None


def test_disjoint_workouts_sharing_a_minute_do_not_average_together():
    (_, owner), _ = asyncio.run(_participants())
    batches = _batches()
    batches["workouts"] = []
    batches["heart_rate"] = []
    for day_total in batches["apple_exercise_time"]:
        at = datetime.fromisoformat(day_total["startDate"]) + timedelta(hours=9)
        for begin, end, bpm in [(0, 15, 160), (30, 45, 100)]:
            start, stop = at + timedelta(seconds=begin), at + timedelta(seconds=end)
            batches["workouts"].append(_interval(start, stop, name="Running", duration=15))
            pulse = start + timedelta(seconds=5)
            batches["heart_rate"].append(_interval(pulse, pulse, qty=bpm, unit="count/min"))
        batches["heart_rate"].append(
            _interval(
                at - timedelta(seconds=5), at + timedelta(seconds=2), qty=180, unit="count/min"
            )
        )
    with httpx.Client(base_url=BASE_URL, timeout=30) as client:
        _post_batches(client, batches, owner["ingest"], send_writers=True)
        read = client.post(
            "/api/v2/health-age", headers={"X-API-Key": owner["read"]}, json={"age": 29}
        )
        assert read.status_code == 200, read.text[:500]
        assert read.json()["habits"]["cardio_minutes"] == 427


def test_chosen_sync_can_leave_workouts_out_without_suggesting_parity():
    (_, owner), _ = asyncio.run(_participants())
    batches = {key: value for key, value in _batches().items() if key != "workouts"}
    with httpx.Client(base_url=BASE_URL, timeout=30) as client:
        _post_batches(client, batches, owner["ingest"], send_writers=True)
        _post_sync_plan(client, batches, owner["ingest"])
        read = client.post(
            "/api/v2/health-age", headers={"X-API-Key": owner["read"]}, json={"age": 29}
        )
        assert read.status_code == 200, read.text[:500]
        assert read.json()["cardio_sync_coverage"] == "omitted"
        assert read.json()["health_age"] is None
        assert read.json()["habits"]["cardio_minutes"] is None


def test_latest_plan_omitting_activity_withholds_cardio_with_older_totals():
    (_, owner), _ = asyncio.run(_participants())
    batches = _batches()
    batches["apple_exercise_time"] = batches["apple_exercise_time"][8:]
    with httpx.Client(base_url=BASE_URL, timeout=30) as client:
        _post_batches(client, batches, owner["ingest"], send_writers=True)
        _post_sync_plan(
            client,
            batches,
            owner["ingest"],
            metrics=[
                "sleep_analysis",
                "workouts",
                "heart_rate",
                "resting_heart_rate",
                "step_count",
            ],
        )
        read = client.post(
            "/api/v2/health-age", headers={"X-API-Key": owner["read"]}, json={"age": 29}
        )
        assert read.status_code == 200, read.text[:500]
        assert read.json()["cardio_sync_coverage"] == "omitted"
        assert read.json()["habits"]["cardio_minutes"] is None
        assert read.json()["health_age"] is None


@pytest.mark.parametrize("metric", ["workouts", "heart_rate"])
def test_deleted_cardio_input_cannot_reappear_from_the_same_owners_v1_history(metric):
    (_, owner), (_, peer) = asyncio.run(_participants())
    batches = _batches()
    batches["workouts"] = batches["workouts"][::2]
    if metric == "workouts":
        legacy = [
            {
                "start": sample["startDate"],
                "end": sample["endDate"],
                "name": sample["name"],
                "duration": sample["duration"],
                "source": sample["source"],
            }
            for sample in batches[metric]
        ]
    else:
        legacy = [
            {"date": sample["startDate"], "qty": sample["qty"], "source": sample["source"]}
            for sample in batches[metric]
        ]
    with httpx.Client(base_url=BASE_URL, timeout=30) as client:

        def cardio(keys):
            result = client.post(
                "/api/v2/health-age", headers={"X-API-Key": keys["read"]}, json={"age": 29}
            )
            assert result.status_code == 200, result.text[:500]
            return result.json()["habits"]["cardio_minutes"]

        for keys in (owner, peer):
            old = client.post(
                "/api/apple/batch",
                headers={"X-API-Key": keys["ingest"]},
                json={"metric": metric, "batch_index": 0, "total_batches": 1, "samples": legacy},
            )
            assert old.status_code == 200, old.text[:500]
            _post_batches(client, batches, keys["ingest"], send_writers=True)
            assert cardio(keys) == 427
        deleted = client.post(
            "/api/v2/apple/batch",
            headers={"X-API-Key": owner["ingest"]},
            json={
                "schema_version": 2,
                "metric": metric,
                "batch_index": 0,
                "total_batches": 1,
                "samples": [],
                "deletions": [{"uuid": sample["uuid"]} for sample in batches[metric]],
            },
        )
        assert deleted.status_code == 200, deleted.text[:500]
        assert cardio(owner) == 420
        assert cardio(peer) == 427


def test_each_participant_can_read_in_their_phone_calendar_zone():
    (_, owner), (peer_id, peer) = asyncio.run(_participants())
    zone = ZoneInfo("America/Los_Angeles")
    today = datetime.now(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    batches = _batches()
    batches["resting_heart_rate"] = []
    batches["sleep_analysis"] = []
    for ago in range(1, 17):
        day = today - timedelta(days=ago)
        rhr = (day + timedelta(hours=23, minutes=45)).astimezone(UTC)
        sleep = (day - timedelta(days=1) + timedelta(hours=11, minutes=55)).astimezone(UTC)
        batches["resting_heart_rate"].append(
            _interval(rhr, rhr, writer="com.example.watch-a", qty=61, unit="count/min")
        )
        batches["sleep_analysis"].append(
            _interval(sleep, sleep + timedelta(hours=7), writer="com.example.watch-a", value="Deep")
        )
    with httpx.Client(base_url=BASE_URL, timeout=30) as client:
        _post_batches(client, batches, owner["ingest"], send_writers=True)
        _post_batches(client, batches, peer["ingest"], send_writers=True)
        params = {"age": 29, "time_zone": zone.key}
        path = "/api/v2/health-age"
        reads = [
            client.post(path, headers={"X-API-Key": participant["read"]}, json=params)
            for participant in (owner, peer)
        ]
        assert all(read.status_code == 200 for read in reads)
        assert all(read.json()["time_zone"] == zone.key for read in reads)
        assert all(read.json()["days"]["resting_heart_rate"] == 16 for read in reads)
        assert all(read.json()["days"]["sleep_hours"] == 16 for read in reads)
        allowed = {"X-API-Key": owner["read"]}
        assert (
            client.post(
                path, headers=allowed, params={"owner": str(peer_id)}, json=params
            ).status_code
            == 403
        )
        assert (
            client.post(path, headers=allowed, json={**params, "time_zone": "../UTC"}).status_code
            == 422
        )


def _timestamped_phone_fixture(now):
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    batches = defaultdict(list)
    first, second = "com.example.watch-a", "com.example.watch-b"
    for ago in range(15, 29):
        day = today - timedelta(days=ago)
        for writer, minute, bpm in ((first, 30, 61), (second, 45, 84)):
            at = day.replace(hour=23, minute=minute).astimezone(UTC)
            batches["resting_heart_rate"].append(
                _interval(at, at, writer=writer, qty=bpm, unit="count/min")
            )
    for ago in range(1, 17):
        day = today - timedelta(days=ago)
        before_noon = day.replace(hour=11, minute=55).astimezone(UTC)
        after_noon = (day - timedelta(days=1)).replace(hour=12, minute=5).astimezone(UTC)
        batches["sleep_analysis"].extend(
            [
                _interval(after_noon, after_noon + timedelta(hours=7), writer=first, value="Deep"),
                _interval(
                    before_noon, before_noon + timedelta(minutes=10), writer=first, value="Core"
                ),
            ]
        )
        if ago <= 14:
            batches["sleep_analysis"].append(
                _interval(after_noon, after_noon + timedelta(hours=4), writer=second, value="Deep")
            )
        batches["step_count"].append(_all_source_day(day, 9000, "count"))
        batches["apple_exercise_time"].append(_all_source_day(day, 60, "min"))
        at = day.replace(hour=10).astimezone(UTC)
        for begin, stop in [(0, 15), (15, 20), (30, 50)]:
            batches["workouts"].append(
                _interval(
                    at + timedelta(seconds=begin),
                    at + timedelta(seconds=stop),
                    name="Running",
                    duration=stop - begin,
                )
            )
        for seconds, bpm in [(5, 160), (17, 150), (42, 100)]:
            pulse = at + timedelta(seconds=seconds)
            batches["heart_rate"].append(_interval(pulse, pulse, qty=bpm, unit="count/min"))
        batches["heart_rate"].append(
            _interval(
                at - timedelta(seconds=5), at + timedelta(seconds=2), qty=180, unit="count/min"
            )
        )
    return batches


async def _selected_writers(owner, now):
    from analysis.statistical.health_age import HealthAgeSample, read_synced_health_age
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from storage.timescale.health_age import apple_health_age_samples

    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    db = create_async_engine(DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://", 1))
    try:
        async with AsyncSession(db) as session:
            rows = await apple_health_age_samples(
                session,
                owner_id=owner,
                start_at=today - timedelta(days=91),
                complete_start=today - timedelta(days=90),
                complete_end=today,
                now=now,
            )
    finally:
        await db.dispose()
    reading = read_synced_health_age(
        [HealthAgeSample(**row) for row in rows], now=now, age=29
    ).reading
    return {"resting_source": reading.resting_source, "sleep_source": reading.sleep_source}


@pytest.mark.skipif(
    not os.getenv("HEALTH_AGE_IPHONE_PARITY_BIN"), reason="requires the Swift reader fixture runner"
)
def test_phone_and_observatory_use_the_same_timestamped_inputs():
    zone = ZoneInfo("America/Los_Angeles")
    now = datetime.now(zone).replace(microsecond=0)
    batches = _timestamped_phone_fixture(now)
    # The second test account has the same sample identities, but different values
    # and a different selected resting writer.
    peer_batches = {
        **batches,
        "resting_heart_rate": [
            {**row, "writerBundleId": "com.example.watch-z"}
            if row["writerBundleId"] == "com.example.watch-a"
            else row
            for row in batches["resting_heart_rate"]
        ],
        "step_count": [{**row, "qty": 7800} for row in batches["step_count"]],
    }
    accounts = asyncio.run(_participants())
    reads = []
    reports = []
    with httpx.Client(base_url=BASE_URL, timeout=30) as client:
        for (owner, keys), fixture_batches in zip(accounts, (batches, peer_batches), strict=True):
            fixture = {
                "now": now.isoformat(),
                "zone": zone.key,
                "age": 29,
                "futureSteps": 8000,
                "batches": fixture_batches,
            }
            native = json.loads(
                subprocess.check_output(
                    [os.environ["HEALTH_AGE_IPHONE_PARITY_BIN"]],
                    input=json.dumps(fixture),
                    text=True,
                )
            )
            _post_batches(client, fixture_batches, keys["ingest"], send_writers=True)
            _post_sync_plan(client, fixture_batches, keys["ingest"])
            read = client.post(
                "/api/v2/health-age",
                headers={"X-API-Key": keys["read"]},
                json={"age": 29, "steps": 8000, "time_zone": zone.key},
            )
            assert read.status_code == 200, read.text[:500]
            api = read.json()
            assert api["cardio_sync_coverage"] == "included"
            assert api["health_age"] is not None
            selected = asyncio.run(_selected_writers(owner, now))
            assert selected == {key: native[key] for key in selected}
            assert api["days"] == native["days"]
            assert api["habits"] == pytest.approx(native["habits"])
            assert api["health_age"] == pytest.approx(native["health_age"], abs=1e-9)
            assert api["future_age"] == pytest.approx(native["future_age"], abs=1e-9)
            print(json.dumps(native, sort_keys=True))
            reads.append(api)
            reports.append({"owner": str(owner), "zone": zone.key, **native})
        for (owner, keys), (peer, _) in (accounts, reversed(accounts)):
            assert owner != peer
            response = client.post(
                "/api/v2/health-age",
                headers={"X-API-Key": keys["read"]},
                params={"owner": str(peer)},
                json={"age": 29, "time_zone": zone.key},
            )
            assert response.status_code == 403
            assert (
                client.post(
                    "/api/v2/health-age", headers={"X-API-Key": keys["ingest"]}, json={"age": 29}
                ).status_code
                == 403
            )
            assert (
                client.get("/api/v2/health-age", headers={"X-API-Key": keys["read"]}).status_code
                == 405
            )
    assert reads[0]["health_age"] != reads[1]["health_age"]
    if report_path := os.getenv("HEALTH_AGE_IPHONE_PARITY_REPORT"):
        with open(report_path, "w", encoding="utf-8") as file:
            json.dump(reports, file, indent=2)


def _watch_history(case, now):
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    batches = defaultdict(list)
    for ago in range(1, 21 if case == "short_change" else 91):
        day = today - timedelta(days=ago)
        batches["step_count"].append(_all_source_day(day, 8200, "count"))
        if case == "partial_cardio":
            if ago % 2 == 0:
                batches["apple_exercise_time"].append(_all_source_day(day, 60, "min"))
        elif case == "alternate_today":
            if ago % 2 == 0:
                batches["apple_exercise_time"].append(_all_source_day(day, 45, "min"))
        elif case in ("rest_days", "alternate_rest"):
            if ago % 7 < 3:
                batches["apple_exercise_time"].append(_all_source_day(day, 60, "min"))
        else:
            batches["apple_exercise_time"].append(_all_source_day(day, 30, "min"))
        devices = ["a"]
        if case in ("another_name", "same_night") and ago <= 60 and ago % 4:
            devices.append("b")
        if (
            (case == "alternate_today" and ago % 2 == 1)
            or (case == "replacement_today" and ago > 14)
            or (case in ("alternate", "alternate_rest") and ago % 2 == 0)
            or (case in ("replacement", "large_change", "rest_days", "sleep_change") and ago > 45)
            or (case == "short_change" and ago > 10)
        ):
            devices = ["b"]
        for device in devices:
            writer = "com.example." + device
            name = "Ring" if case == "another_name" and device == "b" else "Watch"
            rate, hours = 64, 7
            if device == "b":
                rate, hours = (
                    (87, 5) if case in ("large_change", "another_name", "same_night") else (67, 6.5)
                )
            if case == "replacement_today":
                rate = 87 if device == "a" else 64
            if case == "alternate_today":
                rate = 60 if device == "a" else 63
            if case in ("varied", "partial") and ago % 6 == 0:
                hours = 5
            if case == "sleep_change" and device == "b":
                hours = 4
            if case in ("partial_rate", "skipped_rate"):
                rate = 80
            if case == "partial_cardio":
                rate = 63 + ago % 3
            if case in ("partial_rate", "partial_cardio", "skipped_rate") and ago <= 30:
                later = day + timedelta(hours=20)
                batches["resting_heart_rate"].append(
                    _interval(
                        later,
                        later,
                        writer="com.example.b",
                        source=name,
                        qty=rate + 1 if case == "partial_cardio" else 90,
                        unit="count/min",
                        date=_wire_date(later),
                    )
                )
            at = day + timedelta(hours=9)
            if case != "skipped_rate" or ago != 10:
                batches["resting_heart_rate"].append(
                    _interval(
                        at,
                        at,
                        writer=writer,
                        source=name,
                        qty=rate,
                        unit="count/min",
                        date=_wire_date(at),
                    )
                )
            if case == "corrected" and ago == 1:
                evening = day + timedelta(hours=20)
                batches["resting_heart_rate"].append(
                    _interval(
                        evening,
                        evening,
                        writer=writer,
                        source=name,
                        qty=68,
                        unit="count/min",
                        date=_wire_date(evening),
                    )
                )
            start = day - timedelta(hours=1)
            parts = [(0, hours, "Deep")]
            if case == "stages":
                parts = [(0, 7, "Asleep"), (0, 2, "Core"), (2, 5, "Deep"), (5, 7, "REM")]
            if case == "short_track":
                parts = [(0, 4, "Deep"), (4.25, 8, "Core")]
            second_nights = 25 if case == "missed_week" else 30
            has_second = case in (
                "partial_sleep",
                "skipped_sleep",
                "handover",
                "missed_start",
                "missed_week",
            )
            if case == "short_track" or (has_second and ago <= second_nights):
                stop = start + timedelta(hours=3.9 if case == "short_track" else 4.5)
                batches["sleep_analysis"].append(
                    _interval(start, stop, writer="com.example.0", source=name, value="Deep")
                )
            if (
                (case == "skipped_sleep" and ago == 10)
                or (case == "handover" and ago <= 10)
                or (case == "missed_start" and ago == 30)
                or (case == "missed_week" and 20 <= ago <= 25)
            ):
                continue
            for begin, end, stage in parts:
                batches["sleep_analysis"].append(
                    _interval(
                        start + timedelta(hours=begin),
                        start + timedelta(hours=end),
                        writer=writer,
                        source=name,
                        value=stage,
                    )
                )
    if case in ("alternate_today", "replacement_today"):
        batches["resting_heart_rate"].append(
            _interval(
                today,
                today,
                writer="com.example.a",
                source="Watch",
                qty=60 if case == "alternate_today" else 87,
                unit="count/min",
                date=_wire_date(today),
            )
        )
    return batches


def _phone_upload(case, batches):
    return {
        metric: [
            {
                key: value
                for key, value in row.items()
                if key != "writerBundleId"
                or (case == "mixed" and index < 45)
                or (case == "partial" and index < 89)
            }
            for index, row in enumerate(samples)
        ]
        for metric, samples in batches.items()
    }


@pytest.mark.parametrize(
    "case",
    [
        "one",
        "another_name",
        "alternate",
        "same_night",
        "replacement",
        "mixed",
        "stages",
        "corrected",
        "large_change",
        "partial",
        "varied",
        "short_change",
        "rest_days",
        "alternate_rest",
        "alternate_today",
        "replacement_today",
        "sleep_change",
        "partial_sleep",
        "short_track",
        "partial_rate",
        "partial_cardio",
        "skipped_sleep",
        "handover",
        "skipped_rate",
        "missed_start",
        "missed_week",
    ],
)
def test_estimates_from_source_names(case):
    now = datetime.now(UTC).replace(microsecond=0)
    batches = _watch_history(case, now)
    (_, keys), _ = asyncio.run(_participants())
    upload = _phone_upload(case, batches)
    with httpx.Client(base_url=BASE_URL, timeout=30) as client:
        _post_batches(client, upload, keys["ingest"], send_writers=True)
        _post_sync_plan(
            client,
            upload,
            keys["ingest"],
            metrics=[
                "activity_summaries",
                "workouts",
                "heart_rate",
                "sleep_analysis",
                "resting_heart_rate",
                "step_count",
            ],
        )
        response = client.post(
            "/api/v2/health-age",
            headers={"X-API-Key": keys["read"]},
            json={"age": 42, "time_zone": "UTC"},
        )
        assert response.status_code == 200, response.text[:500]
        result = response.json()
    value = result["health_age"]
    if runner := os.getenv("HEALTH_AGE_IPHONE_PARITY_BIN"):
        fixture = {
            "now": now.isoformat(),
            "zone": "UTC",
            "age": 42,
            "futureSteps": 8000,
            "batches": batches,
        }
        phone = json.loads(
            subprocess.check_output([runner], input=json.dumps(fixture), text=True)
        ).get("health_age")
        assert (phone is None) == (case == "short_change")
        if path := os.getenv("HEALTH_AGE_SOURCE_REPORT"):
            with open(path, "a", encoding="utf-8") as report:
                print(json.dumps({"case": case, "phone": phone, "page": value}), file=report)
        if value is not None:
            assert abs(value - phone) <= 0.5
    if case in (
        "same_night",
        "large_change",
        "short_change",
        "rest_days",
        "alternate_rest",
        "alternate_today",
        "replacement_today",
        "sleep_change",
        "partial_sleep",
        "short_track",
        "partial_rate",
        "partial_cardio",
        "skipped_sleep",
        "handover",
        "skipped_rate",
        "missed_start",
        "missed_week",
    ):
        assert value is None
        assert result["writer_match_ambiguous"]
        if case in (
            "partial_sleep",
            "short_track",
            "skipped_sleep",
            "handover",
            "missed_start",
            "missed_week",
        ):
            assert result["habits"]["sleep_hours"] is None
            assert result["habits"]["resting_heart_rate"] == 64
        if case in ("partial_rate", "partial_cardio", "skipped_rate"):
            assert result["habits"]["resting_heart_rate"] is None
            assert result["habits"]["cardio_minutes"] is None
        if case == "sleep_change":
            assert result["habits"]["resting_heart_rate"] == 65.5
        if case in ("same_night", "rest_days", "alternate_rest"):
            assert result["habits"]["cardio_minutes"] is None
    else:
        assert value is not None
        assert result["used_source_names"]
        assert not result["writer_match_ambiguous"]
        assert result["days"]["sleep_hours"] == 90
        assert result["days"]["resting_heart_rate"] == 90
        expected = 65.5 if case in ("alternate", "replacement") else 64
        if case == "corrected":
            expected += 2 / 90
        assert result["habits"]["resting_heart_rate"] == pytest.approx(expected)


def test_saved_zone_belongs_to_the_selected_person():
    (owner, keys), (peer, other) = asyncio.run(_participants())

    async def save_zone():
        connection = await asyncpg.connect(DATABASE_URL)
        try:
            await connection.execute(
                "INSERT INTO observatory_settings (owner_id, time_zone, day_boundary_minutes) "
                "VALUES ($1, 'Europe/Istanbul', 0), ($2, 'Europe/London', 0)",
                owner,
                peer,
            )
        finally:
            await connection.close()

    asyncio.run(save_zone())
    with httpx.Client(base_url=BASE_URL, timeout=30) as client:
        for who, zone in [(keys, "Europe/Istanbul"), (other, "Europe/London")]:
            headers = {"X-API-Key": who["read"]}
            response = client.get("/api/v2/health-age/time-zone", headers=headers)
            assert response.headers["Cache-Control"] == "private, no-store"
            assert response.json() == {"time_zone": zone}
            assert (
                client.post("/api/v2/health-age", headers=headers, json={"age": 42}).json()[
                    "time_zone"
                ]
                == zone
            )
        assert (
            client.get(
                "/api/v2/health-age/time-zone",
                headers={"X-API-Key": keys["read"]},
                params={"owner": str(peer)},
            ).status_code
            == 403
        )
