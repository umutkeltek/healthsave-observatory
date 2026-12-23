"""Keep the scheduled jobs on the clock the person saved in Settings."""

from __future__ import annotations

import asyncio
import logging
from zoneinfo import ZoneInfo

from storage.timescale.observatory_settings import default_repository

log = logging.getLogger("healthsave.worker.home_zone")

READ_EVERY_SECONDS = 300


async def saved_zone(session_factory) -> ZoneInfo | None:
    """The saved time zone, or None while nobody has saved one."""
    async with session_factory() as session:
        settings = await default_repository.get(session)
    return ZoneInfo(settings.time_zone) if settings else None


async def zone_at_start(session_factory) -> ZoneInfo | None:
    try:
        return await saved_zone(session_factory)
    except Exception:
        log.exception("could not read the saved time zone; trying again in a few minutes")
        return None


async def follow_saved_zone(scheduler, session_factory, *, every: float = READ_EVERY_SECONDS):
    """Read the setting again and again, and move the jobs when it changed.

    A plain task and not a scheduled job: the run ledger records every job, and
    reading a setting is not a run.
    """
    while True:
        await asyncio.sleep(every)
        try:
            scheduler.use_zone(await saved_zone(session_factory))
        except Exception:
            log.exception("could not read the saved time zone; keeping the present schedule")
