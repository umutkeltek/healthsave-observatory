"""A read that only fills a cache lets the uploads go first; a read someone waits for does not."""

import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from server import main
from server.api.swr import SwrCache
from sqlalchemy import text
from storage.timescale import history, measurements

SPANS = [
    (datetime(year, 1, 1, tzinfo=UTC), datetime(year, 6, 30, tzinfo=UTC)) for year in (2024, 2025)
]


class _Session:
    """Answers every read with no rows; a read of the search waits until it is let go."""

    def __init__(self, let_go: asyncio.Event | None = None) -> None:
        self.reads = 0
        self._let_go = let_go

    async def begin_nested(self):
        return AsyncMock()

    async def execute(self, statement, params=None):
        if params:
            self.reads += 1
            if self._let_go:
                await self._let_go.wait()
        return MagicMock(all=MagicMock(return_value=[]))


@pytest.fixture(autouse=True)
def short_times(monkeypatch):
    fresh = history.Searches()
    monkeypatch.setattr(history, "searches", fresh)
    monkeypatch.setattr(measurements, "searches", fresh)
    monkeypatch.setattr(history, "_QUIET_SECONDS", 0.05)


async def _read(session: _Session, *, background: bool) -> None:
    history.nobody_waits.set(background)
    async for _ in history.rows_by_span(session, text("SELECT 1"), {}, SPANS):
        pass


async def _search_and_read(*, background: bool):
    let_go = asyncio.Event()
    search = asyncio.create_task(
        history.parts_holding(_Session(let_go), "heart_rate", "true", {}, SPANS)
    )
    await asyncio.sleep(0)
    session = _Session()
    read = asyncio.create_task(_read(session, background=background))
    await asyncio.sleep(0.6)
    return let_go, search, session, read


async def test_a_background_read_waits_for_the_search_and_then_goes_on():
    let_go, search, session, read = await _search_and_read(background=True)
    assert session.reads == 0
    let_go.set()
    await asyncio.gather(search, read)
    assert session.reads == len(SPANS)


async def test_a_background_read_waits_for_the_deletion_of_an_amount():
    let_go = asyncio.Event()
    deletion = asyncio.create_task(
        measurements.delete_quantity_projections(
            _Session(let_go), owner_id=uuid4(), metric="step_count", uuids=[str(uuid4())]
        )
    )
    await asyncio.sleep(0)
    session = _Session()
    read = asyncio.create_task(_read(session, background=True))
    await asyncio.sleep(0.6)
    assert session.reads == 0
    let_go.set()
    await asyncio.gather(deletion, read)
    assert session.reads == len(SPANS)


async def test_a_read_someone_waits_for_does_not_step_aside():
    let_go, search, session, read = await _search_and_read(background=False)
    assert read.done() and session.reads == len(SPANS)
    let_go.set()
    await search


async def test_a_background_read_does_not_wait_for_ever(monkeypatch):
    monkeypatch.setattr(history, "_LONGEST_STEP_ASIDE_SECONDS", 0.5)
    let_go, search, session, read = await _search_and_read(background=True)
    await asyncio.wait_for(read, 5)
    assert session.reads == len(SPANS) and not search.done()
    let_go.set()
    await search


async def test_the_reads_at_the_start_and_the_refreshes_are_background_reads(monkeypatch):
    seen = []

    async def load():
        seen.append(history.nobody_waits.get())
        return len(seen)

    cache = SwrCache()
    monkeypatch.setattr(main, "v2_read_cache", cache)
    monkeypatch.setattr(main.v2_readiness, "_load_canonical_coverage", load)
    monkeypatch.setattr(main.v2_readiness, "_load_canonical_sources", load)
    await asyncio.create_task(main._warm_v2_read_cache())
    assert seen == [True, True]

    await cache.get("cold", load)
    assert seen[2:] == [False]
    cache._entries["cold"].fetched_at -= 3600
    await cache.get("cold", load)
    await asyncio.gather(*cache._background_tasks)
    assert seen[3:] == [True]
