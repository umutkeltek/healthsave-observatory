"""E2E: a percent chart in Grafana reads old and new rows on one scale."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

DATABASE_URL = os.getenv("E2E_DATABASE_URL")
ACTIVITY = Path(__file__).resolve().parents[2] / "deploy/grafana/dashboards/activity.json"

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not DATABASE_URL, reason="set E2E_DATABASE_URL to run e2e"),
]


async def test_walking_asymmetry_is_percent_for_fractions_and_for_percent_rows() -> None:
    panels = json.loads(ACTIVITY.read_text())["panels"]
    [panel] = [panel for panel in panels if panel["title"] == "Walking Asymmetry"]
    query = panel["targets"][0]["rawSql"]
    engine = create_async_engine(DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://", 1))
    async with engine.connect() as connection:
        outer = await connection.begin()
        device = await connection.scalar(
            text("INSERT INTO devices (device_type) VALUES ('percent-test') RETURNING id")
        )
        rows = [("2026-07-01", 0.12, ""), ("2026-07-02", 12.0, "%"), ("2026-07-03", 0.5, "%")]
        for day, value, unit in rows:
            await connection.execute(
                text(
                    "INSERT INTO quantity_samples (time, device_id, metric_name, value, unit) "
                    f"VALUES ('{day} 09:00+00', :device, 'walking_asymmetry', :value, :unit)"
                ),
                {"device": device, "value": value, "unit": unit},
            )
        query = query.replace("$__timeFilter(time)", "time >= '2026-07-01'")
        query = query.replace("$person", "00000000-0000-0000-0000-000000000001")
        shown = await connection.execute(text(query.replace("$device", str(device))))
        assert [float(row.asymmetry_pct) for row in shown] == [12.0, 12.0, 0.5]
        await outer.rollback()
    await engine.dispose()
