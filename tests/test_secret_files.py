"""Secrets can come from files (``API_KEY_FILE`` and friends).

The one-file install (deploy/one-file/compose.yaml) has no ``.env``: its secrets
live in files the server made itself. A value given directly still wins, and a
file that is empty or cannot be read stops the start instead of leaving the
server without a password.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from runtime.secret_files import SecretFileError, database_url, secret

ROOT = Path(__file__).resolve().parents[1]
URL = "postgresql+asyncpg://healthsave@db:5432/healthsave"


@pytest.fixture(autouse=True)
def _no_secrets_in_the_environment(monkeypatch):
    for name in ("API_KEY", "DB_PASSWORD", "HDH_TOKEN_ENC_KEY", "HDH_KEYRING", "DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(f"{name}_FILE", raising=False)


def _file(tmp_path: Path, content: str) -> str:
    path = tmp_path / "secret"
    path.write_text(content)
    return str(path)


def test_the_file_is_read_without_its_line_end(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("API_KEY_FILE", _file(tmp_path, "from-the-file\n"))
    assert secret("API_KEY") == "from-the-file"


def test_a_value_given_directly_wins_over_the_file(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("API_KEY", "given")
    monkeypatch.setenv("API_KEY_FILE", str(tmp_path / "missing"))
    assert secret("API_KEY") == "given"


def test_an_empty_value_counts_as_not_given(monkeypatch, tmp_path) -> None:
    # Compose passes an unset setting as "".
    monkeypatch.setenv("API_KEY", "")
    monkeypatch.setenv("API_KEY_FILE", _file(tmp_path, "from-the-file"))
    assert secret("API_KEY") == "from-the-file"


def test_neither_value_nor_file_is_no_secret(monkeypatch) -> None:
    assert secret("API_KEY") == ""
    monkeypatch.setenv("API_KEY_FILE", "")
    assert secret("API_KEY") == ""


@pytest.mark.parametrize("content", ["", " \n"])
def test_an_empty_file_is_an_error_and_not_an_empty_secret(monkeypatch, tmp_path, content) -> None:
    path = _file(tmp_path, content)
    monkeypatch.setenv("API_KEY_FILE", path)
    with pytest.raises(SecretFileError, match="API_KEY_FILE.*is empty") as caught:
        secret("API_KEY")
    assert path in str(caught.value)


def test_a_missing_file_is_an_error(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("API_KEY_FILE", str(tmp_path / "missing"))
    with pytest.raises(SecretFileError, match="API_KEY_FILE.*cannot be read"):
        secret("API_KEY")


def test_a_file_that_is_not_text_is_an_error_without_its_content(monkeypatch, tmp_path) -> None:
    path = tmp_path / "secret"
    path.write_bytes(b"half-a-secret\xff")
    monkeypatch.setenv("API_KEY_FILE", str(path))
    with pytest.raises(SecretFileError) as caught:
        secret("API_KEY")
    assert "half-a-secret" not in str(caught.value)
    assert caught.value.__cause__ is None


def test_the_database_address_gets_its_password_from_the_file(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("DB_PASSWORD_FILE", _file(tmp_path, "p@ss/word\n"))
    assert database_url() == "postgresql+asyncpg://healthsave:p%40ss%2Fword@db:5432/healthsave"


def test_a_database_address_with_a_password_stays_as_it_is(monkeypatch, tmp_path) -> None:
    given = "postgresql+asyncpg://healthsave:given@db:5432/healthsave"
    monkeypatch.setenv("DATABASE_URL", given)
    monkeypatch.setenv("DB_PASSWORD_FILE", str(tmp_path / "missing"))
    assert database_url() == given


def test_a_database_address_without_any_password_stays_as_it_is(monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", URL)
    assert database_url() == URL
    monkeypatch.delenv("DATABASE_URL")
    assert database_url() == ""


def test_the_encryption_key_can_come_from_a_file(monkeypatch, tmp_path) -> None:
    from auth import encryption, keyring

    key = encryption.generate_key()
    monkeypatch.setenv("HDH_TOKEN_ENC_KEY_FILE", _file(tmp_path, key))
    encryption._fernet_from_env.cache_clear()
    keyring._keyring_from_env.cache_clear()
    try:
        assert encryption.decrypt(encryption.encrypt("token"), key=key) == "token"
        assert keyring.active_key_version() == keyring.LEGACY_KEY_VERSION
        sealed = keyring.seal("provider key")
        assert encryption.decrypt(sealed.ciphertext, key=key) == "provider key"
    finally:
        encryption._fernet_from_env.cache_clear()
        keyring._keyring_from_env.cache_clear()


def _start(module: str, **settings: str) -> subprocess.CompletedProcess[str]:
    path = os.pathsep.join(
        str(ROOT / part) for part in ("apps/api", "apps/worker", "packages/py", ".")
    )
    return subprocess.run(
        [sys.executable, "-c", f"import {module}"],
        cwd=ROOT,
        env={"PATH": os.environ["PATH"], "PYTHONPATH": path, **settings},
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.mark.parametrize("name", ["API_KEY", "DB_PASSWORD", "HDH_TOKEN_ENC_KEY"])
@pytest.mark.parametrize("module", ["server", "worker.main"])
def test_the_server_does_not_start_with_an_empty_secret_file(tmp_path, module, name) -> None:
    done = _start(
        module, DATABASE_URL=URL, ALLOW_NO_AUTH="true", **{f"{name}_FILE": _file(tmp_path, "")}
    )
    assert done.returncode != 0
    assert f"{name}_FILE" in done.stderr
    assert "is empty" in done.stderr
    assert "Traceback" not in done.stderr


def test_the_server_asks_for_the_key_that_is_in_the_file(tmp_path) -> None:
    done = _start(
        "server.api.deps as d; assert d.API_KEY == 'from-the-file'",
        DATABASE_URL=URL,
        API_KEY_FILE=_file(tmp_path, "from-the-file\n"),
    )
    assert done.returncode == 0, done.stderr


def test_migrate_says_which_secret_file_is_wrong(tmp_path) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "scripts.migrate"],
        cwd=ROOT,
        env={
            "PATH": os.environ["PATH"],
            "PYTHONPATH": str(ROOT / "packages/py"),
            "DATABASE_URL": URL,
            "DB_PASSWORD_FILE": _file(tmp_path, ""),
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 1
    assert done.stderr.startswith("error: DB_PASSWORD_FILE")
    assert "Traceback" not in done.stderr


def test_server_uses_password_in_direct_url_before_file(tmp_path) -> None:
    done = _start(
        "server",
        DATABASE_URL="postgresql+asyncpg://healthsave:given@db:5432/healthsave",
        DB_PASSWORD_FILE=str(tmp_path / "missing"),
    )
    assert done.returncode == 0, done.stderr
