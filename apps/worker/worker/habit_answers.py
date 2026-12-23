"""Give a habit test its answer when its 32 days are over."""

from __future__ import annotations

import asyncio
import logging

from analysis.habit_tests import finish_if_due

log = logging.getLogger("healthsave.worker.habit_answers")

LOOK_EVERY_SECONDS = 600


async def answer_finished_tests(session_factory, *, every: float = LOOK_EVERY_SECONDS) -> None:
    """Look again and again whether the running test is over.

    A plain task like the one that follows the saved zone: it must also work
    where every analysis job is switched off.
    """
    while True:
        try:
            async with session_factory() as session:
                if await finish_if_due(session):
                    log.info("a habit test has its answer")
        except Exception:
            log.exception("could not finish the habit test; trying again in a few minutes")
        await asyncio.sleep(every)
