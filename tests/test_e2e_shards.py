"""The e2e suite runs on several CI runners; no file may fall between them."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from tests.e2e.shard_files import REPLAY_SECONDS, split

ROOT = Path(__file__).resolve().parents[1]
E2E = ROOT / "tests" / "e2e"
FILES = sorted(path.name for path in E2E.glob("test_*.py"))


@pytest.mark.parametrize("count", [1, 4, 5, 7])
def test_every_e2e_file_is_in_exactly_one_shard(count):
    seconds = json.loads((E2E / "seconds.json").read_text())
    shards = split(FILES, seconds, count, REPLAY_SECONDS)
    assert len(shards) == count
    assert sorted(name for shard in shards for name in shard) == FILES


def test_a_file_without_a_time_is_still_run():
    assert split(["test_new.py", "test_old.py"], {"test_old.py": 9.0}, 2) == [
        ["test_new.py"],
        ["test_old.py"],
    ]


def test_the_first_shard_gets_less_when_it_has_other_work():
    seconds = {"test_a.py": 5.0, "test_b.py": 4.0, "test_c.py": 3.0}
    assert split(list(seconds), seconds, 2, first=20.0)[0] == []


def test_the_long_files_that_fill_the_database_run_last():
    seconds = {"test_a.py": 90.0, "test_b.py": 8.0, "test_c.py": 20.0}
    assert split(list(seconds), seconds, 1) == [["test_b.py", "test_c.py", "test_a.py"]]


def test_ci_starts_every_shard():
    job = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]["e2e"]
    shards = job["strategy"]["matrix"]["shard"]
    assert shards == list(range(1, len(shards) + 1))
    commands = "\n".join(step.get("run", "") for step in job["steps"])
    assert "shard_files.py ${{ matrix.shard }} ${{ strategy.job-total }}" in commands
