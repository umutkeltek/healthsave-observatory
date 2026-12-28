from dataclasses import asdict
from datetime import UTC, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from analysis.statistical.health_age import (
    HealthAgeSample,
    project_health_age,
    read_synced_health_age,
)
from contracts._base import V2Model
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field
from storage.timescale.health_age import apple_health_age_samples, cardio_sync_plan
from storage.timescale.observatory_settings import saved_analytical_time

from .access import ReadOwner
from .deps import get_session, verify_api_key

router = APIRouter(prefix="/api/v2", dependencies=[Depends(verify_api_key)])


class HealthAgeHabitsView(V2Model):
    resting_heart_rate: float | None
    steps: float | None
    sleep_hours: float | None
    cardio_minutes: float | None


class HealthAgeView(V2Model):
    health_age: float | None
    future_age: float | None
    habits: HealthAgeHabitsView
    days: dict[str, int]
    parts: dict[str, float]
    missing: list[str]
    used_source_names: bool
    writer_backfill_needed: bool
    writer_match_ambiguous: bool
    daily_totals_need_backfill: list[str]
    cardio_sync_coverage: Literal["included", "omitted", "unverified"]
    time_zone: str


class HealthAgeInputs(V2Model):
    age: int = Field(ge=18, le=110)
    steps: float | None = Field(default=None, ge=0, le=100_000)
    sleep_hours: float | None = Field(default=None, ge=0, le=24)
    cardio_minutes: float | None = Field(default=None, ge=0, le=10_080)
    time_zone: str | None = Field(default=None, min_length=1, max_length=100)


@router.get("/health-age/time-zone")
async def health_age_time_zone(
    owner: ReadOwner, response: Response, session=Depends(get_session, scope="function")
) -> dict[str, str]:
    response.headers["Cache-Control"] = "private, no-store"
    settings = await saved_analytical_time(session, owner_id=owner)
    return {"time_zone": settings.time_zone}


@router.post("/health-age", response_model=HealthAgeView)
async def health_age(
    owner: ReadOwner,
    inputs: HealthAgeInputs,
    response: Response,
    session=Depends(get_session, scope="function"),
) -> HealthAgeView:
    response.headers["Cache-Control"] = "private, no-store"
    time_zone = inputs.time_zone
    if time_zone is None:
        time_zone = (await saved_analytical_time(session, owner_id=owner)).time_zone
    try:
        zone = ZoneInfo(time_zone)
    except (ValueError, ZoneInfoNotFoundError) as error:
        raise HTTPException(status_code=422, detail="Use a known IANA time zone") from error
    now = datetime.now(UTC).astimezone(zone)
    end = datetime.combine(now.date(), time.min, zone)
    first = end - timedelta(days=90)
    rows = await apple_health_age_samples(
        session,
        owner_id=owner,
        start_at=first - timedelta(days=1),
        complete_start=first,
        complete_end=end,
        now=now,
    )
    plan = await cardio_sync_plan(session, owner)
    coverage: Literal["included", "omitted", "unverified"] = "unverified"
    if plan is not None:
        cardio_inputs = {"activity_summaries", "heart_rate", "workouts"}
        coverage = "included" if cardio_inputs.issubset(plan) else "omitted"
    # Without a sync plan, no exercise at all can mean that it was never sent: not 0 minutes.
    exercise_unknown = coverage == "unverified" and not any(
        row["metric"] == "activity.exercise_minutes" for row in rows
    )
    synced = read_synced_health_age(
        [HealthAgeSample(**row) for row in rows],
        now=now,
        age=inputs.age,
        cardio_omitted=coverage == "omitted" or exercise_unknown,
    )
    reading = synced.reading
    future_age = None
    if reading.score.health_age is not None and any(
        value is not None for value in (inputs.steps, inputs.sleep_hours, inputs.cardio_minutes)
    ):
        future_age = project_health_age(
            reading.habits,
            inputs.age,
            steps=inputs.steps,
            sleep_hours=inputs.sleep_hours,
            cardio_minutes=inputs.cardio_minutes,
        ).health_age

    return HealthAgeView(
        health_age=reading.score.health_age,
        future_age=future_age,
        habits=HealthAgeHabitsView(**asdict(reading.habits)),
        days=reading.days,
        parts=reading.score.parts,
        missing=list(reading.score.missing),
        used_source_names=synced.used_source_names,
        writer_backfill_needed=synced.writer_backfill_needed,
        writer_match_ambiguous=synced.writer_match_ambiguous,
        daily_totals_need_backfill=list(synced.daily_totals_need_backfill),
        cardio_sync_coverage=coverage,
        time_zone=zone.key,
    )
