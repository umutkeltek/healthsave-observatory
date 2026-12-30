"""A reading deleted on an Android phone, in an hour that is saved already.

``hr_hourly`` is counted again only for the last three days. A deletion takes the row
out of ``heart_rate``, and an older saved hour keeps the reading. The trend and the check
for an unusual rate read those hours. These tests send whole uploads and deletions over
HTTP and then ask both readers.

All tests share one database and ``hr_hourly`` knows no person. Each test has its own
dates in 2017, and the readers are told that the person is alone.
"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from storage.timescale import analysis

from tests.e2e.test_android_deletions_e2e import _answer, _delete
from tests.e2e.test_android_numbers_e2e import (  # noqa: F401
    DATABASE_URL,
    _Person,
    _reading,
    person,
    pytestmark,
)


async def _alone(session, owner_id):
    return True


def _at(at: datetime, qty: float, record: str) -> dict:
    """A reading at a fraction of a second, as Health Connect gives them."""
    return {"date": at.isoformat().replace("+00:00", "Z"), "qty": qty, "provider_object_id": record}


class _Hours:
    """Both readers for one person and window, and the saved hours beside them."""

    def __init__(self, who: _Person, start: datetime, end: datetime) -> None:
        self.who, self.start, self.end = who, start, end
        self.engine = create_async_engine(
            DATABASE_URL.replace("postgresql:", "postgresql+asyncpg:")
        )

    async def save(self) -> list[tuple]:
        await self.who.rows(
            "CALL refresh_continuous_aggregate('hr_hourly', $1::timestamptz, $2::timestamptz)",
            self.start,
            self.end,
        )
        return await self.saved()

    async def saved(self) -> list[tuple]:
        return await self.who.rows(
            "SELECT * FROM hr_hourly WHERE bucket >= $1 AND bucket < $2 ORDER BY bucket, device_id",
            self.start,
            self.end,
        )

    async def read(self, who: _Person | None = None) -> tuple[list, list]:
        """The hours of the check, and the days of the trend with their number of readings."""
        owner = {"owner_id": (who or self.who).owner}
        async with AsyncSession(self.engine) as session:
            hours = await analysis.fetch_hr_observations(session, self.start, self.end, **owner)
            days = await analysis.fetch_heart_rate_daily_from_hourly(
                session, self.start, self.end, **owner
            )
        return sorted(hours), [(row.day, row.value, row.sample_count) for row in days]

    async def close(self) -> None:
        await self.engine.dispose()


async def test_deleted_reading_leaves_an_hour_that_is_saved(person: _Person, monkeypatch):  # noqa: F811
    monkeypatch.setattr(analysis, "_heart_rate_is_single_owner", _alone)
    hour = datetime(2017, 3, 8, 12, tzinfo=UTC)
    other = hour - timedelta(days=1)
    hours = _Hours(person, hour - timedelta(days=2), hour + timedelta(days=1))
    await person.android(
        "heart_rate",
        [
            _at(hour + timedelta(seconds=1, milliseconds=250), 60, "first"),
            _at(hour + timedelta(minutes=1, milliseconds=7), 144, "wrong"),
            _at(hour + timedelta(minutes=2, milliseconds=999), 62, "last"),
            _reading(other, 70, "other-a"),
            _reading(other + timedelta(minutes=5), 72, "other-b"),
        ],
    )
    saved = await hours.save()
    assert [row[2:] for row in saved] == [(71, 70, 72, 2), (89, 60, 144, 3)]
    try:
        assert await hours.read() == (
            [(other, 71.0), (hour, 89.0)],
            [(other.date(), 71.0, 2), (hour.date(), 89.0, 3)],
        )
        # The same message a second time, as after a lost answer.
        for _ in range(2):
            assert await _delete(person, "heart_rate", "wrong", only_from=other) == _answer(1)
            assert await hours.read() == (
                [(other, 71.0), (hour, 61.0)],
                [(other.date(), 71.0, 2), (hour.date(), 61.0, 2)],
            )
        # The hour's last readings go: the hour goes, the other one stays.
        assert await _delete(person, "heart_rate", "first", "last", only_from=other) == _answer(2)
        assert await hours.read() == ([(other, 71.0)], [(other.date(), 71.0, 2)])
        # And the person's last reading at all: the readers then ask the single readings.
        assert await _delete(person, "heart_rate", "other-a", "other-b", only_from=other) == (
            _answer(2)
        )
        assert await hours.read() == ([], [])
        async with AsyncSession(hours.engine) as session:
            assert not await analysis.fetch_heart_rate_daily_from_raw(
                session, hours.start, hours.end, owner_id=person.owner
            )
        assert await hours.saved() == saved
    finally:
        await hours.close()


async def test_hours_that_were_never_saved(person: _Person, monkeypatch):  # noqa: F811
    """An import of old readings. The job does not save them, and the readers must show all."""
    monkeypatch.setattr(analysis, "_heart_rate_is_single_owner", _alone)
    first, second, third = [datetime(2017, 7, 10 + n, 12, tzinfo=UTC) for n in range(3)]
    hours = _Hours(person, first - timedelta(days=1), third + timedelta(days=1))
    await person.android(
        "heart_rate",
        [
            _reading(first, 70, "one-a"),
            _reading(first + timedelta(minutes=5), 74, "one-b"),
            _reading(second, 60, "two-a"),
            _reading(second + timedelta(minutes=1), 144, "two-wrong"),
            _reading(third, 80, "three-a"),
            _reading(third + timedelta(minutes=1), 150, "three-wrong"),
        ],
    )
    try:
        assert await hours.saved() == []
        assert await hours.read() == ([(first, 72.0), (second, 102.0), (third, 115.0)], [])
        assert await _delete(person, "heart_rate", "two-wrong", only_from=first) == _answer(1)
        # Not one hour alone. No day either: the trend then counts the days from the readings.
        assert await hours.read() == ([(first, 72.0), (second, 60.0), (third, 115.0)], [])

        # Once one hour is saved the other two must still appear exactly once.
        await person.rows(
            "CALL refresh_continuous_aggregate('hr_hourly', $1::timestamptz, $2::timestamptz)",
            third,
            third + timedelta(hours=1),
        )
        saved = await hours.saved()
        assert [row[2:] for row in saved] == [(115, 80, 150, 2)]
        earlier = [(first, 72.0), (second, 60.0)]
        days = [(first.date(), 72.0, 2), (second.date(), 60.0, 1)]
        assert await hours.read() == (earlier + [(third, 115.0)], days + [(third.date(), 115.0, 2)])
        # A deletion in the saved hour is still counted.
        assert await _delete(person, "heart_rate", "three-wrong", only_from=first) == _answer(1)
        assert await hours.read() == (earlier + [(third, 80.0)], days + [(third.date(), 80.0, 1)])
        assert await hours.saved() == saved
    finally:
        await hours.close()


async def test_hour_whose_readings_left_by_age(person: _Person, monkeypatch):  # noqa: F811
    monkeypatch.setattr(analysis, "_heart_rate_is_single_owner", _alone)
    start = datetime(2017, 4, 3, tzinfo=UTC)
    part, mixed, gone, old = [start + timedelta(days=n, hours=12) for n in range(4)]
    hours = _Hours(person, start, start + timedelta(days=5))
    await person.android(
        "heart_rate",
        [
            _reading(part, 144, "group#0"),
            _reading(part + timedelta(minutes=1), 64, "keep"),
            _reading(mixed, 51, "earlier"),
            _reading(mixed + timedelta(minutes=1), 144, "group#1"),
            _reading(mixed + timedelta(minutes=2), 75, "later"),
            _reading(gone, 60, "gone-a"),
            _reading(gone + timedelta(minutes=1), 144, "gone-wrong"),
            _reading(gone + timedelta(minutes=2), 62, "gone-b"),
            _reading(old, 57, "history"),
        ],
    )
    saved = await hours.save()
    assert len(saved) == 4
    # An owner who keeps single readings for a time only. The saved hours stay.
    await person.rows(
        "DELETE FROM heart_rate WHERE owner_id = $1 AND (time = ANY($2::timestamptz[]) "
        "OR (time >= $3 AND time < $3 + interval '1 hour'))",
        person.owner,
        [mixed, old],
        gone,
    )
    left = [(part, 64, 1), (mixed, 63, 2), (gone, 61, 2), (old, 57, 1)]

    async def check(expected):
        assert await hours.read() == (
            [(at, float(bpm)) for at, bpm, _ in expected],
            [(at.date(), float(bpm), n) for at, bpm, n in expected],
        )
        assert await hours.saved() == saved

    try:
        assert await _delete(
            person, "heart_rate", "group", "gone-wrong", only_from=start
        ) == _answer(2)
        await check(left)
        await person.rows(
            "DELETE FROM heart_rate WHERE owner_id = $1 AND time = $2",
            person.owner,
            mixed + timedelta(minutes=2),
        )
        await check(left)

        # Sent again, the record counts again, and the deletion of before does not take it.
        await person.android("heart_rate", [_reading(part, 144, "group#0")])
        again = [(part, 104, 2), *left[1:]]
        await check(again)
        assert await _delete(person, "heart_rate", "group", only_from=start) == _answer(1)
        await check(again)
        # A new deletion does. Then the record comes at another minute of that hour.
        new = start + timedelta(hours=1)
        assert await _delete(person, "heart_rate", "group", only_from=new) == _answer(1)
        await check(left)
        await person.android("heart_rate", [_reading(part + timedelta(minutes=9), 100, "group#0")])
        await check([(part, 82, 2), *left[1:]])

        # Another installed app may not delete this record. Nothing may change then: a late
        # reading in an old hour is not in the saved hour, here as before.
        await person.android("heart_rate", [_reading(old + timedelta(minutes=1), 99, "late")])
        before = await hours.read()
        refused = await _delete(
            person, "heart_rate", "history", only_from=start, install=str(uuid4())
        )
        assert refused == _answer(0, 1)
        assert await hours.read() == before
        assert before[0][-1] == (old, 57.0)
        assert await hours.saved() == saved
    finally:
        await hours.close()


async def test_name_in_two_spellings_stays_as_saved(person: _Person, monkeypatch):  # noqa: F811
    """A known limit. The phone's numbers here are what the server showed before as well."""
    monkeypatch.setattr(analysis, "_heart_rate_is_single_owner", _alone)
    first, second, third = [datetime(2017, 5, 8 + n, 12, tzinfo=UTC) for n in range(3)]
    hours = _Hours(person, first - timedelta(days=1), third + timedelta(days=1))
    capitals = {"source": person.phone.upper()}
    watch = {"source": f"Watch {person.owner.hex[:8]}"}
    # The name in capitals is seen first and has the lower row.
    await person.android(
        "heart_rate",
        [
            {**_reading(first, 60, "a1"), **capitals},
            # Day 2: the wrong reading is under this older row.
            {**_reading(second, 60, "b1"), **capitals},
            {**_reading(second + timedelta(minutes=1), 144, "b2"), **capitals},
            {**_reading(second + timedelta(minutes=2), 62, "b3"), **capitals},
        ],
    )
    await person.android(
        "heart_rate",
        [
            # Day 1: the wrong reading is under the newer row. The deletion looks under the
            # older one, and the single reading stays stored.
            _reading(first + timedelta(minutes=1), 144, "a2"),
            _reading(first + timedelta(minutes=2), 62, "a3"),
            _reading(second + timedelta(minutes=3), 70, "b4"),
            _reading(second + timedelta(minutes=4), 72, "b5"),
        ],
    )
    # A watch with one row, in the phone's hour on day 2 and alone on day 3.
    await person.android(
        "heart_rate",
        [
            {**_reading(second, 100, "w1"), **watch},
            {**_reading(second + timedelta(minutes=1), 150, "w2"), **watch},
            {**_reading(second + timedelta(minutes=2), 110, "w3"), **watch},
            {**_reading(third, 100, "w4"), **watch},
            {**_reading(third + timedelta(minutes=1), 150, "w5"), **watch},
        ],
    )
    saved = await hours.save()
    try:
        before = await hours.read()
        assert before == (
            [(first, 60.0), (first, 103.0), (second, 71.0), (second, 89.0), (second, 120.0)]
            + [(third, 125.0)],
            [(first.date(), 81.5, 3), (second.date(), 280 / 3, 8), (third.date(), 125.0, 2)],
        )
        assert await _delete(
            person, "heart_rate", "a2", "b2", "w2", "w5", only_from=first - timedelta(days=1)
        ) == _answer(4)
        # The watch has one row: its hours are counted again. The phone's hours are as before.
        assert await hours.read() == (
            [(first, 60.0), (first, 103.0), (second, 71.0), (second, 89.0), (second, 105.0)]
            + [(third, 100.0)],
            [(first.date(), 81.5, 3), (second.date(), 265 / 3, 7), (third.date(), 100.0, 1)],
        )
        assert await hours.saved() == saved
    finally:
        await hours.close()


