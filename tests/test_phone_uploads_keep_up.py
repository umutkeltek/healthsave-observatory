"""The list of uploads from Android stays close behind, whatever goes wrong for a moment."""

import asyncio
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from storage.timescale import history, phone_uploads

PEOPLE = [uuid4(), uuid4()]


class _Session:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def execute(self, *_):
        return MagicMock(scalars=MagicMock(return_value=iter(PEOPLE)))

    rollback = AsyncMock()


async def test_one_persons_failure_does_not_hold_the_others_back(monkeypatch):
    noted = []

    async def note(_, owner_id, patience):
        assert patience < history.LONGEST_STEP_ASIDE_SECONDS
        noted.append(owner_id)
        if owner_id == PEOPLE[0]:
            raise ValueError("an upload that cannot be read")

    monkeypatch.setattr(phone_uploads, "note_uploads", note)
    assert await phone_uploads.note_who_fell_behind(_Session) is False
    assert noted == PEOPLE


async def test_the_server_looks_again_after_a_failure(monkeypatch):
    looks = []

    async def look(_):
        looks.append(len(looks))
        if len(looks) == 1:
            raise ConnectionError("the database starts again")
        return True

    monkeypatch.setattr(phone_uploads, "note_who_fell_behind", look)
    monkeypatch.setattr(phone_uploads, "_LOOK_AGAIN_SECONDS", 0.01)
    monkeypatch.setattr(phone_uploads, "_AFTER_A_FAILURE_SECONDS", 0.01)
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(phone_uploads.keep_noting_uploads(None), timeout=0.3)
    assert len(looks) > 2


async def test_the_list_waits_for_an_upload_that_searches(monkeypatch):
    fresh = history.Searches()
    monkeypatch.setattr(history, "searches", fresh)
    monkeypatch.setattr(history, "_QUIET_SECONDS", 0.05)
    opened = MagicMock(side_effect=RuntimeError("opened"))
    fresh.__enter__()
    noting = asyncio.create_task(phone_uploads.note_uploads(opened, PEOPLE[0], 5.0))
    await asyncio.sleep(0.4)
    assert not opened.called
    fresh.__exit__()
    with pytest.raises(RuntimeError, match="opened"):
        await noting
