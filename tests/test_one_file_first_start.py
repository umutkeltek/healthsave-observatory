"""The one-file install makes its own secrets once and keeps them.

No password is ever written in the Compose file, so what guards a person's
health data is what scripts/first_start.py makes on their server.
"""

from __future__ import annotations

import multiprocessing
import os
import re
import stat
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from scripts import first_start
from scripts.first_start import FirstStartError, Owner, hand_over, prepare_secrets, secret_files

ROOT = Path(__file__).resolve().parents[1]
ME = Owner(os.getuid(), os.getgid())
NAMES = {"db_password", "api_key", "token_encryption_key", "web_session_secret"}


def _values(folder: Path) -> dict[str, str]:
    return {name: (folder / name).read_text().strip() for name in NAMES}


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_the_first_start_makes_every_secret_and_each_server_gets_its_own(tmp_path) -> None:
    assert set(prepare_secrets(tmp_path / "a", ME, ME)) == NAMES
    prepare_secrets(tmp_path / "b", ME, ME)
    one, other = _values(tmp_path / "a"), _values(tmp_path / "b")
    assert len(set(one.values()) | set(other.values())) == 2 * len(NAMES)
    for name in NAMES - {"token_encryption_key"}:
        assert re.fullmatch(r"[0-9a-f]{64}", one[name]), name
    Fernet(one["token_encryption_key"].encode())


def test_a_second_start_and_an_update_keep_the_secrets(tmp_path) -> None:
    prepare_secrets(tmp_path, ME, ME)
    before = _values(tmp_path)
    assert prepare_secrets(tmp_path, ME, ME) == []
    assert _values(tmp_path) == before


def test_only_a_missing_secret_is_made(tmp_path) -> None:
    prepare_secrets(tmp_path, ME, ME)
    before = _values(tmp_path)
    (tmp_path / "web_session_secret").unlink()
    assert prepare_secrets(tmp_path, ME, ME) == ["web_session_secret"]
    after = _values(tmp_path)
    assert after.pop("web_session_secret") != before.pop("web_session_secret")
    assert after == before


def _start_together(folder: str, barrier, results) -> None:
    barrier.wait()
    made = prepare_secrets(Path(folder), ME, ME)
    results.put((made, _values(Path(folder))))


def test_two_starts_at_the_same_moment_end_with_the_same_secrets(tmp_path) -> None:
    context = multiprocessing.get_context("fork")
    for attempt in range(5):
        folder = tmp_path / str(attempt)
        barrier, results = context.Barrier(6), context.Queue()
        starts = [
            context.Process(target=_start_together, args=(str(folder), barrier, results))
            for _ in range(6)
        ]
        for start in starts:
            start.start()
        seen = [results.get(timeout=30) for _ in starts]
        for start in starts:
            start.join(timeout=30)
            assert start.exitcode == 0
        assert sorted(name for made, _ in seen for name in made) == sorted(NAMES)
        assert all(values == seen[0][1] for _, values in seen)


def test_an_empty_secret_stops_the_start_and_is_not_replaced(tmp_path) -> None:
    prepare_secrets(tmp_path, ME, ME)
    (tmp_path / "token_encryption_key").chmod(0o600)
    (tmp_path / "token_encryption_key").write_text("\n")
    with pytest.raises(FirstStartError, match="token_encryption_key is empty"):
        prepare_secrets(tmp_path, ME, ME)
    assert (tmp_path / "token_encryption_key").read_text() == "\n"


def test_half_a_secret_from_a_power_cut_is_not_used(tmp_path) -> None:
    (tmp_path / ".api_key.new").write_text("ab")
    prepare_secrets(tmp_path, ME, ME)
    assert len(_values(tmp_path)["api_key"]) == 64
    assert not list(tmp_path.glob("*.new"))


def test_a_secret_is_readable_only_by_the_containers_that_need_it(tmp_path) -> None:
    prepare_secrets(tmp_path, ME, ME)
    assert _mode(tmp_path) == 0o711
    assert {name: _mode(tmp_path / name) for name in NAMES} == {
        "db_password": 0o400,
        "api_key": 0o440,
        "token_encryption_key": 0o400,
        "web_session_secret": 0o400,
    }
    api, web = Owner(1000, 1000), Owner(10001, 10001)
    owners = {item.name: item.owner for item in secret_files(api, web)}
    assert owners == {
        "db_password": api,
        "api_key": Owner(1000, 10001),
        "token_encryption_key": api,
        "web_session_secret": web,
    }


