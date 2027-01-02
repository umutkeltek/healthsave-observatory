"""The answer of a habit test is told in exactly one weekly note.

Thirty-two days of effort end in one line. Whatever day and hour the answer
comes, whether the note is on time, late, refused, sent again after a restart or
missed for a week, that line must arrive once: never not at all, never twice.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from tests.e2e.test_message_week_e2e import (
    ISTANBUL,
    Post,
    _live_in,
    _set_up,
    _ticks,
    at,
    pytestmark,  # noqa: F401
)

SUNDAY = date(2026, 12, 20)
OVER = "Your test is over."
# Every hour of the two days around the note, one of each other day, and the
# minutes at which the note or the day of the test changes.
ENDS = [
    *((day, hour, 30) for day in (0, 1) for hour in range(24)),
    *((day, 12, 30) for day in range(2, 7)),
    *((0, 17, 59), (0, 18, 0), (0, 18, 1), (1, 3, 59), (1, 4, 0), (1, 17, 45), (1, 17, 46)),
]


@pytest.fixture(autouse=True)
async def no_tests_left(sessions):
    from contracts._base import DEFAULT_OWNER_ID

    yield
    async with sessions() as session:
        await _forget_tests(session)
        # The zone that _live_for_habits saves counts for everyone without one of their own.
        await session.execute(
            text("DELETE FROM observatory_settings WHERE owner_id = :o"),
            {"o": str(DEFAULT_OWNER_ID)},
        )
        await session.commit()


async def _forget_tests(session) -> None:
    for table in ("experiment_results", "habit_tests", "experiments"):
        await session.execute(text(f"DELETE FROM {table}"))


async def _start(sessions, *, answer_at: datetime) -> UUID:
    """A test with no data, so its answer comes at the first look on that day."""
    from analysis.habit_tests import WAIT_FOR_DATA_DAYS
    from analysis.statistical import habit_test as rule
    from storage.defaults import habit_test_repository

    answer_day = (answer_at - timedelta(hours=4)).date()
    async with sessions() as session:
        row = await habit_test_repository().start(
            session,
            habit="no coffee after 14:00",
            label_with="no coffee after 14:00",
            label_without="coffee when I like",
            outcome_metric_id="vital.resting_heart_rate",
            start_date=answer_day - timedelta(days=rule.TEST_DAYS + WAIT_FOR_DATA_DAYS),
            drawn_order=rule.DESIGN.orders[1234],
            block_days=rule.DESIGN.block_days,
            rule_version=rule.RULE_VERSION,
            could_find=2.5,
        )
        assert row is not None
        await session.execute(
            text("UPDATE habit_tests SET drawn_at = :at WHERE experiment_id = :id"),
            {"at": answer_at - timedelta(days=35), "id": str(row.experiment_id)},
        )
        await session.commit()
    return row.experiment_id


async def _answer(sessions, test: UUID, now: datetime) -> None:
    from analysis.habit_tests import finish_if_due

    async with sessions() as session:
        await _live_for_habits(session, now.tzinfo)
        assert await finish_if_due(session, now.astimezone(UTC))
        await session.execute(
            text("UPDATE habit_tests SET ended_at = :at WHERE experiment_id = :id"),
            {"at": now, "id": str(test)},
        )
        await session.commit()


async def _live_for_habits(session, zone: ZoneInfo) -> None:
    from storage.timescale.observatory_settings import default_repository

    await default_repository.update(session, time_zone=zone.key, day_boundary_minutes=240)


async def _look(sessions, post: Post, *moments: datetime) -> None:
    for moment in moments:
        await _ticks(sessions, post, moment, moment)


def _told(post: Post) -> list[datetime]:
    return [when for when, body in post.sent for _ in range(body.count(OVER))]


def _day(week: int, day: int, hour: int, minute: int, zone: ZoneInfo, first: date = SUNDAY):
    return datetime.combine(first + timedelta(days=7 * week + day), time(hour, minute), tzinfo=zone)


async def _weeks(sessions, *, ends, zone=ISTANBUL, first=SUNDAY, late=None) -> Post:
    """Five Sundays; the answer comes in the week after the second one."""
    answer_at = _day(0, *ends, zone, first)
    async with sessions() as session:
        await session.execute(
            text("DELETE FROM message_log WHERE owner_id = :o"), {"o": str(sessions.owner)}
        )
        await _forget_tests(session)
        await session.commit()
    test, post, answered = await _start(sessions, answer_at=answer_at), Post(), False
    for week in range(-1, 4):
        # A note goes out until a day after its hour.
        note = (1, *late) if week == 0 and late else (0, 18, 0)
        for moment in (_day(week, 0, 17, 45, zone, first), _day(week, *note, zone, first)):
            if not answered and answer_at <= moment:
                await _answer(sessions, test, answer_at)
                answered = True
            await _look(sessions, post, moment, moment + timedelta(minutes=1))
    assert len(post.sent) == 5
    return post


@pytest.mark.parametrize("late", [None, (8, 5), (17, 45)])
async def test_an_answer_at_any_hour_is_told_once(sessions, late) -> None:
    await _set_up(sessions, since=at(1, 9), habit_line=False)
    counted = {ends: len(_told(await _weeks(sessions, ends=ends, late=late))) for ends in ENDS}
    assert {ends: told for ends, told in counted.items() if told != 1} == {}


@pytest.mark.parametrize(
    ("zone", "first"),
    [
        ("UTC", SUNDAY),
        ("Asia/Tokyo", SUNDAY),
        ("America/Los_Angeles", SUNDAY),
        ("Europe/Berlin", date(2027, 3, 28)),
        ("Europe/Berlin", date(2027, 10, 31)),
        ("America/Los_Angeles", date(2027, 11, 7)),
    ],
)
async def test_the_same_in_other_zones_and_when_the_clocks_change(sessions, zone, first) -> None:
    await _set_up(sessions, since=at(1, 9), habit_line=False)
    await _live_in(sessions, zone)
    ends = [(0, 2, 30), (0, 17, 59), (0, 18, 0), (0, 19, 0), (1, 2, 30), (1, 7, 30), (3, 12, 0)]
    for late in (None, (8, 5)):
        counted = {
            end: len(
                _told(await _weeks(sessions, ends=end, zone=ZoneInfo(zone), first=first, late=late))
            )
            for end in ends
        }
        assert set(counted.values()) == {1}, (late, counted)


async def test_an_answer_an_hour_after_the_note_is_in_the_next_one(sessions) -> None:
    await _set_up(sessions, since=at(1, 9), habit_line=False)
    assert _told(await _weeks(sessions, ends=(0, 19, 0))) == [at(27, 18)]


async def test_a_week_without_a_note_does_not_lose_the_answer(sessions) -> None:
    await _set_up(sessions, since=at(1, 9))
    test, post = await _start(sessions, answer_at=at(15, 12)), Post()
    await _look(sessions, post, at(13, 18))
    await _answer(sessions, test, at(15, 12))
    # Off from before the note until more than a day after it.
    await _look(sessions, post, at(20, 17, 45), at(21, 18, 5), at(27, 18), at(27, 18, 15))
    assert _told(post) == [at(27, 18)]


async def test_a_note_the_service_refused_all_day_leaves_the_answer_to_the_next(sessions) -> None:
    await _set_up(sessions, since=at(1, 9))
    test, post = await _start(sessions, answer_at=at(15, 12)), Post(works=False)
    await _answer(sessions, test, at(15, 12))
    await _ticks(sessions, post, at(20, 18), at(21, 20))
    assert len(post.tries) == 5
    post.works = True
    await _ticks(sessions, post, at(27, 17), at(27, 20))
    await _ticks(sessions, post, at(31, 9), at(31, 9))
    assert _told(post) == [at(27, 18)]


async def test_a_new_test_does_not_hide_the_answer_of_the_last(sessions) -> None:
    await _set_up(sessions, since=at(1, 9))
    test, post = await _start(sessions, answer_at=at(15, 12)), Post()
    await _answer(sessions, test, at(15, 12))
    new = await _start(sessions, answer_at=at(15, 12) + timedelta(days=36))
    await _look(sessions, post, at(20, 18), at(27, 18))
    first, second = (body.split("\n") for _, body in post.sent)
    assert first[-2].startswith(OVER)
    assert first[-1].startswith("Your new test is running.")
    assert second[-1].startswith("Your test is running.")
    assert _told(post) == [at(20, 18)]
    assert new != test


async def test_another_day_or_zone_for_the_note_neither_loses_nor_repeats(sessions) -> None:
    from dataclasses import replace

    from storage.timescale.messages import default_repository

    await _set_up(sessions, since=at(1, 9))
    test, post = await _start(sessions, answer_at=at(14, 12)), Post()
    await _look(sessions, post, at(13, 18))
    await _answer(sessions, test, at(14, 12))
    async with sessions() as session:
        saved = await default_repository.get_settings(session, owner_id=sessions.owner)
        await default_repository.save_settings(
            session, replace(saved, note_weekday=4), now=at(14, 13)
        )
        await session.commit()
    await _look(sessions, post, at(18, 18))
    await _live_in(sessions, "Asia/Tokyo")
    await _ticks(sessions, post, at(25, 0), at(26, 0), timedelta(hours=1))
    assert len(post.sent) == 3
    assert _told(post) == [at(18, 18)]


async def test_an_answer_saved_while_a_note_is_written_is_in_the_next_one(sessions) -> None:
    """The answer is dated before the note, but the note could not see it yet."""
    await _set_up(sessions, since=at(1, 9))
    test, post = await _start(sessions, answer_at=at(20, 17, 59)), Post()
    await _look(sessions, post, at(20, 18))
    await _answer(sessions, test, at(20, 17, 59))
    await _look(sessions, post, at(27, 18), at(31, 9))
    await _look(sessions, post, at(27, 18) + timedelta(days=7))
    assert _told(post) == [at(27, 18)]


async def test_a_note_that_may_not_have_arrived_does_not_use_up_the_answer(sessions) -> None:
    from notify.channels import Sent

    await _set_up(sessions, since=at(1, 9))
    test, post = await _start(sessions, answer_at=at(15, 12)), Post()
    await _answer(sessions, test, at(15, 12))
    await _ticks(
        sessions, lambda *_: Sent(False, "?", may_have_arrived=True), at(20, 18), at(20, 18)
    )
    await _look(sessions, post, at(27, 18))
    assert _told(post) == [at(27, 18)]


async def test_an_old_answer_is_not_news(sessions) -> None:
    test, post = await _start(sessions, answer_at=at(1, 12)), Post()
    await _answer(sessions, test, at(1, 12))
    # The person sets messages up a month later.
    await _set_up(sessions, since=at(28, 9))
    await _look(sessions, post, at(27, 18) + timedelta(days=7))
    assert len(post.sent) == 1
    assert _told(post) == []


async def _forget_the_marks(sessions) -> None:
    """The log as version 1.9.15 leaves it."""
    async with sessions() as session:
        await session.execute(
            text("DELETE FROM message_log WHERE owner_id = :o AND message_key LIKE 'answer:%'"),
            {"o": str(sessions.owner)},
        )
        await session.commit()


async def test_an_update_neither_repeats_an_answer_nor_leaves_one_out(sessions) -> None:
    await _set_up(sessions, since=at(1, 9))
    test, post = await _start(sessions, answer_at=at(15, 12)), Post()
    await _answer(sessions, test, at(15, 12))
    await _look(sessions, post, at(20, 18))
    await _forget_the_marks(sessions)
    await _look(sessions, post, at(27, 18))
    assert _told(post) == [at(20, 18)]

    # 1.9.15 left out what came on Sunday after the note, and sent the next one.
    async with sessions() as session:
        await _forget_tests(session)
        await session.commit()
    after, post = await _start(sessions, answer_at=at(20, 19)), Post()
    await _answer(sessions, after, at(20, 19))
    await _look(sessions, post, at(27, 18) + timedelta(days=7))
    assert len(_told(post)) == 1


async def test_the_preview_shows_the_answer_and_does_not_use_it_up(sessions) -> None:
    from notify.service import preview

    async def shown(now: datetime) -> str:
        async with sessions() as session:
            message = await preview(
                session,
                owner_id=sessions.owner,
                include_numbers=False,
                dashboard_url=None,
                now=now.astimezone(UTC),
            )
        return message.body

    await _set_up(sessions, since=at(1, 9))
    test, post = await _start(sessions, answer_at=at(20, 19)), Post()
    assert OVER not in await shown(at(20, 18, 30))
    await _look(sessions, post, at(20, 18))
    await _answer(sessions, test, at(20, 19))
    assert OVER in await shown(at(20, 20))
    assert OVER in await shown(at(27, 17))
    await _look(sessions, post, at(27, 18))
    assert _told(post) == [at(27, 18)]
    assert OVER not in await shown(at(27, 19))


async def test_the_mark_is_not_shown_as_a_message(sessions) -> None:
    from notify.service import status
    from storage.timescale.messages import default_repository

    await _set_up(sessions, since=at(1, 9))
    test, post = await _start(sessions, answer_at=at(15, 12)), Post()
    await _answer(sessions, test, at(15, 12))
    await _look(sessions, post, at(20, 18))
    assert _told(post) == [at(20, 18)]
    async with sessions() as session:
        person = await default_repository.get_settings(session, owner_id=sessions.owner)
        seen = await status(session, person, now=at(20, 19).astimezone(UTC))
        marked = await default_repository.latest(session, kind="habit", owner_id=sessions.owner)
    assert seen.last_delivered.kind == "weekly"
    assert marked is None