async def test_two_people_under_one_device_name(person: _Person, monkeypatch):  # noqa: F811
    hour = datetime(2017, 6, 7, 12, tzinfo=UTC)
    guest = _Person()
    guest.phone = person.phone
    await guest.add()
    await guest.rows(
        "INSERT INTO phone_uploads_noted (owner_id, noted_until) "
        "SELECT $1::uuid, COALESCE(max(id), 0) FROM raw_ingestion_log",
        guest.owner,
    )
    hours = _Hours(person, hour - timedelta(days=1), hour + timedelta(days=1))
    await person.android(
        "heart_rate",
        [
            _reading(hour, 60, "mine-a"),
            _reading(hour + timedelta(minutes=1), 144, "mine-wrong"),
            _reading(hour + timedelta(minutes=2), 62, "mine-b"),
        ],
    )
    await guest.android(
        "heart_rate",
        [
            _reading(hour + timedelta(minutes=1), 144, "theirs-a"),
            _reading(hour + timedelta(minutes=3), 100, "theirs-b"),
        ],
    )
    saved = await hours.save()
    assert [row[2:] for row in saved] == [(102, 60, 144, 5)]
    try:
        # With two people the readers take each person's own single readings, as before.
        assert await _delete(person, "heart_rate", "mine-wrong", only_from=hour) == _answer(1)
        assert (await hours.read())[0] == [(hour, 61.0)]
        assert (await hours.read(guest))[0] == [(hour, 122.0)]
        # A reader that takes the saved hours counts the hour again for the person who
        # deleted, from that person's readings only. The guest's own 144 at the same minute
        # is not theirs. The guest deleted nothing and gets the saved hour, as before.
        monkeypatch.setattr(analysis, "_heart_rate_is_single_owner", _alone)
        assert await hours.read() == ([(hour, 61.0)], [(hour.date(), 61.0, 2)])
        assert await hours.read(guest) == ([(hour, 102.0)], [(hour.date(), 102.0, 5)])
        assert await hours.saved() == saved
    finally:
        await hours.close()
        await guest.leave()


