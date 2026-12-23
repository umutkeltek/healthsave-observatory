"""A crontab line read on the clock at the person's home.

The two clock-change nights need care. APScheduler's own trigger runs a job in
the repeated hour twice and can lose a job at a midnight that does not exist.
Here a job with a fixed hour runs once on every day it is planned for: the
first time its hour comes, or, when that time is skipped, as much later as the
clock jumped.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, tzinfo

from apscheduler.triggers.base import BaseTrigger
from apscheduler.triggers.cron import CronTrigger
from tzlocal import get_localzone

# No zone's clock jumps by more than this, so a planned time this far back can
# still be waiting for its run.
_LARGEST_JUMP = timedelta(hours=2)


class HomeCron(BaseTrigger):
    """``cron`` in ``zone``; without a zone, on the server's own clock."""

    def __init__(self, cron: str, zone: tzinfo | None = None) -> None:
        self.cron = cron
        self.zone = zone or get_localzone()
        self._every_hour = cron.split()[1] in ("*", "*/1")
        self._elapsed = CronTrigger.from_crontab(cron, timezone=self.zone)
        # The same line on a clock that never changes: used to walk the wall
        # clock, its times are not UTC.
        self._wall = CronTrigger.from_crontab(cron, timezone=UTC)

    def get_next_fire_time(self, previous: datetime | None, now: datetime) -> datetime | None:
        if self._every_hour:
            return self._elapsed.get_next_fire_time(previous, now)
        after = (previous or now - timedelta(microseconds=1)).astimezone(UTC)
        wall = after.astimezone(self.zone).replace(tzinfo=UTC) - _LARGEST_JUMP
        while planned := self._wall.get_next_fire_time(None, wall):
            runs_at = planned.replace(tzinfo=self.zone, fold=0).astimezone(UTC)
            if runs_at > after:
                return runs_at.astimezone(self.zone)
            wall = planned + timedelta(seconds=1)
        return None

    def __str__(self) -> str:
        return f"cron[{self.cron}] in {self.zone}"
