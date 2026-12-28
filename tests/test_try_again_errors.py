"""Which database errors mean "try again" and which mean "refused"."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from server.api.ingest import _is_transient_write_error
from sqlalchemy.exc import DBAPIError
from storage.timescale.labs import is_transient_db_error


@pytest.mark.parametrize("asks", [_is_transient_write_error, is_transient_db_error])
@pytest.mark.parametrize(
    "sqlstate, try_again",
    [
        ("57014", True),  # the statement took too long and was cancelled
        ("40P01", True),
        ("40001", True),
        ("53200", True),
        ("22003", False),
        ("23514", False),
        (None, False),
    ],
)
def test_a_database_error_means_the_same_everywhere(asks, sqlstate, try_again) -> None:
    error = DBAPIError("INSERT", {}, SimpleNamespace(sqlstate=sqlstate))
    assert asks(error) is try_again