async def test_far_weeks_are_not_opened_for_each_changed_hour(person: _Person, monkeypatch):  # noqa: F811
    monkeypatch.setattr(analysis, "_heart_rate_is_single_owner", _alone)
    start = datetime(2017, 9, 4, 12, tzinfo=UTC)
    end = start + timedelta(hours=2)
    far = start - timedelta(weeks=20)
    samples = [_reading(far, 70, "far")]
    for n in range(2):
        at = start + timedelta(hours=n)
        samples += [
            _reading(at, 144, f"wrong{n}"),
            _reading(at + timedelta(minutes=1), 61, f"k{n}"),
        ]
    await person.android("heart_rate", samples)
    saver = _Hours(person, start, end)
    assert len(await saver.save()) == 2
    await saver.close()
    assert await _delete(person, "heart_rate", "wrong0", "wrong1", only_from=far) == _answer(2)
    weeks = {}
    for table, column in (("heart_rate", "time"), ("canonical_observations", "interval_start")):
        [(weeks[table],)] = await person.rows(
            f"SELECT relname FROM {table} t JOIN pg_class p ON t.tableoid = p.oid "  # noqa: S608
            f"WHERE t.owner_id = $1 AND t.{column} = $2",
            person.owner,
            far,
        )
    engine = create_async_engine(DATABASE_URL.replace("postgresql:", "postgresql+asyncpg:"))
    try:
        async with AsyncSession(engine) as session:
            hours, needs = await analysis._hours_of(session, person.owner, far, end)
            assert hours == analysis._with_late_hours(analysis._HOURS_WITHOUT_DELETED)
            # The plan is made for this window. One kept for any window reads a year of
            # the phone's records one by one.
            assert await session.scalar(text("SHOW plan_cache_mode")) == "force_custom_plan"
            # A long history is joined by hash. Ask for that plan on this small one too.
            await session.execute(text("SET LOCAL enable_nestloop = off"))
            await session.execute(text("SET LOCAL jit = off"))
            plan = await session.scalar(
                text(
                    f"EXPLAIN (ANALYZE, TIMING OFF, FORMAT JSON) SELECT * FROM {hours} "  # noqa: S608
                    "WHERE bucket >= :focus AND bucket < :end"
                ),
                {"start": far, "focus": start, "end": end} | needs,
            )
        async with AsyncSession(engine) as session:
            assert await session.scalar(text("SHOW plan_cache_mode")) == "auto"
        root = plan[0]["Plan"]
        assert root["Actual Rows"] == 2
        visits = {name: 0 for name in weeks.values()}
        pending = [root]
        while pending:
            node = pending.pop()
            if node.get("Relation Name") in visits:
                visits[node["Relation Name"]] += node["Actual Loops"]
            pending.extend(node.get("Plans", []))
        # The far week of the phone's records is read once, to find the changed hours.
        assert visits[weeks["heart_rate"]] == 0
        assert visits[weeks["canonical_observations"]] <= 1
    finally:
        await engine.dispose()


