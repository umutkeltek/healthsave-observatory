"""Secrets that live in files: ``API_KEY_FILE=/secrets/api_key``.

Any secret setting ``NAME`` can be given as ``NAME_FILE``, the path of a file
that holds it, the way the Postgres image takes ``POSTGRES_PASSWORD_FILE``. A
value given directly wins. A file that is named but empty or unreadable is an
error, never "no secret": without an API key this server would be open.
"""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

FILE_SECRETS = ("API_KEY", "HDH_TOKEN_ENC_KEY")


class SecretFileError(RuntimeError):
    """A ``NAME_FILE`` setting points to a file that holds no usable secret."""


def secret(name: str) -> str:
    """The secret ``name``, given directly or in the file ``name_FILE`` names; "" if neither."""
    given = os.environ.get(name, "")
    if given:
        return given
    path = os.environ.get(f"{name}_FILE", "")
    if not path:
        return ""
    # "from None": a decoding error carries the bytes it stumbled over.
    try:
        value = Path(path).read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise SecretFileError(
            f"{name}_FILE points to {path}, and that file cannot be read ({exc.strerror})."
        ) from None
    except UnicodeDecodeError:
        raise SecretFileError(
            f"{name}_FILE points to {path}, and that file cannot be read (it is not text)."
        ) from None
    if not value:
        raise SecretFileError(
            f"{name}_FILE points to {path}, and that file is empty. "
            "Put the secret back from a backup; nothing starts without it."
        )
    return value


def database_url() -> str:
    """``DATABASE_URL``, with the password from ``DB_PASSWORD_FILE`` when the address has none."""
    url = os.environ.get("DATABASE_URL", "")
    parts = urlsplit(url)
    user, at, host = parts.netloc.rpartition("@")
    if not at or ":" in user:
        return url
    password = secret("DB_PASSWORD")
    if not password:
        return url
    return urlunsplit(parts._replace(netloc=f"{user}:{quote(password, safe='')}@{host}"))


def checked_database_url() -> str:
    """End the process with one plain sentence when a secret file is empty or unreadable."""
    try:
        for name in FILE_SECRETS:
            secret(name)
        return database_url()
    except SecretFileError as exc:
        raise SystemExit(f"error: {exc}") from None
