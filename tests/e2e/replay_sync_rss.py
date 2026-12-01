"""Run inside a disposable Linux API container after its database is ready.

    docker compose exec -T api python - < tests/e2e/replay_sync_rss.py

Posts 30 synthetic days and checks the server's lifetime peak RSS, including
allocations between requests. The HTTP client runs in a separate process.
"""

import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.request import Request, urlopen
from uuid import UUID

LIMIT_BYTES = 250_000_000


def peak_rss() -> int:
    for line in Path("/proc/1/status").read_text().splitlines():
        if line.startswith("VmHWM:"):
            return int(line.split()[1]) * 1024
    raise RuntimeError("Linux process high-water mark is unavailable")


def post_day(day: int, run_id: str) -> int:
    start = datetime(2023, 1, 1, tzinfo=UTC) + timedelta(days=day)
    metrics = (
        ("heart_rate", "count/min", 72, 1000 + (day * 113) % 525),
        ("oxygen_saturation", "%", 98, 24 + day),
        ("walking_speed", "m/s", 1.3, 150 + day),
    )
    total = 0
    for family, (metric, unit, qty, count) in enumerate(metrics):
        samples = []
        for i in range(count):
            instant = (start + timedelta(seconds=i * 50)).isoformat()
            sample_id = UUID(int=(day + 1) << 48 | (family + 1) << 32 | i, version=4)
            samples.append(
                dict(
                    uuid=str(sample_id),
                    startDate=instant,
                    endDate=instant,
                    date=instant,
                    qty=qty,
                    unit=unit,
                    tzOffsetMinutes=0,
                    source="Synthetic Watch",
                )
            )
        body = json.dumps(
            dict(schema_version=2, metric=metric, batch_index=0, total_batches=1, samples=samples)
        ).encode()
        digest = hashlib.sha256(body).hexdigest()
        request = Request(
            "http://127.0.0.1:8000/api/v2/apple/batch",
            data=body,
            headers={
                "Content-Type": "application/json",
                "X-API-Key": os.getenv("API_KEY", ""),
                "Idempotency-Key": f"rss-{run_id}-{day}-{metric}",
                "X-HealthSave-Payload-Hash": f"sha256:{digest}",
            },
        )
        with urlopen(request, timeout=120) as response:
            receipt = json.load(response)
        assert receipt["status"] == "processed", (day, metric, receipt["status"])
        assert receipt["records_accepted"] == count and receipt["records_rejected"] == 0
        total += count
    return total


if __name__ == "__main__":
    run_id = os.urandom(8).hex()
    total = 0
    for day in range(30):
        total += post_day(day, run_id)
        peak = peak_rss()
        print(f"day {day + 1}: {total} accepted, API peak {peak / 1e6:.1f} MB", flush=True)
        assert peak < LIMIT_BYTES, f"day {day + 1}: API peak {peak} >= {LIMIT_BYTES} bytes"
