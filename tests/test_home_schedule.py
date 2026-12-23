"""Scheduled jobs run by the clock at the person's home."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from analysis.config import AnalysisConfig
from analysis.home_cron import HomeCron
from analysis.scheduler import AnalysisScheduler, still_needed
from worker import home_zone

LA = "America/Los_Angeles"
ISTANBUL = "Europe/Istanbul"
KOLKATA = "Asia/Kolkata"


def _runs(cron: str, zone: str, since: datetime, count: int) -> list[datetime]:
    trigger = HomeCron(cron, ZoneInfo(zone))
    runs, previous, now = [], None, since
    while len(runs) < count:
        previous = trigger.get_next_fire_time(previous, now)
        now = previous.astimezone(UTC) + timedelta(milliseconds=5)
        runs.append(previous)
    return runs


def _local(runs: list[datetime]) -> list[str]:
    return [run.strftime("%m-%d %H:%M%z") for run in runs]


@pytest.mark.parametrize(
    ("zone", "in_utc"),
    [(LA, "12-23 14:00"), (ISTANBUL, "12-23 03:00"), (KOLKATA, "12-23 00:30")],
)
def test_six_in_the_morning_is_six_at_home(zone: str, in_utc: str) -> None:
    [run] = _runs("0 6 * * *", zone, datetime(2026, 12, 22, 18, 40, tzinfo=UTC), 1)

    assert run.strftime("%H:%M") == "06:00"
    assert run.astimezone(UTC).strftime("%m-%d %H:%M") == in_utc


def test_an_hour_that_comes_twice_runs_the_job_once() -> None:
    before = datetime(2026, 10, 31, 12, tzinfo=UTC)

    assert _local(_runs("30 1 * * *", LA, before, 3)) == [
        "11-01 01:30-0700",
        "11-02 01:30-0800",
        "11-03 01:30-0800",
    ]


def test_a_worker_started_in_the_repeated_hour_does_not_run_the_job_again() -> None:
    second_pass = datetime(2026, 11, 1, 9, 10, tzinfo=UTC)

    assert _local(_runs("30 1 * * *", LA, second_pass, 1)) == ["11-02 01:30-0800"]


@pytest.mark.parametrize(
    ("zone", "cron", "before", "expected"),
    [
        (LA, "30 2 * * *", datetime(2026, 3, 7, 12, tzinfo=UTC), "03-08 03:30-0700"),
        ("America/Santiago", "0 0 * * *", datetime(2026, 9, 5, 12, tzinfo=UTC), "09-06 01:00-0300"),
    ],
)
def test_an_hour_that_never_comes_runs_the_job_right_after(
    zone: str, cron: str, before: datetime, expected: str
) -> None:
    first, second = _runs(cron, zone, before, 2)

    assert _local([first]) == [expected]
    assert second.date() - first.date() == timedelta(days=1)


@pytest.mark.parametrize(
    ("weekdays", "expected"),
    [
        ("1", "Mon"),
        ("0", "Sun"),
        ("7", "Sun"),
        ("1-5", "Mon Tue Wed Thu Fri"),
        ("0-6", "Mon Tue Wed Thu Fri Sat Sun"),
        ("5-7", "Fri Sat Sun"),
        ("*/2", "Tue Thu Sat Sun"),
        ("1,3", "Mon Wed"),
        ("mon-wed", "Mon Tue Wed"),
        ("SUN", "Sun"),
        ("*", "Mon Tue Wed Thu Fri Sat Sun"),
    ],
)
def test_a_weekday_number_means_what_crontab_says(weekdays: str, expected: str) -> None:
    monday = datetime(2026, 12, 21, tzinfo=UTC)
    week = _runs(f"0 8 * * {weekdays}", "UTC", monday, 7)

    in_first_week = [run for run in week if run < monday + timedelta(days=7)]
    assert " ".join(run.strftime("%a") for run in in_first_week) == expected


def test_a_job_every_half_hour_keeps_its_pace_on_both_clock_changes() -> None:
    for night in (datetime(2026, 3, 8, 6, tzinfo=UTC), datetime(2026, 11, 1, 6, tzinfo=UTC)):
        runs = _runs("*/30 * * * *", LA, night, 12)
        gaps = {b.astimezone(UTC) - a.astimezone(UTC) for a, b in zip(runs, runs[1:], strict=False)}
        assert gaps == {timedelta(minutes=30)}


def _scheduler(ran: list[str]) -> AnalysisScheduler:
    async def recovery(**_kwargs) -> None:
        ran.append("recovery")

    config = AnalysisConfig.model_validate(
        {"analysis": {"recovery": {"enabled": True, "cron": "0 6 * * *"}}}
    )
    return AnalysisScheduler(SimpleNamespace(run_recovery_check=recovery), config)


def _next_run(scheduler: AnalysisScheduler) -> datetime:
    return scheduler.scheduler.get_job("recovery_check").next_run_time


@pytest.mark.asyncio
async def test_jobs_start_in_the_saved_zone() -> None:
    scheduler = _scheduler([])
    scheduler.start(ZoneInfo(KOLKATA))
    try:
        assert _next_run(scheduler).astimezone(ZoneInfo(KOLKATA)).strftime("%H:%M") == "06:00"
    finally:
        scheduler.shutdown()


@pytest.mark.asyncio
async def test_a_changed_zone_moves_the_jobs_and_keeps_their_limits() -> None:
    scheduler = _scheduler([])
    scheduler.start(ZoneInfo("UTC"))
    try:
        scheduler.use_zone(ZoneInfo(ISTANBUL))
        job = scheduler.scheduler.get_job("recovery_check")

        after_next = job.trigger.get_next_fire_time(job.next_run_time, job.next_run_time)
        assert after_next.astimezone(ZoneInfo(ISTANBUL)).strftime("%H:%M") == "06:00"
        assert (job.max_instances, job.coalesce) == (1, True)
        assert job.kwargs == {"skip_if_busy": True}
    finally:
        scheduler.shutdown()


@pytest.mark.parametrize("zone", [LA, ISTANBUL, KOLKATA])
@pytest.mark.parametrize("hour", range(24))
def test_a_changed_zone_gives_every_day_at_home_exactly_one_run(zone: str, hour: int) -> None:
    changed = datetime(2026, 12, 23, hour, 30, tzinfo=UTC)
    old, new = HomeCron("0 6 * * *", ZoneInfo("UTC")), HomeCron("0 6 * * *", ZoneInfo(zone))

    runs = [old.get_next_fire_time(None, changed - timedelta(days=2 - day)) for day in range(2)]
    planned, moved = (trigger.get_next_fire_time(None, changed) for trigger in (old, new))
    if still_needed(planned, moved):
        runs.append(planned)
        moved = new.get_next_fire_time(planned, planned)
    runs += [moved, new.get_next_fire_time(moved, moved)]

    days = [run.astimezone(ZoneInfo(zone)).date() for run in runs]
    assert days == [days[0] + timedelta(days=count) for count in range(len(days))]


def test_a_weekly_job_does_not_run_twice_when_the_zone_changes() -> None:
    changed = datetime(2026, 12, 27, 20, tzinfo=UTC)
    old, new = (HomeCron("0 8 * * mon", ZoneInfo(zone)) for zone in ("UTC", LA))

    planned, moved = (trigger.get_next_fire_time(None, changed) for trigger in (old, new))

    assert not still_needed(planned, moved)


@pytest.mark.parametrize(
    ("now", "expected"),
    [("04:00", "12-23 06:00"), ("06:40", "12-23 14:00")],
    ids=["today's run is still due", "today's run is over"],
)
@pytest.mark.asyncio
async def test_the_next_run_after_a_change_is_the_one_the_day_still_needs(
    monkeypatch, now: str, expected: str
) -> None:
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None) -> datetime:
            return datetime.fromisoformat(f"2026-12-23T{now}+00:00").astimezone(tz)

    monkeypatch.setattr("apscheduler.schedulers.base.datetime", Clock)
    scheduler = _scheduler([])
    scheduler.start(ZoneInfo("UTC"))
    try:
        scheduler.use_zone(ZoneInfo(LA))
        assert _next_run(scheduler).astimezone(UTC).strftime("%m-%d %H:%M") == expected
    finally:
        scheduler.shutdown()


@pytest.mark.asyncio
async def test_the_worker_picks_up_a_changed_setting_without_a_restart(monkeypatch) -> None:
    saved = {"zone": None}

    async def read(_session_factory):
        if saved["zone"] == "broken":
            raise RuntimeError("the database is away for a moment")
        return ZoneInfo(saved["zone"]) if saved["zone"] else None

    monkeypatch.setattr(home_zone, "saved_zone", read)
    seen: list[ZoneInfo | None] = []
    follower = asyncio.create_task(
        home_zone.follow_saved_zone(SimpleNamespace(use_zone=seen.append), None, every=0)
    )
    try:
        for zone in ("broken", ISTANBUL):
            saved["zone"] = zone
            for _ in range(5):
                await asyncio.sleep(0)
        assert not follower.done()
        assert seen[-1] == ZoneInfo(ISTANBUL)
    finally:
        follower.cancel()


def test_a_changed_setting_is_read_well_within_the_hour() -> None:
    assert home_zone.READ_EVERY_SECONDS <= 600


class _Result:
    def __init__(self, row) -> None:
        self._row = row

    def first(self):
        return self._row


class _Session:
    def __init__(self, row) -> None:
        self.row = row

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc) -> bool:
        return False

    async def execute(self, *_args):
        return _Result(self.row)


@pytest.mark.asyncio
async def test_a_setting_nobody_saved_leaves_the_jobs_on_the_servers_clock() -> None:
    row = SimpleNamespace(
        time_zone="UTC", day_boundary_minutes=0, revision=1, created_at=None, updated_at=None
    )

    assert await home_zone.saved_zone(lambda: _Session(None)) is None
    assert await home_zone.saved_zone(lambda: _Session(row)) == ZoneInfo("UTC")
