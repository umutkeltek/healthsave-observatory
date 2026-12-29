"""Storage for messages from the person's own server (migration 038).

``message_settings`` holds what a person chose and where messages go;
``message_log`` holds one row per message. This module is the only place the
destination is sealed and opened: :class:`MessageSettings` carries its kind and
a masked tail, and :meth:`TimescaleMessageRepository.open_destination` is the
one read that returns the address, for the sender.

A message is sent at most once because its key is claimed first. A claim that
was never finished (the server stopped while sending) is closed as given up,
not sent again: the message may have arrived.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

from auth import DEFAULT_OWNER_ID, TokenEncryptionError, seal, unseal
from normalization.health_auto_export import PLUGIN_ID, SOURCE_LABEL
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# Longer than any send can take, so a running one is never closed.
SENDING_AT_MOST = timedelta(minutes=10)
# A row with such a key is a mark, not a message: a delivered note told the answer
# of that habit test.
ANSWER_KEYS = "answer:"
INTERRUPTED = "The server stopped while it was sending. The message may have arrived."


class SavedDestinationUnreadable(TokenEncryptionError):
    """A destination is saved, but no key on this server opens it."""


@dataclass(frozen=True, slots=True)
class MessageSettings:
    owner_id: UUID = DEFAULT_OWNER_ID
    destination_kind: str | None = None
    destination_tail: str | None = None
    weekly_note: bool = True
    feed_reminder: bool = True
    habit_line: bool = True
    include_numbers: bool = False
    note_weekday: int = 6
    note_hour: int = 18
    dashboard_url: str | None = None
    active_since: datetime | None = None
    last_test_delivered_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class MessageLogRow:
    id: int
    kind: str
    message_key: str
    state: str
    attempts: int
    error: str | None
    due_at: datetime
    first_attempt_at: datetime
    last_attempt_at: datetime
    next_attempt_at: datetime | None
    delivered_at: datetime | None


@dataclass(frozen=True, slots=True)
class SourceDay:
    """One civil day on which a source holds at least one value."""

    plugin_id: str
    device_label: str | None
    day: date


@dataclass(frozen=True, slots=True)
class AppSend:
    """The last send of an app other than HealthSave."""

    name: str
    at: datetime


@dataclass(frozen=True, slots=True)
class StoredReading:
    """One stored warning, as the Findings page reads it."""

    id: int
    metric: str | None
    structured_data: dict[str, Any]
    created_at: datetime


_SETTINGS = """owner_id, destination_kind, destination_tail, weekly_note, feed_reminder,
                   habit_line, include_numbers, note_weekday, note_hour, dashboard_url,
                   active_since, last_test_delivered_at"""
_LOG = """id, kind, message_key, state, attempts, error, due_at, first_attempt_at,
                   last_attempt_at, next_attempt_at, delivered_at"""


def _settings(row: Any) -> MessageSettings:
    values = dict(row._mapping)
    values["owner_id"] = UUID(str(values["owner_id"]))
    return MessageSettings(**values)


def _log(row: Any) -> MessageLogRow:
    return MessageLogRow(**dict(row._mapping))


class TimescaleMessageRepository:
    async def get_settings(
        self, session: AsyncSession, *, owner_id: UUID = DEFAULT_OWNER_ID
    ) -> MessageSettings | None:
        result = await session.execute(
            text(f"SELECT {_SETTINGS} FROM message_settings WHERE owner_id = :owner_id"),
            {"owner_id": str(owner_id)},
        )
        row = result.first()
        return None if row is None else _settings(row)

    async def with_destination(self, session: AsyncSession) -> list[MessageSettings]:
        """Everybody who has set messages up."""
        result = await session.execute(
            text(
                f"""
                SELECT {_SETTINGS} FROM message_settings
                WHERE destination_sealed IS NOT NULL
                ORDER BY created_at
                """
            )
        )
        return [_settings(row) for row in result.fetchall()]

    async def save_settings(
        self, session: AsyncSession, settings: MessageSettings, *, now: datetime
    ) -> MessageSettings:
        """Save the choices; the destination stays as it is.

        ``active_since`` moves only when the weekly note is switched on or gets
        another day or hour, so any other change never cancels a note that is due.
        """
        result = await session.execute(
            text(
                f"""
                INSERT INTO message_settings AS saved (
                    owner_id, weekly_note, feed_reminder, habit_line, include_numbers,
                    note_weekday, note_hour, dashboard_url, active_since, updated_at
                ) VALUES (
                    :owner_id, :weekly_note, :feed_reminder, :habit_line, :include_numbers,
                    :note_weekday, :note_hour, :dashboard_url, :now, :now
                )
                ON CONFLICT (owner_id) DO UPDATE
                SET active_since = CASE
                        WHEN (saved.weekly_note, saved.note_weekday, saved.note_hour)
                             IS DISTINCT FROM
                             (EXCLUDED.weekly_note, EXCLUDED.note_weekday, EXCLUDED.note_hour)
                        THEN EXCLUDED.active_since ELSE saved.active_since END,
                    weekly_note = EXCLUDED.weekly_note,
                    feed_reminder = EXCLUDED.feed_reminder,
                    habit_line = EXCLUDED.habit_line,
                    include_numbers = EXCLUDED.include_numbers,
                    note_weekday = EXCLUDED.note_weekday,
                    note_hour = EXCLUDED.note_hour,
                    dashboard_url = EXCLUDED.dashboard_url,
                    updated_at = EXCLUDED.updated_at
                RETURNING {_SETTINGS}
                """
            ),
            {
                "owner_id": str(settings.owner_id),
                "weekly_note": settings.weekly_note,
                "feed_reminder": settings.feed_reminder,
                "habit_line": settings.habit_line,
                "include_numbers": settings.include_numbers,
                "note_weekday": settings.note_weekday,
                "note_hour": settings.note_hour,
                "dashboard_url": settings.dashboard_url,
                "now": now,
            },
        )
        return _settings(result.first())

    async def save_destination(
        self,
        session: AsyncSession,
        *,
        kind: str,
        address: str,
        tail: str,
        now: datetime,
        owner_id: UUID = DEFAULT_OWNER_ID,
    ) -> MessageSettings:
        """Seal and save where messages go. Failures at the old place are closed."""
        sealed = seal(address)
        result = await session.execute(
            text(
                f"""
                INSERT INTO message_settings (
                    owner_id, destination_kind, destination_sealed, destination_key_version,
                    destination_tail, active_since, updated_at
                ) VALUES (:owner_id, :kind, :sealed, :key_version, :tail, :now, :now)
                ON CONFLICT (owner_id) DO UPDATE
                SET destination_kind = EXCLUDED.destination_kind,
                    destination_sealed = EXCLUDED.destination_sealed,
                    destination_key_version = EXCLUDED.destination_key_version,
                    destination_tail = EXCLUDED.destination_tail,
                    active_since = EXCLUDED.active_since,
                    last_test_at = NULL,
                    last_test_delivered_at = NULL,
                    updated_at = EXCLUDED.updated_at
                RETURNING {_SETTINGS}
                """
            ),
            {
                "owner_id": str(owner_id),
                "kind": kind,
                "sealed": sealed.ciphertext,
                "key_version": sealed.key_version,
                "tail": tail,
                "now": now,
            },
        )
        return _settings(result.first())

    async def delete_destination(
        self, session: AsyncSession, *, now: datetime, owner_id: UUID = DEFAULT_OWNER_ID
    ) -> bool:
        """Forget where messages go. Nothing is sent from then on."""
        result = await session.execute(
            text(
                """
                UPDATE message_settings
                SET destination_kind = NULL, destination_sealed = NULL,
                    destination_key_version = NULL, destination_tail = NULL,
                    last_test_at = NULL, last_test_delivered_at = NULL, updated_at = :now
                WHERE owner_id = :owner_id AND destination_sealed IS NOT NULL
                RETURNING owner_id
                """
            ),
            {"owner_id": str(owner_id), "now": now},
        )
        return result.first() is not None

    async def open_destination(
        self, session: AsyncSession, *, owner_id: UUID = DEFAULT_OWNER_ID
    ) -> str | None:
        """The address itself, for the sender only; never serialize it."""
        result = await session.execute(
            text(
                """
                SELECT destination_sealed, destination_key_version
                FROM message_settings WHERE owner_id = :owner_id
                """
            ),
            {"owner_id": str(owner_id)},
        )
        row = result.first()
        if row is None or row.destination_sealed is None:
            return None
        try:
            return unseal(bytes(row.destination_sealed), key_version=row.destination_key_version)
        except TokenEncryptionError as error:
            raise SavedDestinationUnreadable(
                "The saved destination cannot be opened with this server's key."
            ) from error

    async def claim_test(
        self,
        session: AsyncSession,
        *,
        now: datetime,
        wait: timedelta,
        owner_id: UUID = DEFAULT_OWNER_ID,
    ) -> bool:
        """Take the one test allowed in ``wait``; false while the last is newer."""
        result = await session.execute(
            text(
                """
                UPDATE message_settings SET last_test_at = :now
                WHERE owner_id = :owner_id
                  AND (last_test_at IS NULL OR last_test_at <= :before)
                RETURNING owner_id
                """
            ),
            {"owner_id": str(owner_id), "now": now, "before": now - wait},
        )
        return result.first() is not None

    async def test_delivered(
        self, session: AsyncSession, *, now: datetime, owner_id: UUID = DEFAULT_OWNER_ID
    ) -> None:
        await session.execute(
            text(
                """
                UPDATE message_settings SET last_test_delivered_at = :now
                WHERE owner_id = :owner_id
                """
            ),
            {"owner_id": str(owner_id), "now": now},
        )

    async def logged(
        self, session: AsyncSession, *, key: str, owner_id: UUID = DEFAULT_OWNER_ID
    ) -> MessageLogRow | None:
        result = await session.execute(
            text(
                f"SELECT {_LOG} FROM message_log WHERE owner_id = :owner_id AND message_key = :key"
            ),
            {"owner_id": str(owner_id), "key": key},
        )
        row = result.first()
        return None if row is None else _log(row)

    async def claim(
        self,
        session: AsyncSession,
        *,
        kind: str,
        key: str,
        due_at: datetime,
        now: datetime,
        owner_id: UUID = DEFAULT_OWNER_ID,
    ) -> MessageLogRow | None:
        """Take a message to send it. None when another process has it, when it
        was delivered or given up, or when its next try is still ahead."""
        result = await session.execute(
            text(
                f"""
                INSERT INTO message_log AS mine (
                    owner_id, kind, message_key, state, attempts,
                    due_at, first_attempt_at, last_attempt_at
                ) VALUES (:owner_id, :kind, :key, 'sending', 1, :due_at, :now, :now)
                ON CONFLICT (owner_id, message_key) DO UPDATE
                SET state = 'sending', attempts = mine.attempts + 1,
                    last_attempt_at = EXCLUDED.last_attempt_at, next_attempt_at = NULL
                WHERE mine.state = 'failed' AND mine.next_attempt_at <= EXCLUDED.last_attempt_at
                RETURNING {_LOG}
                """
            ),
            {"owner_id": str(owner_id), "kind": kind, "key": key, "due_at": due_at, "now": now},
        )
        row = result.first()
        return None if row is None else _log(row)

    async def delivered(self, session: AsyncSession, *, log_id: int, now: datetime) -> None:
        await session.execute(
            text(
                """
                UPDATE message_log
                SET state = 'delivered', delivered_at = :now, error = NULL, next_attempt_at = NULL
                WHERE id = :id
                """
            ),
            {"id": log_id, "now": now},
        )

    async def answer_told(
        self, session: AsyncSession, *, key: str, now: datetime, owner_id: UUID = DEFAULT_OWNER_ID
    ) -> None:
        """Remember that a note told an answer. Same transaction as ``delivered``."""
        await session.execute(
            text(
                """
                INSERT INTO message_log (
                    owner_id, kind, message_key, state, attempts,
                    due_at, first_attempt_at, last_attempt_at, delivered_at
                ) VALUES (:owner_id, 'habit', :key, 'delivered', 1, :now, :now, :now, :now)
                ON CONFLICT (owner_id, message_key) DO NOTHING
                """
            ),
            {"owner_id": str(owner_id), "key": key, "now": now},
        )

    async def notes_delivered(
        self, session: AsyncSession, *, after: datetime, owner_id: UUID = DEFAULT_OWNER_ID
    ) -> list[MessageLogRow]:
        result = await session.execute(
            text(
                f"""
                SELECT {_LOG} FROM message_log
                WHERE owner_id = :owner_id AND kind = 'weekly' AND state = 'delivered'
                  AND delivered_at >= :after
                """
            ),
            {"owner_id": str(owner_id), "after": after},
        )
        return [_log(row) for row in result.fetchall()]

    async def failed(
        self, session: AsyncSession, *, log_id: int, error: str, next_attempt_at: datetime | None
    ) -> None:
        """Keep the answer; without a next try the message is given up."""
        await session.execute(
            text(
                """
                UPDATE message_log
                SET state = CASE WHEN CAST(:next AS TIMESTAMPTZ) IS NULL
                                 THEN 'gave_up' ELSE 'failed' END,
                    error = :error, next_attempt_at = :next
                WHERE id = :id
                """
            ),
            {"id": log_id, "error": error, "next": next_attempt_at},
        )

    async def close_unfinished(self, session: AsyncSession, *, now: datetime) -> int:
        """Give up what no process will finish: a send the server stopped in, and
        a retry whose day has passed."""
        result = await session.execute(
            text(
                """
                UPDATE message_log
                SET state = 'gave_up', next_attempt_at = NULL,
                    error = CASE WHEN state = 'sending' THEN :interrupted ELSE error END
                WHERE (state = 'sending' AND last_attempt_at < :stopped)
                   OR (state = 'failed' AND first_attempt_at < :day_ago)
                RETURNING id
                """
            ),
            {
                "interrupted": INTERRUPTED,
                "stopped": now - SENDING_AT_MOST,
                "day_ago": now - timedelta(hours=24),
            },
        )
        return len(result.fetchall())

    async def latest(
        self,
        session: AsyncSession,
        *,
        kind: str | None = None,
        state: str | None = None,
        owner_id: UUID = DEFAULT_OWNER_ID,
    ) -> MessageLogRow | None:
        result = await session.execute(
            text(
                f"""
                SELECT {_LOG} FROM message_log
                WHERE owner_id = :owner_id AND NOT starts_with(message_key, :marks)
                  AND (CAST(:kind AS TEXT) IS NULL OR kind = :kind)
                  AND (CAST(:state AS TEXT) IS NULL OR state = :state)
                ORDER BY last_attempt_at DESC, id DESC
                LIMIT 1
                """
            ),
            {"owner_id": str(owner_id), "kind": kind, "state": state, "marks": ANSWER_KEYS},
        )
        row = result.first()
        return None if row is None else _log(row)

    async def source_days(
        self,
        session: AsyncSession,
        *,
        first: date,
        after_last: date,
        time_zone: str,
        owner_id: UUID = DEFAULT_OWNER_ID,
    ) -> list[SourceDay]:
        """The civil days each device has a value on. A day's total is stored at the
        device's own midnight, so it is read at noon, as everywhere else."""
        result = await session.execute(
            text(
                """
                WITH held AS (
                    SELECT DISTINCT stream_id,
                           provenance->>'source_plugin_id' AS plugin_id,
                           (CASE WHEN aggregation_scope = 'owner_all_source_day_total'
                                 THEN interval_start + INTERVAL '12 hours'
                                 ELSE interval_start END AT TIME ZONE :zone)::date AS day
                    FROM canonical_observations
                    WHERE owner_id = :owner_id AND status = 'active'
                      AND interval_start >= CAST(:first AS DATE)::timestamp AT TIME ZONE :zone
                                            - INTERVAL '12 hours'
                      AND interval_start < CAST(:after_last AS DATE)::timestamp AT TIME ZONE :zone
                )
                SELECT DISTINCT held.plugin_id, streams.device_label, held.day
                FROM held LEFT JOIN source_device_streams AS streams ON streams.id = held.stream_id
                WHERE held.day >= :first AND held.day < :after_last
                """
            ),
            {
                "owner_id": str(owner_id),
                "zone": time_zone,
                "first": first,
                "after_last": after_last,
            },
        )
        return [
            SourceDay(plugin_id=row.plugin_id or "", device_label=row.device_label, day=row.day)
            for row in result.fetchall()
        ]

    async def last_phone_send(
        self, session: AsyncSession, *, owner_id: UUID = DEFAULT_OWNER_ID
    ) -> datetime | None:
        """Until when the phone app has sent everything, or None if it never sent.

        A batch counts until its newest reading, because one queued while the
        server was off arrives later than it was made. A finished "Sync Latest
        Changes" counts until it finished, also when it had nothing new.
        """
        result = await session.execute(
            text(
                """
                SELECT GREATEST(
                    (SELECT max(LEAST(COALESCE(sample_max_at, received_at), received_at))
                     FROM healthsave_sync_receipts
                     WHERE COALESCE(owner_id, CAST(:default_owner AS UUID)) = :owner_id
                       AND status = 'processed'),
                    (SELECT max(LEAST(COALESCE(client_completed_at, received_at), received_at))
                     FROM healthsave_sync_run_summaries
                     WHERE owner_id = :owner_id AND outcome = 'completed'
                       AND intent = 'latest_changes' AND delivery IN ('none', 'foreground'))
                ) AS sent_until
                """
            ),
            {"owner_id": str(owner_id), "default_owner": str(DEFAULT_OWNER_ID)},
        )
        row = result.first()
        return None if row is None else row.sent_until

    async def last_other_app_send(
        self, session: AsyncSession, *, owner_id: UUID = DEFAULT_OWNER_ID
    ) -> AppSend | None:
        """When Health Auto Export last sent something. It leaves no sync receipt."""
        result = await session.execute(
            text(
                """
                SELECT max(last_seen_at) AS at FROM source_device_streams
                WHERE owner_id = :owner_id AND source_plugin_id = :plugin_id
                """
            ),
            {"owner_id": str(owner_id), "plugin_id": PLUGIN_ID},
        )
        at = result.scalar_one_or_none()
        return None if at is None else AppSend(SOURCE_LABEL, at)

    async def warnings_since(
        self, session: AsyncSession, *, since: datetime, owner_id: UUID = DEFAULT_OWNER_ID
    ) -> list[StoredReading]:
        """Stored readings outside the usual range, newest first."""
        result = await session.execute(
            text(
                """
                SELECT id, metric, structured_data, created_at
                FROM analysis_findings
                WHERE owner_id = :owner_id AND finding_type = 'anomaly' AND created_at >= :since
                ORDER BY created_at DESC, id DESC
                """
            ),
            {"owner_id": str(owner_id), "since": since},
        )
        return [
            StoredReading(
                id=row.id,
                metric=row.metric,
                structured_data=row.structured_data
                if isinstance(row.structured_data, dict)
                else {},
                created_at=row.created_at,
            )
            for row in result.fetchall()
        ]

    async def usual_range_checked_at(self, session: AsyncSession) -> datetime | None:
        """When readings were last compared with the usual range, successfully.

        A check that found nothing new is stored as skipped; a briefing is skipped
        before it compares anything."""
        result = await session.execute(
            text(
                """
                SELECT max(completed_at) AS checked_at FROM analysis_runs
                WHERE (run_type = 'anomaly_check' AND status IN ('completed', 'skipped'))
                   OR (run_type = 'daily_briefing' AND status = 'completed')
                """
            )
        )
        row = result.first()
        return None if row is None else row.checked_at


default_repository = TimescaleMessageRepository()
