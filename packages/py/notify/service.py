"""Reads what the texts need, decides what is due, and sends it.

A message is claimed in the log before it is sent and marked after, each in its
own transaction. A send that certainly failed is tried again from the log, with a
text written anew, until ``schedule.next_attempt`` says stop. One that may have
arrived is not.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from analysis.statistical.finding_events import finding_events
from storage.defaults import message_repository, saved_analytical_time
from storage.timescale.messages import (
    ANSWER_KEYS,
    MessageLogRow,
    MessageSettings,
    SavedDestinationUnreadable,
)

from .channels import Sent
from .channels import send as send_now
from .habit import ANSWER_WAITS, HabitTest, habit_test, in_window, last_answer, side_change
from .message import Message
from .record import LOOKS_BACK, WEEK, week_record
from .reminders import feed_message, feed_stop
from .schedule import (
    NOTES_APART,
    SIDE_CHANGE_HOUR,
    at_hour,
    next_attempt,
    next_weekly,
    note_day_of,
    weekly_due,
    weekly_key,
)
from .weekly_note import OLDEST_EVENT, WeekFacts, new_events, weekly_note

log = logging.getLogger("notify")

TEST_EVERY = timedelta(seconds=10)
PROBLEM_SHOWN = timedelta(days=8)
# A note written while an answer is being saved goes out without it.
SAVING_AT_MOST = timedelta(minutes=2)
UNREADABLE = "This server's key cannot open the saved destination. Set it up again in Settings."
TEST_MESSAGE = Message(
    "A test from HealthSave Observatory", ("This is where your messages will arrive.",)
)

Send = Callable[[str, str, Message], Sent]


@dataclass(frozen=True, slots=True)
class Due:
    kind: str
    key: str
    due_at: datetime
    message: Message
    no_try_after: datetime | None = None
    answer_of: UUID | None = None  # the finished test whose answer the message tells


@dataclass(frozen=True, slots=True)
class Clock:
    now: datetime
    zone: ZoneInfo

    @property
    def today(self) -> date:
        return self.now.astimezone(self.zone).date()


@dataclass(frozen=True, slots=True)
class Problem:
    """A message that could not be sent, while the person can still do something."""

    kind: str
    due_on: date
    answer: str
    next_try_at: datetime | None


@dataclass(frozen=True, slots=True)
class Status:
    time_zone: str
    next_note_at: datetime | None
    last_delivered: MessageLogRow | None
    problem: Problem | None


def utc_now() -> datetime:
    return datetime.now(UTC)


async def clock(session: Any, *, owner_id: UUID, now: datetime | None = None) -> Clock:
    saved = await saved_analytical_time(session, owner_id=owner_id)
    return Clock(now or utc_now(), saved.zone)


async def write_weekly_note(
    session: Any,
    *,
    owner_id: UUID,
    zone: ZoneInfo,
    note_day: date,
    sent_on: date,
    since: datetime,
    answer: HabitTest | None,
    include_numbers: bool,
    dashboard_url: str | None,
) -> Message:
    repository = message_repository()
    first_day = note_day - WEEK - LOOKS_BACK
    held = await repository.source_days(
        session, first=first_day, after_last=note_day, time_zone=zone.key, owner_id=owner_id
    )
    phone = await repository.last_phone_send(session, owner_id=owner_id)
    stored = await repository.warnings_since(
        session, since=at_hour(first_day, 0, zone), owner_id=owner_id
    )
    checked_at = await repository.usual_range_checked_at(session)
    facts = WeekFacts(
        note_day=note_day,
        record=week_record(
            held, note_day=note_day, last_phone_send=phone, zone=zone, private=not include_numbers
        ),
        events=new_events(finding_events(stored, zone.key), since=since, note_day=note_day),
        range_checked=checked_at is not None and checked_at >= at_hour(note_day - WEEK, 0, zone),
        habit=await _habit(session, sent_on),
        answer=answer,
        sent_on=sent_on,
    )
    return weekly_note(facts, include_numbers=include_numbers, dashboard_url=dashboard_url)


async def preview(
    session: Any,
    *,
    owner_id: UUID,
    include_numbers: bool,
    dashboard_url: str | None,
    now: datetime | None = None,
) -> Message:
    """The note as it would go out today."""
    present = await clock(session, owner_id=owner_id, now=now)
    answer = await _habit(session, present.today, last_answer)
    if answer and not in_window(answer, note_day=present.today, sent_on=present.today):
        answer = await _untold_answer(session, owner_id=owner_id, present=present)
    return await write_weekly_note(
        session,
        owner_id=owner_id,
        zone=present.zone,
        note_day=present.today,
        sent_on=present.today,
        since=present.now - WEEK,
        answer=answer,
        include_numbers=include_numbers,
        dashboard_url=dashboard_url,
    )


async def _habit(session: Any, today: date, read=habit_test) -> HabitTest | None:
    """A test that cannot be read takes its own line away, not the whole note."""
    try:
        return await read(session, today)
    except Exception:
        log.exception("could not read the habit test; the message goes without it")
        await session.rollback()
        return None


async def _untold_answer(session: Any, *, owner_id: UUID, present: Clock) -> HabitTest | None:
    """The answer that no delivered note has told yet.

    A note that tells one is stored together with a mark for that test. Versions
    before 1.9.16 left no mark: there, a note told every answer of its own week.
    """
    test = await _habit(session, present.today, last_answer)
    if test is None or test.finished_on is None or test.ended_at is None:
        return None
    if present.today - test.finished_on > ANSWER_WAITS:
        return None
    repository = message_repository()
    if await repository.logged(session, key=_mark(test.experiment_id), owner_id=owner_id):
        return None
    after = test.ended_at + SAVING_AT_MOST
    for note in await repository.notes_delivered(session, after=after, owner_id=owner_id):
        sent_on = note.delivered_at.astimezone(present.zone).date()
        if in_window(test, note_day=note_day_of(note.message_key), sent_on=sent_on):
            return None
    return test


def _mark(test_id: UUID) -> str:
    return f"{ANSWER_KEYS}{test_id}"


def _can_try(row: MessageLogRow | None, now: datetime) -> bool:
    return row is None or (
        row.state == "failed" and row.next_attempt_at is not None and row.next_attempt_at <= now
    )


async def _weekly_due(session: Any, person: MessageSettings, present: Clock) -> Due | None:
    if not person.weekly_note:
        return None
    repository, owner_id, now = message_repository(), person.owner_id, present.now
    last = await repository.latest(session, kind="weekly", owner_id=owner_id)
    if last is not None and last.state == "failed":
        note_day, due_at = note_day_of(last.message_key), last.due_at
    else:
        day = weekly_due(
            now,
            weekday=person.note_weekday,
            hour=person.note_hour,
            zone=present.zone,
            active_since=person.active_since,
        )
        if day is None:
            return None
        note_day, due_at = day, at_hour(day, person.note_hour, present.zone)
        too_close = last is not None and abs(due_at - last.due_at) < NOTES_APART
        if too_close and last.state != "gave_up":
            return None
    key = weekly_key(note_day)
    if not _can_try(await repository.logged(session, key=key, owner_id=owner_id), now):
        return None
    told = await repository.latest(session, kind="weekly", state="delivered", owner_id=owner_id)
    since = now - WEEK
    if told is not None and told.delivered_at is not None:
        since = max(told.delivered_at, now - OLDEST_EVENT)
    answer = await _untold_answer(session, owner_id=owner_id, present=present)
    message = await write_weekly_note(
        session,
        owner_id=owner_id,
        zone=present.zone,
        note_day=note_day,
        sent_on=present.today,
        since=since,
        answer=answer,
        include_numbers=person.include_numbers,
        dashboard_url=person.dashboard_url,
    )
    return Due("weekly", key, due_at, message, answer_of=answer.experiment_id if answer else None)


async def _gap_due(session: Any, person: MessageSettings, present: Clock) -> Due | None:
    if not person.feed_reminder:
        return None
    repository = message_repository()
    sent = await repository.last_phone_send(session, owner_id=person.owner_id)
    app = await repository.last_other_app_send(session, owner_id=person.owner_id)
    # Whoever changed apps hears about the one that sent last, not the one they left.
    if app is not None and (sent is None or app.at > sent):
        sent, name = app.at, app.name
    else:
        name = None
    stop = feed_stop(
        present.now, last_phone_send=sent, note_hour=person.note_hour, zone=present.zone, app=name
    )
    if stop is None or _before_setup(person, stop.due_at):
        return None
    row = await repository.logged(session, key=stop.key, owner_id=person.owner_id)
    if not _can_try(row, present.now):
        return None
    return Due("gap", stop.key, stop.due_at, feed_message(stop))


async def _habit_due(session: Any, person: MessageSettings, present: Clock) -> Due | None:
    today = present.today
    due_at = at_hour(today, SIDE_CHANGE_HOUR, present.zone)
    if not person.habit_line or present.now < due_at or _before_setup(person, due_at):
        return None
    test = await _habit(session, today)
    if test is None or not test.changes_today or test.side_today is None:
        return None
    key = f"habit:{test.experiment_id}:{today}"
    row = await message_repository().logged(session, key=key, owner_id=person.owner_id)
    if not _can_try(row, present.now):
        return None
    message = side_change(test, today=today, include_numbers=person.include_numbers)
    # The line says "today", so it is worth nothing tomorrow.
    midnight = datetime.combine(today + timedelta(days=1), time(), tzinfo=present.zone)
    return Due("habit", key, due_at, message, no_try_after=midnight.astimezone(UTC))


def _before_setup(person: MessageSettings, due_at: datetime) -> bool:
    return person.active_since is not None and due_at < person.active_since


async def run_due(sessions: Any, *, now: datetime | None = None, send: Send = send_now) -> int:
    """One look at the clock for everybody. Returns how many messages went out."""
    now = now or utc_now()
    repository = message_repository()
    async with sessions() as session:
        await repository.close_unfinished(session, now=now)
        people = await repository.with_destination(session)
        await session.commit()
    count = 0
    for person in people:
        for find in (_weekly_due, _gap_due, _habit_due):
            try:
                count += await _run(sessions, person, find, now=now, send=send)
            except Exception:
                log.exception("a message could not be prepared (%s)", find.__name__)
    return count


async def _run(sessions: Any, person: MessageSettings, find, *, now: datetime, send: Send) -> bool:
    repository, owner_id = message_repository(), person.owner_id
    async with sessions() as session:
        # Another message may have taken a minute; what was switched off since is off.
        person = await repository.get_settings(session, owner_id=owner_id)
        if person is None or person.destination_kind is None:
            return False
        due = await find(session, person, await clock(session, owner_id=owner_id, now=now))
        if due is None:
            return False
        try:
            address = await repository.open_destination(session, owner_id=owner_id)
        except SavedDestinationUnreadable:
            address = None
            sent = Sent(False, UNREADABLE)
        else:
            if address is None:
                return False
        row = await repository.claim(
            session, kind=due.kind, key=due.key, due_at=due.due_at, now=now, owner_id=owner_id
        )
        await session.commit()
    if row is None:
        return False
    if address is not None:
        sent = await asyncio.to_thread(send, person.destination_kind or "", address, due.message)
    async with sessions() as session:
        if sent.delivered:
            await repository.delivered(session, log_id=row.id, now=now)
            if due.answer_of is not None:
                await repository.answer_told(
                    session, key=_mark(due.answer_of), now=now, owner_id=owner_id
                )
        else:
            following = next_attempt(
                attempts=row.attempts, first_attempt_at=row.first_attempt_at, now=now
            )
            too_late = following and due.no_try_after and following >= due.no_try_after
            if too_late or sent.may_have_arrived:
                following = None
            await repository.failed(
                session, log_id=row.id, error=sent.answer or "", next_attempt_at=following
            )
            log.warning(
                "a message was not delivered: kind=%s try=%d %s",
                due.kind,
                row.attempts,
                "will try again" if following else "given up",
            )
        await session.commit()
    return sent.delivered


class TestTooSoon(Exception):
    """One test in ten seconds."""


class NoDestination(Exception):
    """Nothing is set up to send to."""


async def send_test(
    session: Any, *, owner_id: UUID, now: datetime | None = None, send: Send = send_now
) -> Sent:
    now = now or utc_now()
    repository = message_repository()
    person = await repository.get_settings(session, owner_id=owner_id)
    if person is None or person.destination_kind is None:
        raise NoDestination
    if not await repository.claim_test(session, now=now, wait=TEST_EVERY, owner_id=owner_id):
        raise TestTooSoon
    await session.commit()
    try:
        address = await repository.open_destination(session, owner_id=owner_id)
    except SavedDestinationUnreadable:
        return Sent(False, UNREADABLE)
    # Give the connection back while the service answers.
    await session.commit()
    if address is None:
        raise NoDestination
    sent = await asyncio.to_thread(send, person.destination_kind, address, TEST_MESSAGE)
    if sent.delivered:
        await repository.test_delivered(session, now=now, owner_id=owner_id)
        await session.commit()
    return sent


async def status(session: Any, person: MessageSettings, *, now: datetime | None = None) -> Status:
    present = await clock(session, owner_id=person.owner_id, now=now)
    repository = message_repository()
    ready = person.destination_kind is not None
    return Status(
        time_zone=present.zone.key,
        next_note_at=next_weekly(
            present.now, weekday=person.note_weekday, hour=person.note_hour, zone=present.zone
        )
        if ready and person.weekly_note
        else None,
        last_delivered=await repository.latest(
            session, state="delivered", owner_id=person.owner_id
        ),
        problem=await _problem(session, person, present) if ready else None,
    )


async def _problem(session: Any, person: MessageSettings, present: Clock) -> Problem | None:
    switched_on = {
        "weekly": person.weekly_note,
        "gap": person.feed_reminder,
        "habit": person.habit_line,
    }
    # A new destination or a test that arrived answers every failure before it.
    solved = max(
        (at for at in (person.active_since, person.last_test_delivered_at) if at is not None),
        default=None,
    )
    found = []
    for kind, on in switched_on.items():
        row = await message_repository().latest(session, kind=kind, owner_id=person.owner_id)
        if not on or row is None or row.state not in {"failed", "gave_up"}:
            continue
        if present.now - row.last_attempt_at > PROBLEM_SHOWN:
            continue
        if solved is not None and row.last_attempt_at <= solved:
            continue
        found.append(row)
    if not found:
        return None
    row = max(found, key=lambda item: (item.state == "gave_up", item.last_attempt_at))
    return Problem(
        kind=row.kind,
        due_on=row.due_at.astimezone(present.zone).date(),
        answer=row.error or "",
        next_try_at=row.next_attempt_at if row.state == "failed" else None,
    )