def test_the_dashboard_owner_is_the_user_its_image_runs_as() -> None:
    dockerfile = (ROOT / "apps/web/Dockerfile").read_text()
    assert f"--uid {first_start.WEB_ID} appuser" in dockerfile


def _as_root(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(first_start.os, "geteuid", lambda: 0)
    monkeypatch.setattr(first_start.os, "chown", lambda *_: None)
    monkeypatch.setattr(first_start.os, "lchown", lambda *_: None)
    monkeypatch.setattr(
        first_start.pwd, "getpwnam", lambda _: type("P", (), {"pw_uid": 1000, "pw_gid": 1000})
    )
    for name in ("SECRETS_DIR", "WEB_DATA_DIR", "GENETICS_DIR"):
        folder = tmp_path / name.lower()
        folder.mkdir()
        monkeypatch.setattr(first_start, name, folder)


def test_the_output_names_the_secrets_and_never_shows_them(monkeypatch, tmp_path, capfd) -> None:
    _as_root(monkeypatch, tmp_path)
    assert first_start.main() == 0
    assert first_start.main() == 0
    out, err = capfd.readouterr()
    values = _values(tmp_path / "secrets_dir")
    for name, value in values.items():
        assert name in out
        for part in (value, value[:8], value[-8:]):
            assert part not in out + err, name
    assert "already has its secrets" in out
    assert _mode(tmp_path / "web_data_dir") == 0o700


def test_an_empty_secret_is_one_plain_sentence(monkeypatch, tmp_path, capfd) -> None:
    _as_root(monkeypatch, tmp_path)
    (tmp_path / "secrets_dir" / "api_key").write_text("")
    assert first_start.main() == 1
    err = capfd.readouterr().err
    assert err.startswith("error: ")
    assert "api_key is empty" in err


def test_a_disk_without_file_owners_is_named_as_the_reason(monkeypatch, tmp_path, capfd) -> None:
    _as_root(monkeypatch, tmp_path)

    def refuse(path, *_):
        raise PermissionError(1, "Operation not permitted", str(path))

    monkeypatch.setattr(first_start.os, "chown", refuse)
    assert first_start.main() == 1
    err = capfd.readouterr().err
    assert "Operation not permitted" in err
    assert "exFAT" in err


def test_the_step_says_so_when_it_is_not_root(monkeypatch, capfd) -> None:
    monkeypatch.setattr(first_start.os, "geteuid", lambda: 1000)
    assert first_start.main() == 1
    assert "has to run as root" in capfd.readouterr().err


def test_a_folder_changes_hands_without_following_links_out_of_it(monkeypatch, tmp_path) -> None:
    outside = tmp_path / "outside"
    outside.write_text("not ours")
    folder = tmp_path / "data"
    folder.mkdir()
    (folder / "web-auth.json").write_text("{}")
    (folder / "link").symlink_to(outside)
    given: list[Path] = []
    monkeypatch.setattr(first_start.os, "lchown", lambda path, *_: given.append(Path(path)))
    hand_over(folder, ME)
    assert given == []
    hand_over(folder, Owner(ME.uid + 1, ME.gid))
    assert set(given) == {folder, folder / "web-auth.json", folder / "link"}
    hand_over(tmp_path / "missing", ME)


def test_an_existing_install_never_replaces_a_lost_key(monkeypatch, tmp_path) -> None:
    _as_root(monkeypatch, tmp_path)
    assert first_start.main() == 0
    key = tmp_path / "secrets_dir/api_key"
    key.unlink()
    assert first_start.main() == 1
    assert not key.exists()


def test_loss_of_dashboard_volume_cannot_reopen_first_visit(monkeypatch, tmp_path) -> None:
    _as_root(monkeypatch, tmp_path)
    assert first_start.main() == 0
    (tmp_path / "web_data_dir").rename(tmp_path / "old")
    (tmp_path / "web_data_dir").mkdir()
    assert first_start.main() == 1
