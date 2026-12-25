"""Values that another app has sent as well, without an id.

Without an id, the same reading at the same moment is one stored value whoever sends it,
and it carries the name of the last sender. When that was the Android phone and it corrects
its record, the value is no longer true for the Android phone alone: it then goes back to
the other sender instead of leaving the pages.

``phone_shared_values`` holds who that is. An upload from Android notes it before it takes
a value over (``note_taken_over``). For the uploads that came before, it is read from the
kept uploads of the others (``learn_shared``).
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from json import dumps, loads
from typing import Any
from uuid import UUID

from contracts._base import DEFAULT_OWNER_ID, DEFAULT_WORKSPACE_ID, Provenance
from contracts.observation import Observation
from normalization.apple import ANDROID_PLATFORM, normalize_apple_batch
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from storage.timescale.health_auto_export import HEALTHSAVE_SOURCE_ID
from storage.timescale.history import parts_holding, rows_by_span, spans_of

log = logging.getLogger(__name__)

Place = tuple[str, datetime]
_SENDER = ("stream_id", "device_id", "source_id", "provenance")

_STORED_UNDER = text(
    f"""
    SELECT existing.dedup_key, existing.interval_start,
           existing.provenance->>'raw_payload_ref',
           jsonb_build_object({", ".join(f"'{name}', existing.{name}" for name in _SENDER)})::text,
           existing.id::text, existing.status
      FROM canonical_observations AS existing
     WHERE existing.owner_id = CAST(:owner_id AS uuid)
       AND existing.workspace_id = CAST(:workspace_id AS uuid)
       AND existing.normalizer_id = 'apple_health'
       AND existing.dedup_key = ANY(CAST(:keys AS text[]))
       AND existing.interval_start BETWEEN :span_start AND :span_end
    """
)
_FROM_ANDROID = text(
    """
    SELECT id::text FROM raw_ingestion_log
     WHERE id = ANY(CAST(:refs AS bigint[])) AND raw_payload->>'client_platform' = :platform
    """
)
_NOTE = text(
    """
    INSERT INTO phone_shared_values (owner_id, dedup_key, interval_start, sender)
    SELECT CAST(:owner_id AS uuid), key, start, sender
      FROM unnest(CAST(:keys AS text[]), CAST(:starts AS timestamptz[]),
                  CAST(CAST(:senders AS text[]) AS jsonb[])) AS sent(key, start, sender)
    ON CONFLICT (owner_id, dedup_key, interval_start) DO UPDATE SET sender = EXCLUDED.sender
    """
)
_WITHOUT_IDS = text(
    """
    SELECT raw.id
      FROM raw_ingestion_log AS raw
     WHERE raw.id > :after AND raw.id <= :upto
       AND raw.source_type = 'healthsave' AND raw.processed
       AND raw.raw_payload->>'client_platform' IS DISTINCT FROM :platform
       AND raw.raw_payload->>'metric' IS DISTINCT FROM 'heart_rate'
       AND COALESCE(
               (SELECT receipt.owner_id FROM healthsave_sync_receipts AS receipt
                 WHERE receipt.raw_log_id = raw.id AND receipt.owner_id IS NOT NULL
                 ORDER BY receipt.id LIMIT 1),
               CAST(:first_person AS uuid)) = CAST(:owner_id AS uuid)
       AND EXISTS (
           SELECT 1 FROM jsonb_array_elements(
               CASE jsonb_typeof(raw.raw_payload->'samples')
                    WHEN 'array' THEN raw.raw_payload->'samples' ELSE '[]' END) AS sample
            WHERE COALESCE(sample->>'uuid', sample->>'id', sample->>'source_record_uid', '') = '')
     ORDER BY raw.id
    """
)


@dataclass(frozen=True, slots=True)
class Stored:
    """The value at one place, and whose it is."""

    ref: str | None
    sender: dict[str, Any]
    id: str
    status: str

    @property
    def raw_id(self) -> int:
        return int(self.ref) if self.ref and self.ref.isascii() and self.ref.isdecimal() else 0

    @property
    def record_id(self) -> str | None:
        return self.sender["provenance"].get("phone_record_id")


def _who(owner_id: UUID) -> dict[str, str]:
    return {"owner_id": str(owner_id), "workspace_id": str(DEFAULT_WORKSPACE_ID)}


def record_and_part(record_id: str) -> tuple[str, int | None]:
    record, mark, part = record_id.rpartition("#")
    if mark and part.isascii() and part.isdigit():
        return record, int(part)
    return record_id, None


async def stored_under(
    session: AsyncSession,
    owner_id: UUID,
    observations: Iterable[Observation],
    *,
    active: bool = True,
) -> dict[Place, Stored]:
    """The values that are stored where these are, or would be: ``active`` ones, or all."""
    keys: dict[str, datetime] = {
        obs.dedup_key: obs.interval_start for obs in observations if obs.dedup_key
    }
    params = {**_who(owner_id), "keys": sorted(keys)}
    found: dict[Place, Stored] = {}
    async for rows in rows_by_span(session, _STORED_UNDER, params, spans_of(keys.values())):
        for key, start, ref, sender, id_, status in rows:
            if status == "active" or not active:
                found[key, start] = Stored(ref, loads(sender), id_, status)
    return found


async def _android_uploads(session: AsyncSession, stored: Iterable[Stored]) -> set[str]:
    refs = sorted({row.ref for row in stored if row.ref and row.ref.isdecimal()}, key=int)
    if not refs:
        return set()
    rows = await session.execute(
        _FROM_ANDROID, {"refs": [int(ref) for ref in refs], "platform": ANDROID_PLATFORM}
    )
    return set(rows.scalars())


async def _note(session: AsyncSession, owner_id: UUID, senders: Mapping[Place, dict]) -> None:
    if not senders:
        return
    await session.execute(
        _NOTE,
        {
            "owner_id": str(owner_id),
            "keys": [key for key, _ in senders],
            "starts": [start for _, start in senders],
            "senders": [dumps(sender) for sender in senders.values()],
        },
    )


async def note_taken_over(
    session: AsyncSession, owner_id: UUID, stored: Mapping[Place, Stored]
) -> None:
    """An upload from Android is going to take over these values: note the others' ones.

    Call it before the values are written, under the person's lock.
    """
    others = {place: row for place, row in stored.items() if not row.record_id}
    # An older server did not write the record's id: such a value can be Android's too.
    from_android = await _android_uploads(session, others.values())
    await _note(
        session,
        owner_id,
        {place: row.sender for place, row in others.items() if row.ref not in from_android},
    )


async def uploads_without_ids(
    session: AsyncSession, owner_id: UUID, after: int, upto: int
) -> list[int]:
    rows = await session.execute(
        _WITHOUT_IDS,
        {
            "after": after,
            "upto": upto,
            "platform": ANDROID_PLATFORM,
            "owner_id": str(owner_id),
            "first_person": str(DEFAULT_OWNER_ID),
        },
    )
    return list(rows.scalars())


async def learn_shared(session: AsyncSession, owner_id: UUID, raw_id: int) -> None:
    """Note the values of this kept upload that an upload from Android has taken over."""
    payload, received = (
        await session.execute(
            text("SELECT raw_payload, ingested_at FROM raw_ingestion_log WHERE id = :raw_id"),
            {"raw_id": raw_id},
        )
    ).one()
    try:
        read = normalize_apple_batch(
            {"metric": str(payload.get("metric") or "").strip(), "samples": payload["samples"]},
            source_id=HEALTHSAVE_SOURCE_ID,
            provenance=Provenance(
                source_plugin_id="apple-health-healthsave",
                sdk_version="",
                captured_at=received,
                raw_payload_ref=str(raw_id),
            ),
            owner_id=owner_id,
        )
    except Exception:  # noqa: BLE001 - one unusual upload must not stop the others
        log.warning("could not read upload %d", raw_id, exc_info=True)
        return
    sent = [obs for obs in read.observations if not obs.source_record_uid]
    stored = await stored_under(session, owner_id, sent)
    from_android = await _android_uploads(session, stored.values())
    senders: dict[Place, dict] = {}
    for obs in sent:
        row = stored.get((obs.dedup_key or "", obs.interval_start))
        if row is None or row.ref not in from_android:
            continue
        senders[obs.dedup_key, obs.interval_start] = sender_of(obs, without_record=True)
    await _note(session, owner_id, senders)


def sender_of(obs: Observation, *, without_record: bool = False) -> dict[str, Any]:
    """The columns that say whose value it is."""
    record = {"phone_record_id", "phone_app_id"} if without_record else None
    return {
        "stream_id": str(obs.stream_id) if obs.stream_id else None,
        "device_id": str(obs.device_id) if obs.device_id else None,
        "source_id": str(obs.source_id),
        "provenance": loads(obs.provenance.model_dump_json(exclude=record)),
    }


async def give_back(
    session: AsyncSession,
    owner_id: UUID,
    rows: Mapping[Place, str],
    *,
    twins: Mapping[Place, dict[str, Any]] | None = None,
) -> dict[str, tuple[dict, dict]]:
    """Let the other sender have those of these values that it sent as well.

    ``rows`` are ids by key and start. ``twins`` are senders the caller knows already, and
    they come first. Gives the ids it changed, each with its sender before and after.
    """
    found = await session.execute(
        text(
            "SELECT dedup_key, interval_start, sender::text FROM phone_shared_values "
            "WHERE owner_id = CAST(:owner_id AS uuid) "
            "AND dedup_key = ANY(CAST(:keys AS text[]))"
        ),
        {"owner_id": str(owner_id), "keys": sorted(key for key, _ in rows)},
    )
    senders = {(key, start): loads(sender) for key, start, sender in found.all()}
    senders.update(twins or {})
    after = {rows[place]: (place[1], sender) for place, sender in senders.items() if place in rows}
    if not after:
        return {}
    before = await hand_over(session, after)
    return {id_: (before[id_], sender) for id_, (_, sender) in after.items()}


async def hand_over(
    session: AsyncSession, after: Mapping[str, tuple[datetime, dict[str, Any]]]
) -> dict[str, dict]:
    """Write another sender on these values, and let them count. Gives the senders before.

    ``after`` holds the start and the new sender by id.
    """
    if not after:
        return {}
    here = (
        "existing.id = ANY(CAST(:ids AS uuid[])) "
        "AND existing.interval_start = ANY(CAST(:starts AS timestamptz[]))"
    )
    params = {"ids": list(after), "starts": [start for start, _ in after.values()]}
    spans = spans_of(params["starts"])
    current = text(
        "SELECT existing.id::text, jsonb_build_object("
        + ", ".join(f"'{name}', existing.{name}" for name in _SENDER)
        + f")::text FROM canonical_observations AS existing WHERE {here} "
        "AND existing.interval_start BETWEEN :span_start AND :span_end"
    )
    before: dict[str, dict] = {}
    async for stored in rows_by_span(session, current, params, spans):
        before.update({id_: loads(sender) for id_, sender in stored})
    for part in await parts_holding(
        session, "canonical_observations", here, params, spans, time_column="interval_start"
    ):
        await session.execute(
            text(
                f"""
                UPDATE {part} AS existing
                   SET stream_id = (sent.sender->>'stream_id')::uuid,
                       device_id = (sent.sender->>'device_id')::uuid,
                       source_id = (sent.sender->>'source_id')::uuid,
                       provenance = sent.sender->'provenance',
                       status = 'active'
                  FROM unnest(CAST(:ids AS uuid[]),
                              CAST(CAST(:senders AS text[]) AS jsonb[])) AS sent(id, sender)
                 WHERE {here} AND existing.id = sent.id
                   AND existing.interval_start BETWEEN :low AND :high
                """
            ),
            {
                **params,
                "senders": [dumps(sender) for _, sender in after.values()],
                "low": spans[0][0],
                "high": spans[-1][1],
            },
        )
    return before
