"""Timescale persistence for Observatory person-local analytical settings."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from contracts._base import DEFAULT_OWNER_ID
from contracts.analytical_time import AnalyticalTime
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True, slots=True)
class ObservatorySettings:
    time_zone: str
    day_boundary_minutes: int
    revision: int
    created_at: datetime | None = None
    updated_at: datetime | None = None


def _settings(row: Any) -> ObservatorySettings:
    return ObservatorySettings(
        time_zone=row.time_zone,
        day_boundary_minutes=row.day_boundary_minutes,
        revision=row.revision,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class TimescaleObservatorySettingsRepository:
    async def get(
        self,
        session: AsyncSession,
        *,
        owner_id: UUID = DEFAULT_OWNER_ID,
    ) -> ObservatorySettings | None:
        result = await session.execute(
            text(
                """
                SELECT time_zone, day_boundary_minutes, revision, created_at, updated_at
                FROM observatory_settings
                WHERE owner_id = :owner_id
                """
            ),
            {"owner_id": str(owner_id)},
        )
        row = result.first()
        return None if row is None else _settings(row)

    async def create(
        self,
        session: AsyncSession,
        *,
        time_zone: str,
        day_boundary_minutes: int,
        owner_id: UUID = DEFAULT_OWNER_ID,
    ) -> ObservatorySettings | None:
        """Save the first setting; None when one is already saved."""
        result = await session.execute(
            text(
                """
                INSERT INTO observatory_settings (
                    owner_id, time_zone, day_boundary_minutes, revision
                ) VALUES (
                    :owner_id, :time_zone, :day_boundary_minutes, 1
                )
                ON CONFLICT (owner_id) DO NOTHING
                RETURNING time_zone, day_boundary_minutes, revision, created_at, updated_at
                """
            ),
            {
                "owner_id": str(owner_id),
                "time_zone": time_zone,
                "day_boundary_minutes": day_boundary_minutes,
            },
        )
        row = result.first()
        return None if row is None else _settings(row)

    async def update(
        self,
        session: AsyncSession,
        *,
        time_zone: str,
        day_boundary_minutes: int,
        owner_id: UUID = DEFAULT_OWNER_ID,
    ) -> ObservatorySettings:
        result = await session.execute(
            text(
                """
                INSERT INTO observatory_settings (
                    owner_id, time_zone, day_boundary_minutes, revision
                ) VALUES (
                    :owner_id, :time_zone, :day_boundary_minutes, 1
                )
                ON CONFLICT (owner_id) DO UPDATE
                SET time_zone = EXCLUDED.time_zone,
                    day_boundary_minutes = EXCLUDED.day_boundary_minutes,
                    revision = observatory_settings.revision + 1,
                    updated_at = NOW()
                RETURNING time_zone, day_boundary_minutes, revision, created_at, updated_at
                """
            ),
            {
                "owner_id": str(owner_id),
                "time_zone": time_zone,
                "day_boundary_minutes": day_boundary_minutes,
            },
        )
        return _settings(result.first())


default_repository = TimescaleObservatorySettingsRepository()


async def saved_analytical_time(
    session: AsyncSession,
    *,
    owner_id: UUID = DEFAULT_OWNER_ID,
) -> AnalyticalTime:
    """The person's own setting, else the primary person's, else the default."""
    for candidate in dict.fromkeys((owner_id, DEFAULT_OWNER_ID)):
        settings = await default_repository.get(session, owner_id=candidate)
        if settings is not None:
            return AnalyticalTime(settings.time_zone, settings.day_boundary_minutes)
    return AnalyticalTime()
