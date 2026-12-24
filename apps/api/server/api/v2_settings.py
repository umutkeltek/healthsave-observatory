"""Person-local Observatory settings for reproducible calendar analysis."""

from __future__ import annotations

from typing import Annotated
from zoneinfo import available_timezones

from contracts._base import DEFAULT_OWNER_ID, V2Model
from contracts.analytical_time import (
    DEFAULT_DAY_BOUNDARY_MINUTES,
    DEFAULT_TIME_ZONE,
    MAX_DAY_BOUNDARY_MINUTES,
    AnalyticalTime,
)
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, StringConstraints, field_validator
from sqlalchemy.ext.asyncio import AsyncSession
from storage.timescale.observatory_settings import default_repository
from storage.timescale.phone_records import time_zone_changed

from .deps import get_session, verify_api_key
from .swr import v2_read_cache

router = APIRouter(prefix="/api/v2/settings", dependencies=[Depends(verify_api_key)])

TimeZoneName = Annotated[str, StringConstraints(min_length=1, max_length=100)]


class AnalyticalTimeView(V2Model):
    time_zone: str
    day_boundary_minutes: int
    day_boundary: str
    revision: int
    sleep_day_assignment: str = "wake_time"


class UpdateAnalyticalTimeRequest(V2Model):
    time_zone: TimeZoneName
    day_boundary_minutes: int = Field(ge=0, le=MAX_DAY_BOUNDARY_MINUTES)

    @field_validator("time_zone")
    @classmethod
    def validate_time_zone(cls, value: str) -> str:
        # Constructing AnalyticalTime is the canonical validation path. The
        # available-timezones check gives Pydantic a stable field-local error.
        if value not in available_timezones():
            raise ValueError("must be a known IANA time zone")
        AnalyticalTime(value, DEFAULT_DAY_BOUNDARY_MINUTES)
        return value


def _view(time_zone: str, day_boundary_minutes: int, revision: int) -> AnalyticalTimeView:
    config = AnalyticalTime(time_zone, day_boundary_minutes)
    return AnalyticalTimeView(
        time_zone=config.time_zone,
        day_boundary_minutes=config.day_boundary_minutes,
        day_boundary=config.boundary_label,
        revision=revision,
    )


@router.get("/analytical-time", response_model=AnalyticalTimeView)
async def get_analytical_time(
    session: AsyncSession = Depends(get_session, scope="function"),
) -> AnalyticalTimeView:
    settings = await default_repository.get(session)
    if settings is None:
        return _view(DEFAULT_TIME_ZONE, DEFAULT_DAY_BOUNDARY_MINUTES, 0)
    return _view(settings.time_zone, settings.day_boundary_minutes, settings.revision)


def _only_first(request: Request) -> bool:
    """Whether the caller wants to save only while nothing is saved yet."""
    return request.headers.get("if-none-match", "").strip() == "*"


@router.put("/analytical-time", response_model=AnalyticalTimeView)
async def update_analytical_time(
    body: UpdateAnalyticalTimeRequest,
    session: AsyncSession = Depends(get_session, scope="function"),
    only_first: Annotated[bool, Depends(_only_first)] = False,
) -> AnalyticalTimeView:
    save = default_repository.create if only_first else default_repository.update
    settings = await save(
        session,
        time_zone=body.time_zone,
        day_boundary_minutes=body.day_boundary_minutes,
    )
    if settings is None:
        raise HTTPException(status_code=412, detail="a time zone is already saved")
    await time_zone_changed(session, owner_id=DEFAULT_OWNER_ID)
    await session.commit()
    v2_read_cache.clear()
    return _view(settings.time_zone, settings.day_boundary_minutes, settings.revision)
