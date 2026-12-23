"""Look every quarter of an hour whether a message to the person is due."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

from notify.schedule import TICK
from notify.service import run_due

log = logging.getLogger("healthsave.worker.messages")


def seconds_to_next_tick(now: datetime) -> float:
    """Ticks stand on the quarter hour, so a note for 18:00 goes at 18:00."""
    return TICK.total_seconds() - now.timestamp() % TICK.total_seconds()


async def send_messages(sessions) -> None:
    """A plain task and not a scheduled job: it runs with every analysis job
    switched off, and the run ledger keeps no row for each empty look."""
    while True:
        try:
            await run_due(sessions)
        except Exception:
            log.exception("could not look for messages that are due; trying again")
        await asyncio.sleep(seconds_to_next_tick(datetime.now(UTC)))
