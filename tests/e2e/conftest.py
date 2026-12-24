"""Fixtures for the proofs of messages from the person's own server."""

from __future__ import annotations

import os
from uuid import uuid4

import pytest


@pytest.fixture
def own_key(monkeypatch):
    from auth import encryption, generate_key, keyring

    monkeypatch.setenv("HDH_TOKEN_ENC_KEY", generate_key())
    monkeypatch.delenv("HDH_KEYRING", raising=False)
    keyring._keyring_from_env.cache_clear()
    encryption._fernet_from_env.cache_clear()
    yield
    keyring._keyring_from_env.cache_clear()
    encryption._fernet_from_env.cache_clear()


@pytest.fixture
async def sessions(own_key):
    """Sessions on the test database, and a person who leaves nothing behind."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    url = os.environ["E2E_DATABASE_URL"].replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    factory.owner = uuid4()
    yield factory
    async with factory() as session:
        for table in (
            "message_log",
            "message_settings",
            "observatory_settings",
            "healthsave_sync_run_summaries",
            "analysis_findings",
        ):
            await session.execute(
                text(f"DELETE FROM {table} WHERE owner_id = :owner"), {"owner": str(factory.owner)}
            )
        await session.commit()
    await engine.dispose()


class Screens:
    """The shipped Grafana panels and Home Assistant values over rows made for one test.

    Temporary tables stand in front of the real ones, so a test sees its own
    rows only, and nothing stays behind.
    """

    TABLES = (
        "devices",
        "observatory_settings",
        "heart_rate",
        "hrv",
        "blood_oxygen",
        "body_temperature",
        "daily_activity",
        "sleep_sessions",
        "sleep_stages",
        "workouts",
        "quantity_samples",
        "recovery",
        "canonical_observations",
        "sources",
        "api_keys",
    )
    OWNER = "00000000-0000-0000-0000-000000000001"

    def __init__(self, session) -> None:
        self.session = session
        self.person = self.OWNER
        self._devices: dict[str, int] = {}

    async def _run(self, sql: str, **values):
        from sqlalchemy import text

        return await self.session.execute(text(sql), values)

    async def open(self) -> None:
        for table in self.TABLES:
            await self._run(f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING DEFAULTS)")

    async def save_zone(self, zone: str, boundary: int = 240) -> None:
        await self._run(
            "DELETE FROM observatory_settings WHERE owner_id = :person", person=self.person
        )
        await self.add("observatory_settings", time_zone=zone, day_boundary_minutes=boundary)

    async def add(self, table: str, **values) -> None:
        """One row, of the person that ``self.person`` names now."""
        if table != "devices":
            values.setdefault("owner_id", self.person)
        names = ", ".join(values)
        await self._run(
            f"INSERT INTO {table} ({names}) VALUES ({', '.join(':' + name for name in values)})",
            **values,
        )

    async def device(self, name: str = "Watch") -> int:
        if name not in self._devices:
            self._devices[name] = len(self._devices) + 1
            await self.add("devices", id=self._devices[name], device_type=name)
        return self._devices[name]

    async def night(self, start, hours: float, source: str = "Watch", **values) -> None:
        """One stored sleep; ``hours`` asleep, awake time comes on top."""
        from datetime import timedelta

        asleep = round(hours * 3_600_000)
        awake = values.setdefault("awake_ms", 0)
        await self.add(
            "sleep_sessions",
            device_id=await self.device(source),
            source_id=source,
            start_time=start,
            end_time=start + timedelta(milliseconds=asleep + awake),
            total_duration_ms=asleep,
            **values,
        )

    async def panel(
        self, dashboard: str, title: str, *, start=None, end=None, target: int = 0
    ) -> list[dict]:
        """What one panel shows for ``self.person``.

        ``dashboard`` is a file name under ``deploy/grafana``.
        """
        import json
        import re
        from datetime import UTC, datetime, timedelta
        from pathlib import Path

        root = Path(__file__).resolve().parents[2] / "deploy" / "grafana"
        [panel] = [
            panel
            for panel in json.loads((root / dashboard).read_text())["panels"]
            if panel["title"] == title
        ]
        end = end or datetime.now(UTC)
        first, last = (
            f"'{moment.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}'"
            for moment in (start or end - timedelta(days=30), end)
        )
        sql = panel["targets"][target]["rawSql"]
        sql = re.sub(
            r"\$__timeFilter\(([^)]*)\)",
            lambda column: f"{column[1]} BETWEEN {first} AND {last}",
            sql,
        )
        sql = re.sub(
            r"\$__timeGroupAlias\((\w+), *\$__interval\)",
            r"date_trunc('hour', \1) AS time",
            sql,
        )
        sql = sql.replace("$__timeFrom()", first).replace("$__timeTo()", last)
        sql = re.sub(r"IN \(\$(?:device|source)\)", "IS NOT NULL", sql)
        sql = sql.replace("$person", str(self.person))
        connection = await self.session.connection()
        shown = await connection.exec_driver_sql(sql)
        return [dict(row) for row in shown.mappings()]

    async def home_assistant(self):
        """The Home Assistant values: for the person, and for each source."""
        from storage.timescale.homeassistant import TimescaleHealthSnapshotRepository

        repository = TimescaleHealthSnapshotRepository()
        person = await repository.fetch_snapshot(self.session)
        sources = await repository.fetch_snapshots_by_source(self.session)
        return person, {source.source_id: source for source in sources}


@pytest.fixture
async def screens():
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    url = os.environ["E2E_DATABASE_URL"].replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = create_async_engine(url)
    async with AsyncSession(engine) as session:
        shown = Screens(session)
        await shown.open()
        yield shown
        await session.rollback()
    await engine.dispose()
