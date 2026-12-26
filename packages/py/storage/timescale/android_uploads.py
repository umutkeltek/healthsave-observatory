"""Which kept uploads an Android phone sent.

An older server stored an Android reading without the record's id, so its row alone does
not show the phone it came from. The kept upload does.
"""

from __future__ import annotations

from collections.abc import Iterable

from normalization.apple import ANDROID_PLATFORM
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_FROM_ANDROID = text(
    """
    SELECT id::text FROM raw_ingestion_log
     WHERE id = ANY(CAST(:refs AS bigint[])) AND raw_payload->>'client_platform' = :platform
    """
)


async def sent_by_android(session: AsyncSession, refs: Iterable[str | None]) -> set[str]:
    """Of these kept uploads, the ones an Android phone sent."""
    ids = sorted({int(ref) for ref in refs if ref and ref.isascii() and ref.isdecimal()})
    if not ids:
        return set()
    rows = await session.execute(_FROM_ANDROID, {"refs": ids, "platform": ANDROID_PLATFORM})
    return set(rows.scalars())
