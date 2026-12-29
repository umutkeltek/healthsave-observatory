"""Weeks of the worker's ticks against PostgreSQL, with the clock moved by hand.

What must hold whatever happens to the server: a note goes out once, a stop of
the phone is told once, and a service that does not answer is asked five times.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from types import ModuleType, SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from tests.message_receivers import http_receiver
from tests.ports import free_port

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        not os.getenv("E2E_DATABASE_URL"),
        reason="set E2E_DATABASE_URL to run the messages proof (see `make e2e`)",
    ),
]

ISTANBUL = ZoneInfo("Europe/Istanbul")
TOPIC = "topicSecretSecret"


def at(day: int, hour: int, minute: int = 0) -> datetime:
    """December 2026 on the clock at home; the 13th and the 20th are Sundays."""
    return datetime(2026, 12, day, hour, minute, tzinfo=ISTANBUL)


@dataclass
class Post:
    """Stands in for the service: remembers the messages, or refuses them."""

    works: bool = True
    tries: list[datetime] = field(default_factory=list)
    sent: list[tuple[datetime, str]] = field(default_factory=list)
    now: datetime | None = None

    def __call__(self, kind, address, message):
        from notify.channels import Sent

        self.tries.append(self.now)
        if not self.works:
            return Sent(False, "The server refused the connection.")
        self.sent.append((self.now, message.body))
        return Sent(True)


async def _set_up(sessions, *, since: datetime, address=f"ntfys://ntfy.sh/{TOPIC}", **choices):
    from storage.timescale.messages import MessageSettings, default_repository

    async with sessions() as session:
        saved = await default_repository.save_destination(
            session,
            kind="ntfy",
            address=address,
            tail="••••cret",
            now=since,
            owner_id=sessions.owner,
        )
        if choices:
            await default_repository.save_settings(session, replace(saved, **choices), now=since)
        await session.commit()
    assert isinstance(saved, MessageSettings)
    await _live_in(sessions, "Europe/Istanbul")


async def _live_in(sessions, zone: str) -> None:
    from storage.timescale.observatory_settings import default_repository

    async with sessions() as session:
        await default_repository.update(
            session, time_zone=zone, day_boundary_minutes=240, owner_id=sessions.owner
        )
        await session.commit()


async def _phone_sends(sessions, when: datetime) -> None:
    from sqlalchemy import text

    async with sessions() as session:
        await session.execute(
            text(
                """
                INSERT INTO healthsave_sync_run_summaries (
                    sync_run_id, owner_id, intent, outcome, delivery,
                    client_completed_at, received_at
                ) VALUES (:id, :owner, 'latest_changes', 'completed', 'foreground', :at, :at)
                """
            ),
            {"id": str(uuid4()), "owner": str(sessions.owner), "at": when},
        )
        await session.commit()


async def _warning(sessions, when: datetime, metric: str, value: float, usual: float) -> None:
    """One reading outside the usual range, as the detector stores it."""
    from sqlalchemy import text

    reading = {
        "metric": metric,
        "magnitude": (value - usual) / 2,
        "direction": "up" if value > usual else "down",
        "detected_at": when.isoformat(),
        "context": {"value": value, "baseline_mean": usual, "baseline_stddev": 2.0},
    }
    async with sessions() as session:
        await session.execute(
            text(
                "INSERT INTO analysis_findings"
                " (finding_type, metric, severity, structured_data, owner_id, created_at)"
                " VALUES ('anomaly', :metric, 'alert', CAST(:reading AS jsonb), :owner, :at)"
            ),
            {
                "metric": metric,
                "reading": json.dumps(reading),
                "owner": str(sessions.owner),
                "at": when + timedelta(minutes=30),
            },
        )
        await session.commit()


async def _ticks(
    sessions,
    post: Post | Callable,
    first: datetime,
    last: datetime,
    every: timedelta = timedelta(minutes=15),
) -> None:
    from notify.service import run_due

    now = first
    while now <= last:
        if isinstance(post, Post):
            post.now = now
        await run_due(sessions, now=now.astimezone(UTC), send=post)
        now += every


async def _status(sessions, now: datetime):
    from notify.service import status
    from storage.timescale.messages import default_repository

    async with sessions() as session:
        person = await default_repository.get_settings(session, owner_id=sessions.owner)
        return await status(session, person, now=now.astimezone(UTC))


async def test_a_week_of_ticks_sends_one_note_at_its_hour(sessions) -> None:
    await _set_up(sessions, since=at(14, 9))
    post = Post()
    await _ticks(sessions, post, at(14, 9), at(21, 20))
    assert [when for when, _ in post.sent] == [at(20, 18)]
    assert post.sent[0][1] == "Nothing arrived this week."
    seen = await _status(sessions, at(21, 20))
    assert seen.problem is None
    assert seen.last_delivered.delivered_at == at(20, 18)
    assert seen.next_note_at == at(27, 18)


@pytest.mark.parametrize("numbers", [False, True])
async def test_a_warning_is_told_in_one_note_and_named_only_with_numbers(sessions, numbers) -> None:
    await _set_up(sessions, since=at(7, 9), include_numbers=numbers)
    await _warning(sessions, at(9, 3), "resting_heart_rate", 71, 56)
    post = Post()
    await _ticks(sessions, post, at(13, 17), at(13, 19))
    await _warning(sessions, at(16, 3), "hrv", 21, 46)
    await _warning(sessions, at(18, 3), "respiratory_rate", 19, 13)
    await _ticks(sessions, post, at(20, 17), at(20, 19))
    first, second = (body.split("\n") for _, body in post.sent)
    assert "1 thing left your usual range this week." in first
    assert "2 things left your usual range this week." in second
    told = [[line for line in note if line.startswith("•")] for note in (first, second)]
    if not numbers:
        assert told == [[], []]
        assert not any(value in "".join(first + second) for value in ("71", "21 ", "19 "))
        return
    assert [len(lines) for lines in told] == [1, 2]
    assert "71" in told[0][0]
    assert "19" in told[1][0]
    assert "21" in told[1][1]


async def test_two_workers_send_one_note(sessions) -> None:
    from notify.service import run_due

    await _set_up(sessions, since=at(14, 9))
    post = Post()
    now = at(20, 18).astimezone(UTC)
    sent = await asyncio.gather(*(run_due(sessions, now=now, send=post) for _ in range(5)))
    assert sum(sent) == len(post.sent) == 1


async def test_a_flight_on_the_day_of_the_note_does_not_send_it_twice(sessions) -> None:
    await _set_up(sessions, since=at(14, 9))
    post = Post()
    await _ticks(sessions, post, at(20, 17), at(20, 19))
    await _live_in(sessions, "America/Los_Angeles")
    await _ticks(sessions, post, at(20, 19, 15), at(22, 12), timedelta(minutes=30))
    assert len(post.sent) == 1
    await _ticks(sessions, post, at(27, 12), at(28, 12), timedelta(minutes=30))
    assert post.sent[1][0].astimezone(ZoneInfo("America/Los_Angeles")).hour == 18


async def test_a_flight_before_the_note_moves_it_to_the_new_evening(sessions) -> None:
    await _set_up(sessions, since=at(14, 9))
    post = Post()
    await _live_in(sessions, "Asia/Tokyo")
    await _ticks(sessions, post, at(20, 0), at(21, 20))
    assert [when.astimezone(ZoneInfo("Asia/Tokyo")).hour for when, _ in post.sent] == [18]


async def test_a_server_that_was_off_sends_the_note_when_it_is_back_the_same_day(sessions) -> None:
    await _set_up(sessions, since=at(14, 9))
    post = Post()
    await _ticks(sessions, post, at(20, 12), at(20, 17, 45))
    await _ticks(sessions, post, at(21, 17, 40), at(21, 20))
    assert [when for when, _ in post.sent] == [at(21, 17, 40)]


async def test_a_server_that_was_off_longer_waits_for_the_next_week(sessions) -> None:
    await _set_up(sessions, since=at(14, 9))
    post = Post()
    await _ticks(sessions, post, at(20, 12), at(20, 17, 45))
    await _ticks(sessions, post, at(21, 18, 5), at(27, 19), timedelta(minutes=30))
    assert [when.date() for when, _ in post.sent] == [date(2026, 12, 27)]


async def test_setting_it_up_after_the_hour_sends_nothing_that_evening(sessions) -> None:
    await _set_up(sessions, since=at(20, 18, 5))
    post = Post()
    await _ticks(sessions, post, at(20, 18, 15), at(21, 20))
    assert post.tries == []


async def test_a_service_that_stays_dead_is_asked_five_times_in_a_day(sessions) -> None:
    await _set_up(sessions, since=at(14, 9))
    post = Post(works=False)
    await _ticks(sessions, post, at(20, 17), at(20, 18))
    waiting = (await _status(sessions, at(20, 18, 5))).problem
    assert waiting.next_try_at == at(20, 18, 10)
    await _ticks(sessions, post, at(20, 18, 15), at(26, 20))
    assert len(post.tries) == 5
    assert post.tries[-1] - post.tries[0] < timedelta(hours=24)
    problem = (await _status(sessions, at(21, 20))).problem
    assert (problem.kind, problem.due_on, problem.next_try_at) == (
        "weekly",
        date(2026, 12, 20),
        None,
    )
    assert problem.answer == "The server refused the connection."

    post.works = True
    await _ticks(sessions, post, at(27, 17), at(27, 19))
    assert len(post.sent) == 1
    assert (await _status(sessions, at(27, 19))).problem is None


async def test_a_note_that_may_have_arrived_is_not_sent_again(sessions) -> None:
    from notify.channels import Sent

    await _set_up(sessions, since=at(14, 9))
    tries = []

    def unsure(kind, address, message):
        tries.append(message)
        answer = "No answer in time. The message may have arrived."
        return Sent(False, answer, may_have_arrived=True)

    await _ticks(sessions, unsure, at(20, 17), at(22, 12))
    assert len(tries) == 1
    problem = (await _status(sessions, at(21, 9))).problem
    assert (problem.next_try_at, problem.answer) == (
        None,
        "No answer in time. The message may have arrived.",
    )


async def test_a_service_that_comes_back_gets_the_note_once(sessions) -> None:
    await _set_up(sessions, since=at(14, 9))
    post = Post(works=False)
    await _ticks(sessions, post, at(20, 18), at(20, 18, 15))
    post.works = True
    await _ticks(sessions, post, at(20, 18, 30), at(22, 12))
    assert len(post.sent) == 1


async def test_a_test_that_arrives_answers_the_old_failure(sessions) -> None:
    from notify.service import TestTooSoon, send_test

    await _set_up(sessions, since=at(14, 9))
    post = Post(works=False)
    await _ticks(sessions, post, at(20, 18), at(21, 18))
    assert (await _status(sessions, at(21, 18))).problem is not None
    post.works = True
    now = at(21, 19).astimezone(UTC)
    async with sessions() as session:
        assert (await send_test(session, owner_id=sessions.owner, now=now, send=post)).delivered
        with pytest.raises(TestTooSoon):
            soon = now + timedelta(seconds=9)
            await send_test(session, owner_id=sessions.owner, now=soon, send=post)
    assert (await _status(sessions, at(21, 19))).problem is None


async def test_a_dead_receiver_and_one_that_repeats_the_address_leave_no_secret(sessions) -> None:
    from notify.channels import send
    from notify.service import run_due
    from sqlalchemy import text

    port = free_port()
    await _set_up(sessions, since=at(14, 9), address=f"ntfy://127.0.0.1:{port}/{TOPIC}")
    await run_due(sessions, now=at(20, 18).astimezone(UTC), send=send)
    first = (await _status(sessions, at(20, 18))).problem
    assert first.answer == "The server refused the connection."

    with http_receiver(status=500, echo=True, port=port) as server:
        await run_due(sessions, now=at(20, 18, 15).astimezone(UTC), send=send)
        assert len(server.received) == 1
    second = (await _status(sessions, at(20, 18, 15))).problem
    assert second.answer.startswith("500 Internal Server Error")
    assert TOPIC not in second.answer
    async with sessions() as session:
        for table in ("message_log", "message_settings"):
            rows = await session.execute(
                text(f"SELECT t::text AS row FROM {table} t WHERE owner_id = :o"),
                {"o": str(sessions.owner)},
            )
            assert all(TOPIC not in row.row for row in rows)

    with http_receiver(port=port) as server:
        await run_due(sessions, now=at(20, 19, 30).astimezone(UTC), send=send)
        [request] = server.received
    assert request.json["title"] == "Your week, Dec 13 to 19"
    assert request.json["message"] == "Nothing arrived this week."


async def test_a_phone_that_stops_gets_one_reminder_per_stop(sessions) -> None:
    await _set_up(sessions, since=at(1, 9), weekly_note=False)
    await _phone_sends(sessions, at(3, 21))
    post = Post()
    await _ticks(sessions, post, at(4, 0), at(12, 20), timedelta(minutes=30))
    assert post.sent == [
        (
            at(8, 18),
            "Nothing has arrived since Thursday. "
            "Open HealthSave and send by tomorrow and no day is lost.",
        )
    ]
    await _phone_sends(sessions, at(12, 21))
    await _ticks(sessions, post, at(12, 21), at(18, 20), timedelta(minutes=30))
    assert [when for when, _ in post.sent[1:]] == [at(17, 18)]


async def _other_app_sends(sessions, when: datetime) -> None:
    from sqlalchemy import text
    from storage.timescale.registry import record_origins

    async with sessions() as session:
        await record_origins(
            session,
            owner_id=sessions.owner,
            plugin_id="health-auto-export",
            origins=["Health Auto Export"],
        )
        await session.execute(
            text("UPDATE source_device_streams SET last_seen_at = :at WHERE owner_id = :owner"),
            {"at": when, "owner": str(sessions.owner)},
        )
        await session.commit()


async def test_whoever_changed_to_the_other_app_hears_only_when_that_one_stops(sessions) -> None:
    await _set_up(sessions, since=at(1, 9), weekly_note=False)
    await _phone_sends(sessions, at(3, 21))
    await _other_app_sends(sessions, at(9, 21))
    post = Post()
    await _ticks(sessions, post, at(4, 0), at(14, 17), timedelta(minutes=30))
    assert post.sent == []
    await _ticks(sessions, post, at(14, 18), at(16, 20), timedelta(minutes=30))
    [(when, text)] = post.sent
    assert when == at(14, 18)
    assert text.startswith("Nothing has arrived from Health Auto Export since Wednesday.")
    assert "HealthSave" not in text

    await _phone_sends(sessions, at(16, 21))
    await _ticks(sessions, post, at(16, 21), at(22, 20), timedelta(minutes=30))
    [(when, text)] = post.sent[1:]
    assert when == at(21, 18)
    assert "Open HealthSave" in text


async def test_a_server_back_after_the_last_day_names_what_a_short_send_leaves_out(
    sessions,
) -> None:
    await _set_up(sessions, since=at(1, 9), weekly_note=False)
    await _phone_sends(sessions, at(3, 21))
    post = Post()
    await _ticks(sessions, post, at(12, 9), at(16, 20), timedelta(minutes=30))
    [(when, text)] = post.sent
    assert when == at(12, 18)
    assert "today it leaves out Dec 3 to Dec 5." in text
    assert "Backfill Past Data sends the full history" in text


def _habit_module(monkeypatch, status) -> None:
    module = ModuleType("analysis.habit_tests")
    module.habit_test_status = status
    monkeypatch.setitem(sys.modules, "analysis.habit_tests", module)


async def test_the_line_on_the_day_a_test_changes_sides(sessions, monkeypatch) -> None:
    experiment = uuid4()

    async def running(session, today):
        return SimpleNamespace(
            experiment_id=experiment,
            habit="late coffee",
            side_today="without" if today >= date(2026, 12, 15) else "with",
            label_today="as usual" if today >= date(2026, 12, 15) else "no late coffee",
            side_until=date(2026, 12, 18),
            changes_today=today == date(2026, 12, 15),
            finished_on=None,
            answer=None,
            answer_with_numbers=None,
        )

    _habit_module(monkeypatch, running)
    await _set_up(sessions, since=at(14, 9), weekly_note=False, include_numbers=True)
    post = Post()
    await _ticks(sessions, post, at(14, 9), at(16, 20))
    assert post.sent == [(at(15, 8), "From today: “as usual”, until Friday.")]


async def test_a_late_note_and_the_line_of_that_morning_name_the_same_side(
    sessions, monkeypatch
) -> None:
    """The server was off on Sunday at 18:00 and the test changes sides on Monday."""
    monday = date(2026, 12, 21)

    async def running(session, today):
        return SimpleNamespace(
            experiment_id="e",
            habit="late coffee",
            side_today="with" if today >= monday else "without",
            label_today="no late coffee" if today >= monday else "as usual",
            side_until=date(2026, 12, 22) if today >= monday else date(2026, 12, 20),
            changes_today=today == monday,
            finished_on=None,
            answer=None,
            answer_with_numbers=None,
        )

    _habit_module(monkeypatch, running)
    await _set_up(sessions, since=at(14, 9), include_numbers=True)
    post = Post()
    await _ticks(sessions, post, at(20, 12), at(20, 17, 45))
    await _ticks(sessions, post, at(21, 8, 15), at(21, 10))
    note, line = (text for _, text in post.sent)
    assert "Your test: “no late coffee” until" in note
    assert "as usual" not in note
    assert line.startswith("From today: “no late coffee”, until")


async def test_a_real_habit_test_is_told_in_the_persons_words(sessions) -> None:
    """The module, the table and the messages together, with nothing stood in."""
    from analysis import habit_tests
    from analysis.statistical import habit_test as rule
    from sqlalchemy import text
    from storage.defaults import habit_test_repository

    start, order = date(2026, 11, 14), rule.DESIGN.orders[1234]
    words = {rule.WITH: "no coffee after 14:00", rule.WITHOUT: "coffee when I like"}
    days = [start + timedelta(days=n) for n in range(rule.TEST_DAYS)]
    sides = {day: rule.stretch_on(order, start, day) for day in days}
    changes = [side for day, side in sides.items() if side.first == day]
    begin = datetime(2026, 11, 14, 5, tzinfo=ISTANBUL)
    post = Post()

    async with sessions() as session:
        row = await habit_test_repository().start(
            session,
            habit=words[rule.WITH],
            label_with=words[rule.WITH],
            label_without=words[rule.WITHOUT],
            outcome_metric_id="vital.resting_heart_rate",
            start_date=start,
            drawn_order=order,
            block_days=rule.DESIGN.block_days,
            rule_version=rule.RULE_VERSION,
            could_find=2.5,
        )
        await session.commit()
    assert row is not None
    try:
        await _set_up(sessions, since=begin - timedelta(hours=1), include_numbers=True)
        await _ticks(sessions, post, begin, at(17, 20), timedelta(hours=1))
        async with sessions() as session:
            assert await habit_tests.finish_if_due(session, at(18, 12).astimezone(UTC))
            await session.commit()
        await _ticks(sessions, post, at(18, 13), at(20, 20), timedelta(hours=1))
    finally:
        async with sessions() as session:
            for table, key in (("habit_tests", "experiment_id"), ("experiments", "id")):
                await session.execute(
                    text(f"DELETE FROM {table} WHERE {key} = :id"), {"id": str(row.experiment_id)}
                )
            await session.commit()

    told = [(when.date(), body) for when, body in post.sent if body.startswith("From today")]
    assert [day for day, _ in told] == [side.first for side in changes]
    assert [body.split(", until")[0] for _, body in told] == [
        f"From today: “{words[side.side]}”" for side in changes
    ]
    notes = {when.date(): body for when, body in post.sent if "From today" not in body}
    sunday = date(2026, 11, 22)
    assert f"Your test: “{words[sides[sunday].side]}” until " in notes[sunday]
    assert "Your test is finished. Not enough days: " in notes[date(2026, 12, 20)]


async def test_a_line_about_today_is_not_sent_tomorrow(sessions, monkeypatch) -> None:
    async def running(session, today):
        return SimpleNamespace(
            experiment_id="e",
            habit="late coffee",
            side_today="without",
            side_until=None,
            changes_today=today == date(2026, 12, 15),
            finished_on=None,
        )

    _habit_module(monkeypatch, running)
    await _set_up(sessions, since=at(14, 9), weekly_note=False)
    post = Post(works=False)
    await _ticks(sessions, post, at(15, 7), at(16, 20))
    assert [when.date() for when in post.tries] == [date(2026, 12, 15)] * 4
    assert (await _status(sessions, at(15, 14))).problem.next_try_at is None


async def test_a_habit_test_that_cannot_be_read_does_not_stop_the_note(
    sessions, monkeypatch
) -> None:
    async def broken(session, today):
        from sqlalchemy import text

        await session.execute(text("SELECT * FROM no_such_table"))

    _habit_module(monkeypatch, broken)
    await _set_up(sessions, since=at(14, 9))
    post = Post()
    await _ticks(sessions, post, at(20, 18), at(20, 19))
    assert [body for _, body in post.sent] == ["Nothing arrived this week."]


async def test_what_is_switched_off_is_never_sent(sessions, monkeypatch) -> None:
    async def running(session, today):
        return SimpleNamespace(experiment_id="e", habit="x", side_today="with", changes_today=True)

    _habit_module(monkeypatch, running)
    await _set_up(
        sessions, since=at(1, 9), weekly_note=False, feed_reminder=False, habit_line=False
    )
    await _phone_sends(sessions, at(3, 21))
    post = Post()
    await _ticks(sessions, post, at(4, 0), at(21, 20), timedelta(hours=1))
    assert post.tries == []


async def test_a_choice_made_while_a_message_is_sent_counts_for_the_next_one(sessions) -> None:
    import asyncio

    from storage.timescale.messages import default_repository

    await _set_up(sessions, since=at(14, 9))
    await _phone_sends(sessions, at(15, 9))
    loop, sent = asyncio.get_running_loop(), []

    async def switch_off() -> None:
        async with sessions() as session:
            saved = await default_repository.get_settings(session, owner_id=sessions.owner)
            await default_repository.save_settings(
                session, replace(saved, feed_reminder=False), now=at(20, 18).astimezone(UTC)
            )
            await session.commit()

    def slow(kind, address, message):
        from notify.channels import Sent

        sent.append(message.title)
        if len(sent) == 1:
            asyncio.run_coroutine_threadsafe(switch_off(), loop).result(10)
        return Sent(True)

    await _ticks(sessions, slow, at(20, 18), at(20, 18))
    assert len(sent) == 1


async def test_a_destination_no_key_opens_is_said_and_not_sent(sessions, monkeypatch) -> None:
    from auth import generate_key, keyring

    await _set_up(sessions, since=at(14, 9))
    monkeypatch.setenv("HDH_TOKEN_ENC_KEY", generate_key())
    keyring._keyring_from_env.cache_clear()
    post = Post()
    await _ticks(sessions, post, at(20, 18), at(20, 18))
    assert post.tries == []
    problem = (await _status(sessions, at(20, 18))).problem
    assert problem.answer.startswith("This server's key cannot open the saved destination.")
