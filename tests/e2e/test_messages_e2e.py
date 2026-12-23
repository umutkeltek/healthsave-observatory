"""PostgreSQL proof for migration 038 + the message repository.

A message must never go out twice, whatever the workers do, and the address it
goes to must never be readable in the database. Each test uses its own person.
"""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, date, datetime, timedelta

import pytest
from auth import generate_key

DATABASE_URL = os.getenv("E2E_DATABASE_URL")

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        not DATABASE_URL,
        reason="set E2E_DATABASE_URL to run the messages proof (see `make e2e`)",
    ),
]

NOW = datetime(2026, 12, 20, 15, 0, tzinfo=UTC)
ADDRESS = "tgram://123456789:AAHsecretsecretsecretsecretsecret12/987654321/"


def _repo():
    from storage.timescale.messages import default_repository

    return default_repository


async def _saved(sessions):
    async with sessions() as session:
        saved = await _repo().save_destination(
            session,
            kind="telegram",
            address=ADDRESS,
            tail="••••et12",
            now=NOW - timedelta(days=9),
            owner_id=sessions.owner,
        )
        await session.commit()
    return saved


async def _claim(sessions, key="weekly:2026-12-20", now=NOW):
    async with sessions() as session:
        row = await _repo().claim(
            session, kind="weekly", key=key, due_at=NOW, now=now, owner_id=sessions.owner
        )
        await session.commit()
    return row


async def test_the_address_is_sealed_and_only_the_sender_opens_it(sessions) -> None:
    from sqlalchemy import text
    from storage.timescale.messages import SavedDestinationUnreadable

    saved = await _saved(sessions)
    assert (saved.destination_kind, saved.destination_tail) == ("telegram", "••••et12")
    assert (saved.note_weekday, saved.note_hour, saved.include_numbers) == (6, 18, False)
    async with sessions() as session:
        row = (
            await session.execute(
                text("SELECT s::text AS all FROM message_settings s WHERE owner_id = :o"),
                {"o": str(sessions.owner)},
            )
        ).first()
        assert "secret" not in row.all
        sealed = row.all.split("\\\\x")[1].split(",")[0].strip('"')
        assert "secret" not in bytes.fromhex(sealed).decode()
        assert await _repo().open_destination(session, owner_id=sessions.owner) == ADDRESS
        os.environ["HDH_TOKEN_ENC_KEY"] = generate_key()
        from auth import keyring

        keyring._keyring_from_env.cache_clear()
        with pytest.raises(SavedDestinationUnreadable):
            await _repo().open_destination(session, owner_id=sessions.owner)


async def test_two_workers_at_the_same_moment_get_one_claim(sessions) -> None:
    claims = await asyncio.gather(*(_claim(sessions) for _ in range(6)))
    assert sum(claim is not None for claim in claims) == 1


async def test_a_delivered_message_is_never_claimed_again(sessions) -> None:
    row = await _claim(sessions)
    async with sessions() as session:
        await _repo().delivered(session, log_id=row.id, now=NOW)
        await session.commit()
    assert await _claim(sessions, now=NOW + timedelta(hours=3)) is None


async def test_a_failed_message_waits_for_its_next_try_then_gives_up(sessions) -> None:
    row = await _claim(sessions)
    async with sessions() as session:
        await _repo().failed(
            session, log_id=row.id, error="503", next_attempt_at=NOW + timedelta(minutes=15)
        )
        await session.commit()
    assert await _claim(sessions, now=NOW + timedelta(minutes=14)) is None
    again = await _claim(sessions, now=NOW + timedelta(minutes=15))
    assert (again.id, again.attempts, again.state) == (row.id, 2, "sending")
    async with sessions() as session:
        await _repo().failed(session, log_id=row.id, error="503", next_attempt_at=None)
        await session.commit()
        given_up = await _repo().latest(session, state="gave_up", owner_id=sessions.owner)
    assert (given_up.id, given_up.error) == (row.id, "503")
    assert await _claim(sessions, now=NOW + timedelta(hours=1)) is None


