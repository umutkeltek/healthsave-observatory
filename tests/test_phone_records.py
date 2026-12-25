"""Which older values one upload of Health Connect records replaces."""

from __future__ import annotations

import pytest
from storage.timescale.phone_records import SentRecord, record_and_part, sent_records


@pytest.mark.parametrize(
    ("record_id", "record", "part"),
    [
        ("abc", "abc", None),
        ("abc#0", "abc", 0),
        ("abc#17", "abc", 17),
        ("abc#", "abc#", None),
        ("abc#x", "abc#x", None),
        ("a#b#2", "a#b", 2),
        ("abc#²", "abc#²", None),
    ],
)
def test_the_record_and_its_part(record_id: str, record: str, part: int | None) -> None:
    assert record_and_part(record_id) == (record, part)


def test_a_whole_record_replaces_everything_it_was() -> None:
    held = sent_records(["n1#0", "n1#1", "n1#2"], last_batch=True)["n1"]
    assert held == SentRecord(0, 2, True)
    assert all(held.replaces(part) for part in (None, 0, 2, 3, 99))


def test_a_night_cut_by_the_size_of_an_upload_replaces_only_its_half() -> None:
    first = sent_records(["n0#0", "n1#0", "n1#1"], last_batch=False)
    assert first["n0"].complete
    assert [first["n1"].replaces(part) for part in (None, 0, 1, 2)] == [True, True, True, False]
    second = sent_records(["n1#2", "n1#3", "n2#0"], last_batch=True)["n1"]
    assert [second.replaces(part) for part in (None, 1, 2, 3, 4)] == [
        False,
        False,
        True,
        True,
        True,
    ]


def test_a_record_without_parts_replaces_its_former_stages() -> None:
    held = sent_records(["n1"], last_batch=True)["n1"]
    assert held.replaces(None) and held.replaces(5)


def test_an_upload_without_records_replaces_nothing() -> None:
    assert sent_records([], last_batch=False) == {}
