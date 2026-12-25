"""Made-up phones with random deletions: what is left equals a phone that never had them.

One person's phone sends records, corrects some, deletes some and enters a few of them
again. The other's phone sends the same uploads without the records that are deleted later
on. Every stored row must be the same for both.
"""

from __future__ import annotations

import asyncio
import random
from datetime import datetime, timedelta
from uuid import uuid4

from tests.e2e.test_android_deletions_e2e import SEEN, _delete, _from_another_phone
from tests.e2e.test_android_numbers_e2e import (
    FIT,
    NIGHT,
    NOON,
    SAMSUNG,
    _in_a_row,
    _reading,
    _z,
    pytestmark,  # noqa: F401
)
from tests.e2e.test_android_random_e2e import FIRST, PHONES, STAGES, _as_if, _differences, _Phone

READINGS = {
    "step_count": (10, 4000),
    "active_energy_burned": (10, 900),
    "flights_climbed": (1, 5000),
    "body_mass": (40, 140),
    "oxygen_saturation": (70, 100),
    "heart_rate": (40, 190),
}


def _records(dice: random.Random, app: str) -> list[tuple[str, str, list[dict]]]:
    """Records of one round: metric, id, samples."""
    short, found = app[-3:], []
    for metric, (low, high) in READINGS.items():
        for number in range(4):
            if dice.random() < 0.5:
                continue
            name = f"{metric[:4]}-{short}-{number}"
            at = NOON + timedelta(hours=dice.randint(-14, 14), seconds=dice.randint(0, 3000))
            if metric == "heart_rate":
                beats = range(dice.randint(1, 4))
                samples = [
                    _reading(at + timedelta(minutes=i), dice.randint(low, high), f"{name}#{i}")
                    for i in beats
                ]
            else:
                samples = [_reading(at, dice.randint(low * 8, high * 8) / 8, name)]
            found.append((metric, name, samples))
    for number in range(2):
        if dice.random() < 0.6:
            start = NIGHT + timedelta(days=number, minutes=dice.choice([0, 15, -30]))
            parts = [
                (dice.choice([0.5, 1, 2]), dice.choice(STAGES)) for _ in range(dice.randint(1, 6))
            ]
            name = f"n-{short}-{number}"
            found.append(("sleep_analysis", name, _in_a_row(name, start, parts)))
        if dice.random() < 0.4:
            # Two that begin in the same second share one row in the older table.
            start = NOON + timedelta(hours=number * 3, seconds=dice.randint(0, 3599))
            minutes = dice.randint(10, 90)
            name = f"w-{short}-{number}"
            run = {
                "name": dice.choice(["Running", "Walking"]),
                "start": _z(start),
                "end": _z(start + timedelta(minutes=minutes)),
                "duration": minutes * 60,
                "provider_object_id": name,
            }
            found.append(("workouts", name, [run]))
    return found


def _rounds(seed: int) -> list[dict]:
    """What is sent in each round, and what is deleted after it."""
    dice = random.Random(seed)  # noqa: S311
    last = dice.randint(2, 4)
    known: dict[tuple[str, str], str] = {}
    rounds = []
    for place in range(last + 1):
        sent = [(app, *record) for app in (FIT, SAMSUNG) for record in _records(dice, app)]
        if place == last:
            # Another record with the same reading, which is not corrected any more.
            for _, metric, name, samples in list(sent):
                if metric in READINGS and metric != "heart_rate" and dice.random() < 0.4:
                    twin = {**samples[0], "provider_object_id": f"twin-{name}"}
                    other = dice.choice([FIT, SAMSUNG])
                    sent.append((other, metric, f"twin-{name}", [twin]))
        known.update({(metric, name): app for app, metric, name, _ in sent})
        chance = dice.choice([0, 0.2, 0.7]) if place < last else 0.4
        rounds.append(
            {
                "sent": sent,
                "deleted": [record for record in sorted(known) if dice.random() < chance],
                "too_old": [record for record in sorted(known) if dice.random() < 0.05],
            }
        )
    return rounds


def _on_two_phones(rounds: list[dict], seed: int) -> set[tuple[str, str]]:
    dice = random.Random(seed + 9000)  # noqa: S311
    if seed % 3:
        return set()
    return {
        (metric, name)
        for app, metric, name, _ in rounds[0]["sent"]
        if app == SAMSUNG and dice.random() < 0.3
    }


async def _send(person: _Phone, rounds: list[dict], both: set, *, deletes: bool) -> None:
    second = str(uuid4())
    for place, one in enumerate(rounds):
        gone = {record for later in rounds[place:] for record in later["deleted"]} - both
        uploads: dict[tuple[str, str], list[dict]] = {}
        for app, metric, name, samples in one["sent"]:
            # The order counts: a reading that two records share belongs to the later upload.
            upload = uploads.setdefault((metric, app), [])
            if deletes or (metric, name) not in gone:
                upload.extend(samples)
            if not place and (metric, name) in both:
                await _from_another_phone(person, second, metric, samples)
        for (metric, app), samples in uploads.items():
            if samples:
                await person.android(metric, samples, app=app)
        if not deletes:
            continue
        seen = SEEN + timedelta(minutes=place)
        for metric in sorted({metric for metric, _ in one["deleted"] + one["too_old"]}):
            names = [name for kind, name in one["deleted"] if kind == metric]
            old = [n for kind, n in one["too_old"] if kind == metric and n not in names]
            for records, line in ((names, seen), (old, NOON + timedelta(days=400 + place))):
                if records:
                    await _delete_in_the_end(person, metric, records, line)


async def _delete_in_the_end(
    person: _Phone, metric: str, records: list[str], line: datetime
) -> None:
    """Many phones at once: the server reads their uploads first, and the phone asks again."""
    for _ in range(100):
        answer = await _delete(person, metric, *records, only_from=line)
        if answer["received"]:
            assert answer["received"] == len(records)
            return
        await asyncio.sleep(1)
    raise AssertionError(f"never answered: {metric} {records}")


async def test_deleted_records_leave_no_trace() -> None:
    few = asyncio.Semaphore(6)
    pairs = []
    for seed in range(FIRST, FIRST + PHONES):
        phone, never = _Phone(), _Phone()
        never.phone = phone.phone
        await phone.add()
        await never.add()
        rounds = _rounds(seed)
        pairs.append((seed, phone, never, rounds, _on_two_phones(rounds, seed)))

    async def limited(work):
        async with few:
            return await work

    try:
        await asyncio.gather(
            *(limited(_send(p, r, both, deletes=True)) for _, p, _, r, both in pairs),
            *(limited(_send(n, r, both, deletes=False)) for _, _, n, r, both in pairs),
        )
        wrong = []
        for seed, phone, never, _, _ in pairs:
            wanted = _as_if(await never.everything(), never, phone)
            for line in _differences(await phone.everything(), wanted):
                wrong.append(f"phone {seed}: {line}")
        assert not wrong, f"{len(wrong)} differences\n" + "\n".join(w[:900] for w in wrong[:12])
    finally:
        for _, phone, never, _, _ in pairs:
            await phone.leave()
            await never.leave()
