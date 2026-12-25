"""What an upload from Android asks the database about its device names."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from contracts._base import DEFAULT_OWNER_ID
from storage.timescale.phone_names import android_upload_names


@pytest.mark.parametrize("caught_up", [True, False])
async def test_the_stored_values_are_not_searched_while_older_uploads_wait(caught_up: bool) -> None:
    """With years of data that search takes long, and the name is not noted yet anyway."""
    answer = MagicMock()
    answer.scalar.return_value = caught_up
    answer.scalars.return_value.all.return_value = []
    session = AsyncMock()
    session.execute.return_value = answer
    sample = {"source": "Pixel 9", "date": "2026-12-01T08:00:00Z", "qty": 1}

    await android_upload_names(session, DEFAULT_OWNER_ID, [sample])

    asked = " ".join(str(call.args[0]) for call in session.execute.await_args_list)
    assert ("canonical_observations" in asked) is caught_up
