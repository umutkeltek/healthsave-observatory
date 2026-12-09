"""End-to-end: a year of dense readings -> live stack -> ``/api/v2/metrics/{id}/daily``.

The raw series route returns at most the newest 5000 rows, so a chart over a
long range of a dense metric showed only its last weeks (about 30 days on the
web page). The daily route answers one
bucket per day and per device stream for the whole range. This proves its SQL
against TimescaleDB: every day of the year comes back, two devices stay two
series, and a metric that sums per day stays a sum while a phone's day total
stays the day total it was sent as.

Uses 2017 and its own device names so it cannot collide with other e2e data.
Every reading sits between 06:00 and 20:00 UTC, so each lands on the same
calendar day for any owner time zone from UTC-6 to UTC+3.
Skipped unless ``E2E_BASE_URL`` is set (``make e2e``).
"""

from __future__ import annotations

import os
from datetime import date, timedelta

import httpx
import pytest

BASE_URL = os.getenv("E2E_BASE_URL")
API_KEY = os.getenv("E2E_API_KEY", "")
YEAR = 2017
WATCH = "Daily E2E Watch"
RING = "Daily E2E Ring"
WATCH_READINGS_PER_DAY = 15
RING_READINGS_PER_DAY = 2

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not BASE_URL, reason="set E2E_BASE_URL to run e2e (see `make e2e`)"),
]


def _headers() -> dict[str, str]:
    return {"X-API-Key": API_KEY} if API_KEY else {}


def _year_days() -> list[date]:
    start = date(YEAR, 1, 1)
    return [start + timedelta(days=i) for i in range(365)]


def _post(client: httpx.Client, metric: str, samples: list[dict]) -> None:
    chunks = [samples[i : i + 400] for i in range(0, len(samples), 400)]
    for index, chunk in enumerate(chunks):
        body = {
            "metric": metric,
            "batch_index": index,
            "total_batches": len(chunks),
            "samples": chunk,
        }
        response = client.post("/api/apple/batch", json=body, headers=_headers())
        assert response.status_code in (200, 201, 202), response.text[:300]


def _heart_rate_samples() -> list[dict]:
    samples = []
    for i, day in enumerate(_year_days()):
        for n in range(WATCH_READINGS_PER_DAY):
            samples.append(
                {
                    "date": f"{day.isoformat()}T{6 + n:02d}:00:00.000Z",
                    "qty": 60 + (i % 5) + n,
                    "source": WATCH,
                }
            )
        for n in range(RING_READINGS_PER_DAY):
            samples.append(
                {
                    "date": f"{day.isoformat()}T{12 + n:02d}:30:00.000Z",
                    "qty": 50 + n * 2,
                    "source": RING,
                }
            )
    return samples


def _stream_ids(client: httpx.Client) -> dict[str, str]:
    response = client.get("/api/v2/streams", headers=_headers())
    assert response.status_code == 200, response.text[:300]
    return {s["device_label"]: s["id"] for s in response.json()["streams"] if s["device_label"]}


def test_a_range_over_the_row_limit_returns_every_day_per_device() -> None:
    samples = _heart_rate_samples()
    assert len(samples) > 5000
    with httpx.Client(base_url=BASE_URL, timeout=120) as client:
        assert client.get("/ready").json().get("database") == "ok"
        _post(client, "heart_rate", samples)
        streams = _stream_ids(client)

        response = client.get(
            "/api/v2/metrics/vital.heart_rate/daily", params={"range": "all"}, headers=_headers()
        )
        assert response.status_code == 200, response.text[:500]
        body = response.json()

    assert body["view"] == "daily"
    assert body["row_limit"] == 5000
    assert body["reading_count"] >= len(samples)

    year = {d.isoformat() for d in _year_days()}
    watch = [b for b in body["buckets"] if b["stream_id"] == streams[WATCH] and b["day"] in year]
    ring = [b for b in body["buckets"] if b["stream_id"] == streams[RING] and b["day"] in year]
    assert {b["day"] for b in watch} == year
    assert {b["day"] for b in ring} == year

    first_watch = next(b for b in watch if b["day"] == f"{YEAR}-01-01")
    assert first_watch["count"] == WATCH_READINGS_PER_DAY
    assert first_watch["rollup"] == "mean"
    expected_mean = sum(60 + n for n in range(WATCH_READINGS_PER_DAY)) / WATCH_READINGS_PER_DAY
    assert first_watch["value"] == pytest.approx(expected_mean)
    assert (first_watch["min"], first_watch["max"]) == (60, 60 + WATCH_READINGS_PER_DAY - 1)

    first_ring = next(b for b in ring if b["day"] == f"{YEAR}-01-01")
    assert first_ring["count"] == RING_READINGS_PER_DAY
    assert first_ring["value"] == pytest.approx(51.0)

    days = [b["day"] for b in body["buckets"]]
    assert days == sorted(days)


def test_a_sum_metric_stays_a_sum_and_a_day_total_stays_the_day_total() -> None:
    day = f"{YEAR}-03-01"
    components = [
        {"date": f"{day}T{8 + n:02d}:00:00.000Z", "qty": 100, "source": WATCH} for n in range(10)
    ]
    day_total = [{"date": f"{day}T00:00:00.000Z", "qty": 8000, "source": "HealthKit Statistics"}]
    with httpx.Client(base_url=BASE_URL, timeout=60) as client:
        _post(client, "step_count", components)
        _post(client, "step_count", day_total)
        streams = _stream_ids(client)

        response = client.get(
            "/api/v2/metrics/activity.steps/daily", params={"range": "all"}, headers=_headers()
        )
        assert response.status_code == 200, response.text[:500]
        buckets = [b for b in response.json()["buckets"] if b["day"] == day]

    watch = [b for b in buckets if b["stream_id"] == streams[WATCH]]
    assert len(watch) == 1
    assert watch[0]["aggregation_scope"] == "interval_component"
    assert watch[0]["rollup"] == "sum"
    assert watch[0]["value"] == pytest.approx(1000.0)

    totals = [b for b in buckets if b["aggregation_scope"] == "owner_all_source_day_total"]
    assert len(totals) == 1
    assert totals[0]["rollup"] == "day_total"
    assert totals[0]["value"] == pytest.approx(8000.0)
