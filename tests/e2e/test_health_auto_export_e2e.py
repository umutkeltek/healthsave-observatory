"""One request of the app Health Auto Export, read back everywhere it shows.

The example body goes in over HTTP with a person's own key. The same numbers
must come out of the read API, the AI tools and the Home Assistant bridge.

Skipped unless ``E2E_BASE_URL`` and ``E2E_DATABASE_URL`` are set (``make e2e``).
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import httpx
import pytest

from tests.e2e.test_mcp_e2e import _ask, _mint

BASE_URL = os.getenv("E2E_BASE_URL")
DATABASE_URL = os.getenv("E2E_DATABASE_URL")
EXAMPLE = Path(__file__).resolve().parents[1] / "fixtures" / "health_auto_export" / "days.json"

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        not BASE_URL or not DATABASE_URL,
        reason="set E2E_BASE_URL + E2E_DATABASE_URL to run e2e (see `make e2e`)",
    ),
]


def _example(today: date) -> dict:
    """The example's 2 to 4 November, moved so that the 4th is today.

    Its night ends on the 3rd. Once today's morning has come, the night moves to
    last night: Home Assistant shows a night for 36 hours only, so an older one
    would be gone in the afternoon.
    """
    body = EXAMPLE.read_text()
    for back in range(3):
        old = date(2026, 11, 4) - timedelta(days=back)
        body = body.replace(old.isoformat(), f"<{back}>")
    for back in range(3):
        body = body.replace(f"<{back}>", (today - timedelta(days=back)).isoformat())
    example = json.loads(body)
    [night] = next(m["data"] for m in example["data"]["metrics"] if m["name"] == "sleep_analysis")
    later = {
        name: datetime.strptime(value, "%Y-%m-%d %H:%M:%S %z") + timedelta(days=1)
        for name, value in night.items()
        if name in ("date", "inBedStart", "inBedEnd", "sleepStart", "sleepEnd")
    }
    if later["sleepEnd"] <= datetime.now(UTC):
        night.update({name: f"{at:%Y-%m-%d %H:%M:%S %z}" for name, at in later.items()})
    return example


async def _snapshot(owner: uuid.UUID):
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from storage.timescale.homeassistant import TimescaleHealthSnapshotRepository

    engine = create_async_engine(DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://", 1))
    try:
        async with AsyncSession(engine) as session:
            return await TimescaleHealthSnapshotRepository(owner).fetch_snapshot(session)
    finally:
        await engine.dispose()


def test_the_same_numbers_come_out_everywhere():
    owner = uuid.uuid4()
    ingest = asyncio.run(_mint(f"e2e-hae-{owner.hex[:8]}", "ingest", owner))
    read = asyncio.run(_mint(f"e2e-hae-{owner.hex[:8]}", "read", owner))
    today = datetime.now(UTC).date()
    yesterday = today - timedelta(days=1)
    body = _example(today)

    with httpx.Client(base_url=BASE_URL, timeout=30) as client:
        address = "/api/v2/ingest/health-auto-export"
        assert client.post(address, json=body, headers={"x-api-key": read}).status_code in (
            401,
            403,
        )
        for _ in range(2):
            response = client.post(address, json=body, headers={"x-api-key": ingest})
            assert response.status_code == 200, response.text
            answer = response.json()
            assert answer["received"] == 13
            assert "example_unknown_metric" in {item["name"] for item in answer["left_out"]}

        def by_day(metric: str) -> dict[str, float]:
            page = client.get(
                f"/api/v2/metrics/{metric}/series",
                params={"range": "30d"},
                headers={"x-api-key": read},
            ).json()
            points = []
            for point in page["points"]:
                on_the_phone = datetime.fromisoformat(point["t"]) + timedelta(hours=3)
                points.append((on_the_phone.date().isoformat(), point["value"]))
            assert len(dict(points)) == len(points), points
            return dict(points)

        def value(metric: str) -> float:
            return by_day(metric)[yesterday.isoformat()]

        assert by_day("activity.steps") == {
            yesterday.isoformat(): 9120,
            today.isoformat(): 3480,
        }
        assert value("activity.active_energy") == pytest.approx(500, abs=0.01)
        assert value("activity.distance_walking_running") == pytest.approx(6437.376)
        assert value("vital.heart_rate") == 68
        assert value("vital.resting_heart_rate") == 55
        assert value("vital.blood_oxygen") == 96.5
        assert value("body.weight") == pytest.approx(72.575, abs=0.001)

        devices = client.get("/api/v2/devices", headers={"x-api-key": read}).json()["devices"]
        assert [device["device_label"] for device in devices] == ["Health Auto Export"]

    _, _, (sleep, activity, sessions) = asyncio.run(
        _ask(
            read,
            [
                ("sleep_summary", {"period": "last_7_nights"}),
                ("activity_summary", {"period": "last_7_days"}),
                ("workouts", {"period": "last_7_days"}),
            ],
        )
    )
    assert sleep["summary"]["nights"] == 1
    assert sleep["summary"]["asleep_h"]["median"] == 7.0
    steps = activity["totals"]["steps"]
    assert (steps["total"], steps["today_so_far"]) == (9120, 3480)
    [run] = sessions["workouts"]
    assert (run["duration_min"], run["distance_km"], run["active_energy_kcal"]) == (45.0, 7.2, 410)
    assert (run["avg_heart_rate_bpm"], run["max_heart_rate_bpm"]) == (142, 176)
    assert run["source"] == "Health Auto Export"

    home = asyncio.run(_snapshot(owner))
    assert home.steps_today == 3480
    # The night ended at 03:30 UTC yesterday, and a night is shown for 36 hours.
    woke = datetime.combine(yesterday, time(3, 30), UTC)
    is_shown = home.collected_at - woke < timedelta(hours=36)
    assert home.last_sleep_hours == (7.0 if is_shown else None)
    assert home.resting_heart_rate == 55
    assert home.active_calories == 500
    age = datetime.now(UTC) - home.steps_today_synced_at
    assert timedelta(0) <= age < timedelta(minutes=5)
    steps_state = home.metric_readiness["step_count"]
    assert (steps_state.ready, steps_state.status) == (True, "ready")


def test_both_apps_sending_at_the_same_moment_count_a_day_once():
    owner = uuid.uuid4()
    ingest = asyncio.run(_mint(f"e2e-hae-{owner.hex[:8]}", "ingest", owner))
    read = asyncio.run(_mint(f"e2e-hae-{owner.hex[:8]}", "read", owner))
    first = datetime.now(UTC).date() - timedelta(days=12)
    days = [(first + timedelta(days=n)).isoformat() for n in range(10)]

    def other_app(day: str) -> dict:
        row = {"date": f"{day} 00:00:00 +0000", "qty": 7000, "source": "Example Watch"}
        return {"data": {"metrics": [{"name": "step_count", "units": "count", "data": [row]}]}}

    def healthsave(day: str) -> dict:
        row = {"date": day, "qty": 8000, "source": "Example Watch", "aggregation": "day_total"}
        return {"metric": "step_count", "batch_index": 0, "total_batches": 1, "samples": [row]}

    with httpx.Client(base_url=BASE_URL, timeout=60) as client, ThreadPoolExecutor(4) as pool:
        sends = [
            pool.submit(client.post, path, json=body(day), headers={"x-api-key": ingest})
            for day in days
            for path, body in (
                ("/api/v2/ingest/health-auto-export", other_app),
                ("/api/apple/batch", healthsave),
            )
        ]
        answers = [send.result() for send in sends]
        assert {answer.status_code for answer in answers} == {200}, [a.text for a in answers]
        page = client.get(
            "/api/v2/metrics/activity.steps/series",
            params={"range": "30d"},
            headers={"x-api-key": read},
        ).json()
    assert [point["value"] for point in page["points"]] == [8000] * len(days)


def test_a_body_nested_without_end_is_refused_not_a_crash():
    owner = uuid.uuid4()
    ingest = asyncio.run(_mint(f"e2e-hae-{owner.hex[:8]}", "ingest", owner))
    response = httpx.post(
        f"{BASE_URL}/api/v2/ingest/health-auto-export",
        content='{"data": ' + "[" * 200_000 + "]" * 200_000 + "}",
        headers={"x-api-key": ingest, "content-type": "application/json"},
        timeout=60,
    )
    assert (response.status_code, response.json()) == (400, {"detail": "invalid JSON body"})
