"""The worker looks for due messages by itself, whatever else it runs."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from worker import messages


def test_ticks_stand_on_the_quarter_hour() -> None:
    assert messages.seconds_to_next_tick(datetime(2026, 12, 20, 17, 52, 30, tzinfo=UTC)) == 450
    assert messages.seconds_to_next_tick(datetime(2026, 12, 20, 18, 0, tzinfo=UTC)) == 900


async def test_a_look_that_fails_does_not_end_the_looking(monkeypatch) -> None:
    looks = []
    enough = asyncio.Event()

    async def look(sessions) -> None:
        looks.append(sessions)
        if len(looks) == 3:
            enough.set()
        raise RuntimeError("the database is starting")

    monkeypatch.setattr(messages, "run_due", look)
    monkeypatch.setattr(messages, "seconds_to_next_tick", lambda now: 0)
    task = asyncio.create_task(messages.send_messages("sessions"))
    await asyncio.wait_for(enough.wait(), 2)
    task.cancel()
    assert looks == ["sessions"] * 3