async def test_late_hours_beside_a_saved_device(person: _Person, monkeypatch):  # noqa: F811
    monkeypatch.setattr(analysis, "_heart_rate_is_single_owner", _alone)
    at = datetime(2017, 10, 3, 18, tzinfo=UTC)
    later = at + timedelta(hours=1)
    hours = _Hours(person, at - timedelta(minutes=30), later + timedelta(minutes=30))
    await person.android("heart_rate", [_reading(at, 60, "saved")])
    try:
        saved = await hours.save()
        assert len(saved) == 1
        await person.android(
            "heart_rate",
            [
                _reading(at + timedelta(minutes=1), 160, "same-device"),
                {**_reading(at, 80, "watch"), "source": f"Watch {person.owner}"},
                _reading(later, 61, "one"),
                _reading(later + timedelta(minutes=42), 62, "two"),
            ],
        )
        assert await hours.read() == (
            [(at, 60.0), (at, 80.0), (later, 62.0)],
            [(at.date(), 202 / 3, 4)],
        )
        async with AsyncSession(hours.engine) as session:
            days = await analysis.fetch_heart_rate_daily_from_hourly(
                session, hours.start, hours.end, owner_id=person.owner, time_zone="Asia/Kolkata"
            )
        assert [(r.day, r.value, r.sample_count) for r in days] == [
            (at.date(), 70.0, 2),
            (at.date() + timedelta(days=1), 62.0, 2),
        ]
        assert await hours.saved() == saved
    finally:
        await hours.close()


