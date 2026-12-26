"""Which phone sent a kept upload.

An older server stored an Android reading without the record's id, so its row alone does
not show the phone it came from. The kept upload does: HealthSave for Android has put its
platform into every upload since its first version. The iPhone app never named one.

So an upload without that mark is not proof of an iPhone. Before 1.7.2 the iPhone app sent
readings in one form that never changed, and only an upload in exactly that form surely
came from it. ``None`` or an upload that is gone belongs to nobody.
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


_READINGS_FROM_OLD_IPHONE_APP = text(
    """
    SELECT id::text FROM raw_ingestion_log
     WHERE id = ANY(CAST(:refs AS bigint[]))
       AND CASE WHEN jsonb_typeof(raw_payload) = 'object'
                 AND jsonb_typeof(raw_payload->'samples') = 'array'
                THEN raw_payload - ARRAY['metric', 'batch_index', 'total_batches', 'samples'] = '{}'
                 AND NOT EXISTS (
                     SELECT 1 FROM jsonb_array_elements(raw_payload->'samples') AS sample
                      WHERE CASE WHEN jsonb_typeof(sample) = 'object'
                                 THEN sample - ARRAY['date', 'endDate', 'qty', 'rawValue', 'source']
                                      <> '{}'
                                 ELSE TRUE END)
                ELSE FALSE END
    """
)


def _ids(refs: Iterable[str | None]) -> list[int]:
    return sorted({int(ref) for ref in refs if ref and ref.isascii() and ref.isdecimal()})


async def readings_from_old_iphone_app(
    session: AsyncSession, refs: Iterable[str | None]
) -> set[str]:
    """Of these kept uploads, the ones that HealthSave for iPhone before 1.7.2 surely sent."""
    ids = _ids(refs)
    if not ids:
        return set()
    return set((await session.execute(_READINGS_FROM_OLD_IPHONE_APP, {"refs": ids})).scalars())


async def sent_by_android(session: AsyncSession, refs: Iterable[str | None]) -> set[str]:
    """Of these kept uploads, the ones an Android phone sent."""
    ids = _ids(refs)
    if not ids:
        return set()
    rows = await session.execute(_FROM_ANDROID, {"refs": ids, "platform": ANDROID_PLATFORM})
    return set(rows.scalars())
