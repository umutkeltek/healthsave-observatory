"""Made-up phones with random corrections: repaired numbers equal live numbers.

Each phone sends the same uploads twice, for two people. One person's server is
the new version all the time. The other's was an older one for some rounds, and
is then repaired. Every stored row must be the same for both.

Some of the people have an iPhone too. Under another name it changes nothing. Under the
name of the Android phone, every row stays as the older server wrote it.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
from collections import Counter
from datetime import datetime, timedelta
from uuid import UUID

from tests.e2e.test_android_numbers_e2e import (
    FIT,
    NIGHT,
    NOON,
    SAMSUNG,
    _back_to_before,
    _in_a_row,
    _Person,
    _reading,
    _settle_older_uploads,
    _z,
    pytestmark,  # noqa: F401
)

PHONES = int(os.getenv("E2E_RANDOM_PHONES", "8"))
FIRST = int(os.getenv("E2E_RANDOM_FIRST", "0"))
NO_IPHONE, OTHER_NAME, SAME_NAME, SAME_NAME_LATER = range(4)
STAGES = ["Core", "Deep", "REM", "Awake", "Asleep"]
READINGS = {
    "step_count": [100, 250, 900, 4000],
    "active_energy_burned": [40, 80, 300],
    "distance_walking_running": [300, 1200],
    "flights_climbed": [1, 3, 9],
    "body_mass": [70, 71, 72.5],
    "oxygen_saturation": [95, 96, 97],
}
DAY_COLUMNS = {
    "step_count": "steps",
    "active_energy_burned": "active_calories",
    "distance_walking_running": "distance_m",
    "flights_climbed": "floors_climbed",
}


class _Phone(_Person):
    async def post(self, body: dict, path: str = "/api/apple/batch") -> dict:
        """Several new phones in one second can be told to try again, and do."""
        for _ in range(8):
            try:
                return await super().post(body, path)
            except AssertionError as refused:
                if "Internal Server Error" not in str(refused):
                    raise
                await asyncio.sleep(random.random())  # noqa: S311
        raise AssertionError("refused eight times")


def _rounds(seed: int) -> list[list[tuple[str, list[dict], int, int, str]]]:
    dice = random.Random(seed)  # noqa: S311
    records: dict[tuple[str, str], dict] = {}
    rounds = []
    for _ in range(dice.randint(3, 7)):
        uploads = []
        for app in (FIT, SAMSUNG):
            short = app[-3:]
            for metric, values in READINGS.items():
                samples = []
                for number in range(3):
                    if dice.random() < 0.5:
                        continue
                    name = f"{metric[:4]}-{short}-{number}"
                    known = records.get((metric, name))
                    at = known["at"] if known else NOON + timedelta(hours=dice.randint(-14, 14))
                    if known and dice.random() < 0.25:
                        at += timedelta(minutes=dice.choice([-720, -10, 10, 720]))
                    value = known["value"] if known else dice.choice(values)
                    if known and dice.random() < 0.6:
                        value = dice.choice(values)
                    records[(metric, name)] = {"at": at, "value": value}
                    samples.append(_reading(at, value, name))
                    if dice.random() < 0.05:
                        samples.append(_reading(at, dice.choice(values), name))
                if samples:
                    uploads.append((metric, samples, 0, 1, app))
            if dice.random() < 0.6:
                night = f"n-{short}-{dice.randint(0, 1)}"
                start = NIGHT + timedelta(
                    days=int(night[-1]), minutes=dice.choice([0, 0, 0, 15, -30])
                )
                parts = [
                    (dice.choice([0.5, 1, 2]), dice.choice(STAGES))
                    for _ in range(dice.randint(1, 6))
                ]
                samples = _in_a_row(night, start, parts)
                cut = dice.randint(1, len(samples))
                halves = [samples[:cut], samples[cut:]] if cut < len(samples) else [samples]
                for place, half in enumerate(halves):
                    uploads.append(("sleep_analysis", half, place, len(halves), app))
            if dice.random() < 0.4:
                start = NOON + timedelta(minutes=dice.choice([0, 20, 40]))
                minutes = dice.choice([20, 30, 45])
                run = {
                    "name": dice.choice(["Running", "Walking"]),
                    "start": _z(start),
                    "end": _z(start + timedelta(minutes=minutes)),
                    "duration": minutes * 60,
                    "provider_object_id": f"w-{short}-{dice.randint(0, 1)}",
                }
                uploads.append(("workouts", [run], 0, 1, app))
        if uploads and dice.random() < 0.3:
            uploads.append(dice.choice(uploads))
        rounds.append(uploads)
    return rounds


def _add_an_iphone(rounds: list, seed: int) -> None:
    """Uploads of an iPhone, with ids or without: in the first round or in a later one too."""
    kind = seed % 4
    dice = random.Random(seed + 5000)  # noqa: S311
    source = f"Watch {seed}" if kind == OTHER_NAME else None

    def sent(sample: dict) -> dict:
        named = {"uuid": str(UUID(int=dice.getrandbits(128)))} if seed // 4 % 2 else {}
        kept = {key: value for key, value in sample.items() if key != "provider_object_id"}
        return {**kept, **named, **({"source": source} if source else {})}

    places = [0] if kind == SAME_NAME else sorted(dice.sample(range(1, len(rounds)), 2))
    for place in places:
        uploads = []
        for metric, values in READINGS.items():
            at = [NOON + timedelta(hours=dice.randint(-14, 14)) for _ in range(3)]
            samples = [sent(_reading(moment, dice.choice(values), "")) for moment in at]
            uploads.append((metric, samples, 0, 1, None))
        start = NIGHT + timedelta(minutes=dice.choice([0, 0, 15]))
        parts = [(dice.choice([0.5, 1, 2]), dice.choice(STAGES)) for _ in range(4)]
        night = [sent(stage) for stage in _in_a_row("", start, parts)]
        uploads.append(("sleep_analysis", night, 0, 1, None))
        rounds[place][:0] = uploads


def _has_an_iphone(rounds: list) -> bool:
    return any(app is None for uploads in rounds for *_, app in uploads)


def _sent_by_both(rounds: list) -> set[tuple[str, datetime, float]]:
    """The readings that another device sent with the same number for the same moment.

    Without ids the server keeps one value for both, in the name of the one that came last.
    What it can still know of the phone's reading depends on when it looks, so a repaired
    server and a live one can differ here, in two ways. The changelog names this limit.
    Every other number has to be the same.
    """
    sent: dict[bool, set] = {True: set(), False: set()}
    for uploads in rounds:
        for metric, samples, _, _, app in uploads:
            if metric in READINGS:
                sent[app is None].update(
                    (metric, datetime.fromisoformat(s["date"]), float(s["qty"])) for s in samples
                )
    return sent[True] & sent[False]


def _lost_from_the_iphone(rounds: list, rows: dict) -> list[str]:
    """Readings of the iPhone, without an id, that no page shows any more."""
    shown = {(start, value) for _, start, _, value, _ in rows["values"]}
    sent = {
        (datetime.fromisoformat(s["date"]), float(s["qty"]))
        for uploads in rounds
        for metric, samples, _, _, app in uploads
        if app is None and metric in READINGS
        for s in samples
    }
    return [f"lost from the iPhone {reading}" for reading in sorted(sent - shown)]


def _without_day_totals(rows: dict, both: set) -> dict:
    """A total made before the other device came has the reading in it, a later one has not."""
    cells = {(DAY_COLUMNS[m], at.date().isoformat()) for m, at, _ in both if m in DAY_COLUMNS}
    days = []
    for (row,) in rows["daily_activity"]:
        day = json.loads(row)
        for column, at in cells:
            if day["date"] == at:
                day[column] = None
        if any(day[column] is not None for column in DAY_COLUMNS.values()):
            days.append((json.dumps(day),))
    return {**rows, "daily_activity": days}


def _without_left_over(rows: dict, live: dict, both: set) -> dict:
    """The phone moved its reading before the other device sent the same one.

    The repair cannot know that the phone had it too, and the phone's row stays, as in
    1.9.6. A row less than the live server has is always a fault.
    """
    kept = dict(rows)
    for table in ("quantity_samples", "blood_oxygen"):
        left = Counter(rows[table]) - Counter(live[table])
        kept[table] = []
        for row in rows[table]:
            stored = json.loads(row[0])
            metric = stored.get("metric_name", "oxygen_saturation")
            value = float(stored["value"] if "value" in stored else stored["spo2_pct"])
            if left[row] and (metric, datetime.fromisoformat(stored["time"]), value) in both:
                left[row] -= 1
            else:
                kept[table].append(row)
    return kept


async def _send(person: _Person, rounds: list) -> None:
    for uploads in rounds:
        for metric, samples, batch, of, app in uploads:
            if app is None:
                await person.iphone(metric, samples)
            else:
                await person.android(metric, samples, batch=batch, of=of, app=app)


def _as_if(rows: dict, now: _Person, person: _Person) -> dict:
    return {
        table: [
            tuple(
                v.replace(str(now.owner), str(person.owner)) if isinstance(v, str) else v
                for v in row
            )
            for row in found
        ]
        for table, found in rows.items()
    }


def _differences(found: dict, wanted: dict) -> list[str]:
    return [
        f"{table}: too many {sorted(set(map(str, found[table])) - set(map(str, rows)))[:2]} "
        f"missing {sorted(set(map(str, rows)) - set(map(str, found[table])))[:2]} "
        f"count {len(found[table])} for {len(rows)}"
        for table, rows in wanted.items()
        if sorted(map(str, found[table])) != sorted(map(str, rows))
    ]


async def test_repaired_numbers_equal_live_numbers() -> None:
    few = asyncio.Semaphore(6)
    pairs = []
    shared_before = set()
    sent_by_both = {}
    for seed in range(FIRST, FIRST + PHONES):
        live, repaired = _Phone(), _Phone()
        repaired.phone = live.phone
        await live.add()
        await repaired.add()
        rounds = _rounds(seed)
        if seed % 4 != NO_IPHONE:
            _add_an_iphone(rounds, seed)
        without_ids = seed % 4 == OTHER_NAME and not seed // 4 % 2
        sent_by_both[seed] = _sent_by_both(rounds) if without_ids else set()
        later = random.Random(-seed - 1).choice([0, 0, 1, 2])  # noqa: S311
        first = rounds[: len(rounds) - later]
        # A name that was settled first and used by an iPhone afterwards keeps what was
        # settled. So the wanted rows are those of an older server, if the iPhone was there
        # before the repair. If it only comes after it, the Android phone had the name for
        # itself until then: its records are settled, on both sides.
        if seed % 4 in (SAME_NAME, SAME_NAME_LATER) and _has_an_iphone(first):
            shared_before.add(seed)
        live.older_server = seed % 4 == SAME_NAME_LATER and seed in shared_before
        pairs.append((seed, live, repaired, first, rounds))

    async def limited(work):
        async with few:
            return await work

    async def compare(step: str) -> list[str]:
        wrong = []
        for seed, live, repaired, first, rounds in pairs:
            both = sent_by_both[seed]
            if seed % 4 == OTHER_NAME:
                sent = rounds if step == "later uploads" else first
                for one in (live, repaired):
                    lost = _lost_from_the_iphone(sent, await one.everything())
                    wrong += [f"phone {seed}, {step}: {line}" for line in lost]
            wanted = _without_day_totals(_as_if(await live.everything(), live, repaired), both)
            found = _without_day_totals(await repaired.everything(), both)
            found = _without_left_over(found, wanted, both)
            for line in _differences(found, wanted):
                wrong.append(f"phone {seed}, {step}: {line}")
        return wrong

    try:
        for _, _, repaired, _, _ in pairs:
            repaired.older_server = True
        await asyncio.gather(
            *(limited(_send(live, first)) for _, live, _, first, _ in pairs),
            *(limited(_send(repaired, first)) for _, _, repaired, first, _ in pairs),
        )
        before = {seed: await repaired.everything() for seed, _, repaired, _, _ in pairs}
        assert (await _settle_older_uploads()).skipped == 0
        wrong = await compare("repaired")
        for seed, _, repaired, _, _ in pairs:
            changed = _differences(await repaired.everything(), before[seed])
            if seed in shared_before:
                wrong += [f"phone {seed}, not as before: {line}" for line in changed]

        await _back_to_before(pairs[0][2])
        for seed, _, repaired, _, _ in pairs:
            for line in _differences(await repaired.everything(), before[seed]):
                wrong.append(f"phone {seed}, put back: {line}")
        for _ in range(3):
            cut_off = asyncio.create_task(_settle_older_uploads())
            await asyncio.sleep(0.4)
            cut_off.cancel()
            await asyncio.gather(cut_off, return_exceptions=True)
        two_servers = await asyncio.gather(_settle_older_uploads(), _settle_older_uploads())
        assert [settled.skipped for settled in two_servers] == [0, 0]
        wrong += await compare("repaired again")

        for _, _, repaired, _, _ in pairs:
            repaired.older_server = False
        await asyncio.gather(
            *(limited(_send(p, a[len(f) :])) for _, live, rep, f, a in pairs for p in (live, rep))
        )
        wrong += await compare("later uploads")
        assert not wrong, f"{len(wrong)} differences\n" + "\n".join(w[:900] for w in wrong[:12])
    finally:
        for _, live, repaired, _, _ in pairs:
            await live.leave()
            await repaired.leave()