@pytest.mark.parametrize(("record", "day"), [("move", 6), ("new", 13)])
async def test_deleted_reading_returns_in_a_late_hour(person: _Person, monkeypatch, record, day):  # noqa: F811
    monkeypatch.setattr(analysis, "_heart_rate_is_single_owner", _alone)
    at = datetime(2017, 11, day, 12, tzinfo=UTC)
    later = at + timedelta(hours=2)
    hours = _Hours(person, at, later + timedelta(hours=1))
    await person.android(
        "heart_rate",
        [_reading(at, 62, "keep"), _reading(at + timedelta(minutes=1), 180, "move")],
    )
    try:
        saved = await hours.save()
        assert await _delete(person, "heart_rate", "move", only_from=at) == _answer(1)
        await person.android("heart_rate", [_reading(later, 91, record)])
        assert await hours.read() == (
            [(at, 62.0), (later, 91.0)],
            [(at.date(), 76.5, 2)],
        )
        assert await hours.saved() == saved
    finally:
        await hours.close()


async def test_late_baseline_and_trend(person: _Person, monkeypatch):  # noqa: F811
    monkeypatch.setattr(analysis, "_heart_rate_is_single_owner", _alone)
    end = datetime(2017, 2, 1, tzinfo=UTC)
    samples = [
        (end - timedelta(days=d) + timedelta(hours=h), 110 if d == 1 and h == 12 else 60 + d % 3)
        for d in range(31, 0, -1)
        for h in (9, 12)
    ]
    hours = _Hours(person, end - timedelta(days=31), end)
    try:
        await person.android(
            "heart_rate", [_reading(at, bpm, str(n)) for n, (at, bpm) in enumerate(samples)]
        )
        await person.rows(
            "CALL refresh_continuous_aggregate('hr_hourly', $1::timestamptz, $2::timestamptz)",
            end - timedelta(days=3),
            end,
        )
        saved = await hours.saved()
        assert len(saved) == 6
        points, days = await hours.read()
        assert points == samples
        assert days == [
            (a.date(), (first + second) / 2, 2)
            for (a, first), (_, second) in zip(samples[::2], samples[1::2], strict=True)
        ]
        assert await hours.saved() == saved
    finally:
        await hours.close()


async def test_late_reading_does_not_mix_with_a_former_owners_hour(person: _Person, monkeypatch):  # noqa: F811
    hour = datetime(2017, 12, 4, 12, tzinfo=UTC)
    guest = _Person()
    await guest.add()
    hours = _Hours(person, hour, hour + timedelta(hours=1))
    try:
        await guest.android("heart_rate", [_reading(hour, 121, "guest")])
        saved = await hours.save()
        await person.android("heart_rate", [_reading(hour, 62, "owner")])
        assert (await hours.read())[0] == [(hour, 62.0)]
        assert (await hours.read(guest))[0] == [(hour, 121.0)]
        assert await _delete(guest, "heart_rate", "guest", only_from=hour) == _answer(1)
        # Simulate the last other raw reading leaving this shared test database.
        monkeypatch.setattr(analysis, "_heart_rate_is_single_owner", _alone)
        points, days = await hours.read()
        assert len(points) == 1
        assert days == [(hour.date(), points[0][1], 1)]
        assert await hours.saved() == saved
    finally:
        await hours.close()
        await guest.leave()
