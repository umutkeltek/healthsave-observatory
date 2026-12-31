"""Which saved hours are counted again after a deletion on an Android phone.

Only the hours of a name that has one row in ``devices``. A name in two spellings, a
server without such a deletion and a server with two people read what they read before.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

from contracts._base import DEFAULT_OWNER_ID
from normalization import identity
from storage.timescale import analysis

START = datetime(2026, 10, 1, tzinfo=UTC)
END = datetime(2026, 11, 1, tzinfo=UTC)


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows

    def all(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class _Session:
    def __init__(self, *, deleted: bool, devices=(), replaced: bool = False, alone: bool = True):
        self.state = SimpleNamespace(replaced=replaced, deleted=deleted)
        self.devices = list(devices)
        self.alone = alone
        self.calls: list[tuple[str, dict]] = []

    async def execute(self, statement, params=None):
        sql = " ".join(str(statement).split())
        self.calls.append((sql, params or {}))
        if "AS single_owner" in sql:
            return _Result([SimpleNamespace(single_owner=self.alone)])
        if "AS deleted" in sql:
            return _Result([self.state])
        if sql.startswith("SELECT id, device_type FROM devices"):
            return _Result(self.devices)
        return _Result([SimpleNamespace(bucket=START, value=61.0)])


def _asked(session: _Session, words: str) -> bool:
    return any(words in sql for sql, _ in session.calls)


async def test_without_an_accepted_deletion_the_saved_hours_are_read_as_before() -> None:
    session = _Session(deleted=False, devices=[(1, "Pixel 9")])
    assert await analysis.fetch_hr_observations(session, START, END) == [(START, 61.0)]
    sql, params = session.calls[-1]
    assert "FROM hr_hourly WHERE bucket >= :start" in sql
    assert params == {"start": START, "end": END, "owner_id": str(DEFAULT_OWNER_ID)}
    assert not _asked(session, "FROM devices")
    assert not _asked(session, "plan_cache_mode")


async def test_only_a_name_with_one_device_row_is_counted_again() -> None:
    session = _Session(
        deleted=True,
        devices=[(1, "PIXEL 9"), (2, "Pixel 9"), (3, " pixel  9"), (4, "Galaxy Watch7"), (5, "W")],
    )
    hours, needs = await analysis._hours_of(session, DEFAULT_OWNER_ID, START, END)
    assert hours == analysis._with_late_hours(analysis._HOURS_WITHOUT_DELETED)
    assert session.calls[-1][0] == "SET LOCAL plan_cache_mode = force_custom_plan"
    watch, other = (
        str(identity.resolve_apple_origin(DEFAULT_OWNER_ID, name).stream_id)
        for name in ("Galaxy Watch7", "W")
    )
    assert json.loads(needs["devices"]) == [
        {"stream_id": watch, "device_id": 4},
        {"stream_id": other, "device_id": 5},
    ]
    assert needs["owner_id"] == str(DEFAULT_OWNER_ID)


async def test_a_name_in_two_spellings_reads_the_saved_hours_as_before() -> None:
    session = _Session(deleted=True, devices=[(1, "WHOOP"), (2, "Whoop")])
    assert await analysis.fetch_heart_rate_daily_from_hourly(session, START, END)
    sql, params = session.calls[-1]
    assert "FROM hr_hourly WHERE bucket >= :start" in sql
    assert "phone_deleted_records" not in sql
    assert set(params) == {"start", "end", "time_zone", "day_boundary_minutes", "owner_id"}
    assert not _asked(session, "plan_cache_mode")


async def test_replaced_readings_and_two_people_keep_their_own_way() -> None:
    session = _Session(deleted=True, replaced=True, devices=[(1, "Pixel 9")])
    hours, needs = await analysis._hours_of(session, DEFAULT_OWNER_ID, START, END)
    assert hours == analysis._HOURS_WITHOUT_REPLACED
    assert needs == {"owner_id": str(DEFAULT_OWNER_ID)}
    assert not _asked(session, "FROM devices")
    assert not _asked(session, "plan_cache_mode")

    session = _Session(deleted=True, alone=False, devices=[(1, "Pixel 9")])
    assert await analysis._hours_of(session, DEFAULT_OWNER_ID, START, END) == (None, {})
    assert not _asked(session, "AS deleted")
