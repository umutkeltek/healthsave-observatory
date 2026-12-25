"""Split the e2e test files over CI runners: ``python tests/e2e/shard_files.py 1 5``.

Prints the files of one shard. Every ``test_*.py`` here is in exactly one shard;
``seconds.json`` holds measured times and only decides which one, and in which order. A
file without a time counts as an average one, so a new file needs no entry.

The short files run first. All files of a shard share one database, and some tests run a
command over all of it: 8 seconds in an empty one, 125 after the long files filled it.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
# Shard 1 also replays 30 daily syncs (ci.yml), which takes this long.
REPLAY_SECONDS = 31.0


def split(
    files: list[str], seconds: dict[str, float], count: int, first: float = 0.0
) -> list[list[str]]:
    """The longest file first, always onto the shard with the least work.

    ``first`` is the time shard 1 needs for something else.
    """
    known = [seconds[name] for name in files if name in seconds]
    usual = sum(known) / len(known) if known else 1.0
    shards: list[list[str]] = [[] for _ in range(count)]
    load = [first] + [0.0] * (count - 1)
    for name in sorted(files, key=lambda name: (-seconds.get(name, usual), name)):
        lightest = load.index(min(load))
        shards[lightest].append(name)
        load[lightest] += seconds.get(name, usual)
    return [sorted(shard, key=lambda name: (seconds.get(name, usual), name)) for shard in shards]


def main(index: int, count: int) -> None:
    if not 1 <= index <= count:
        raise SystemExit(f"shard {index} of {count} does not exist")
    files = sorted(path.name for path in HERE.glob("test_*.py"))
    seconds = json.loads((HERE / "seconds.json").read_text())
    for name in split(files, seconds, count, REPLAY_SECONDS)[index - 1]:
        print(f"tests/e2e/{name}")


if __name__ == "__main__":
    main(int(sys.argv[1]), int(sys.argv[2]))