async def test_a_send_the_server_stopped_in_is_closed_and_not_repeated(sessions) -> None:
    await _claim(sessions)
    async with sessions() as session:
        assert await _repo().close_unfinished(session, now=NOW + timedelta(minutes=5)) == 0
        assert await _repo().close_unfinished(session, now=NOW + timedelta(minutes=11)) == 1
        await session.commit()
        row = await _repo().logged(session, key="weekly:2026-12-20", owner_id=sessions.owner)
    assert row.state == "gave_up"
    assert row.error == "The server stopped while it was sending. The message may have arrived."
    assert await _claim(sessions, now=NOW + timedelta(minutes=30)) is None


async def test_choices_keep_the_destination_and_only_a_new_hour_restarts_the_note(sessions) -> None:
    from dataclasses import replace

    saved = await _saved(sessions)
    async with sessions() as session:
        with_numbers = replace(saved, include_numbers=True)
        numbers = await _repo().save_settings(session, with_numbers, now=NOW)
        assert numbers.destination_kind == "telegram"
        assert numbers.active_since == saved.active_since
        hour = await _repo().save_settings(session, replace(numbers, note_hour=9), now=NOW)
        assert hour.active_since == NOW
        assert await _repo().delete_destination(session, now=NOW, owner_id=sessions.owner)
        gone = await _repo().get_settings(session, owner_id=sessions.owner)
        assert (gone.destination_kind, gone.destination_tail, gone.note_hour) == (None, None, 9)
        assert await _repo().open_destination(session, owner_id=sessions.owner) is None
        assert not await _repo().delete_destination(session, now=NOW, owner_id=sessions.owner)


async def test_one_test_message_in_ten_seconds(sessions) -> None:
    await _saved(sessions)
    wait = timedelta(seconds=10)
    async with sessions() as session:

        async def take(seconds: int) -> bool:
            return await _repo().claim_test(
                session, now=NOW + timedelta(seconds=seconds), wait=wait, owner_id=sessions.owner
            )

        assert [await take(0), await take(9), await take(10)] == [True, False, True]


async def test_the_days_and_the_last_send_are_read_from_what_the_server_holds(sessions) -> None:
    async with sessions() as session:
        days = await _repo().source_days(
            session,
            first=date(2026, 12, 14),
            after_last=date(2026, 12, 21),
            time_zone="Europe/Istanbul",
        )
        assert await _repo().last_phone_send(session, owner_id=sessions.owner) is None
        assert await _repo().warnings_since(session, since=NOW, owner_id=sessions.owner) == []
        await _repo().usual_range_checked_at(session)
        await _repo().with_destination(session)
    assert all(date(2026, 12, 14) <= row.day < date(2026, 12, 21) for row in days)


@pytest.mark.parametrize(
    ("run_type", "status", "counts"),
    [
        ("anomaly_check", "completed", True),
        # It looked and found nothing new: the usual end of a calm day.
        ("anomaly_check", "skipped", True),
        ("anomaly_check", "failed", False),
        ("daily_briefing", "completed", True),
        # The briefing is skipped before it compares anything, when a day has no data.
        ("daily_briefing", "skipped", False),
    ],
)
async def test_a_check_that_found_nothing_is_still_a_check(
    sessions, run_type, status, counts
) -> None:
    from sqlalchemy import text

    later = datetime(2099, 1, 1, tzinfo=UTC)
    async with sessions() as session:
        await session.execute(
            text(
                "INSERT INTO analysis_runs (run_type, status, started_at, completed_at)"
                " VALUES (:run_type, :status, :at, :at)"
            ),
            {"run_type": run_type, "status": status, "at": later},
        )
        assert (await _repo().usual_range_checked_at(session) == later) is counts
        await session.rollback()
