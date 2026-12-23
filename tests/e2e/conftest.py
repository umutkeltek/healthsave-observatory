"""Fixtures for the proofs of messages from the person's own server."""

from __future__ import annotations

import os
from uuid import uuid4

import pytest


@pytest.fixture
def own_key(monkeypatch):
    from auth import encryption, generate_key, keyring

    monkeypatch.setenv("HDH_TOKEN_ENC_KEY", generate_key())
    monkeypatch.delenv("HDH_KEYRING", raising=False)
    keyring._keyring_from_env.cache_clear()
    encryption._fernet_from_env.cache_clear()
    yield
    keyring._keyring_from_env.cache_clear()
    encryption._fernet_from_env.cache_clear()


@pytest.fixture
async def sessions(own_key):
    """Sessions on the test database, and a person who leaves nothing behind."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    url = os.environ["E2E_DATABASE_URL"].replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    factory.owner = uuid4()
    yield factory
    async with factory() as session:
        for table in (
            "message_log",
            "message_settings",
            "observatory_settings",
            "healthsave_sync_run_summaries",
            "analysis_findings",
        ):
            await session.execute(
                text(f"DELETE FROM {table} WHERE owner_id = :owner"), {"owner": str(factory.owner)}
            )
        await session.commit()
    await engine.dispose()
