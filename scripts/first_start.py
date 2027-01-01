"""First step of the one-file install (deploy/one-file/compose.yaml).

Runs before the database on every ``docker compose up`` and ends right away. It
makes this server's own secrets when there are none yet, keeps the ones that
exist, and gives the data folders to the users the other containers run as:
Docker creates a missing folder as root, and the server and the dashboard do
not run as root. That is why this one step does.

It never writes a secret to its output.

Exit codes:

  0  the secrets and folders are ready
  1  they are not; the reason is one sentence on stderr
"""

from __future__ import annotations

import fcntl
import os
import pwd
import secrets
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

SECRETS_DIR = Path("/secrets")
WEB_DATA_DIR = Path("/app/data")
GENETICS_DIR = Path("/app/genetics")

# The user the dashboard's image runs as (apps/web/Dockerfile).
WEB_ID = 10001


class FirstStartError(RuntimeError):
    """The secrets or folders cannot be made ready."""


@dataclass(frozen=True)
class Owner:
    uid: int
    gid: int


def _new_encryption_key() -> str:
    from auth.encryption import generate_key

    return generate_key()


def _new_secret() -> str:
    return secrets.token_hex(32)


@dataclass(frozen=True)
class SecretFile:
    name: str
    make: Callable[[], str]
    owner: Owner
    mode: int


def secret_files(api: Owner, web: Owner) -> tuple[SecretFile, ...]:
    """Each secret, readable only by the containers that need it.

    The database reads its password as root before it changes to its own user.
    The API key is the one secret two images share: the server owns the file and
    the dashboard reads it through the file's group.
    """
    return (
        SecretFile("db_password", _new_secret, api, 0o400),
        SecretFile("api_key", _new_secret, Owner(api.uid, web.gid), 0o440),
        SecretFile("token_encryption_key", _new_encryption_key, api, 0o400),
        SecretFile("web_session_secret", _new_secret, web, 0o400),
    )


@contextmanager
def _only_one_at_a_time(folder: Path) -> Iterator[None]:
    handle = os.open(folder / ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield
    finally:
        os.close(handle)


def _write(path: Path, value: str, owner: Owner, mode: int) -> None:
    """Complete or not at all: a power cut must not leave half a secret behind."""
    unfinished = path.with_name(f".{path.name}.new")
    unfinished.unlink(missing_ok=True)
    handle = os.open(unfinished, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as file:
        file.write(value + "\n")
        file.flush()
        os.fsync(file.fileno())
    os.chown(unfinished, owner.uid, owner.gid)
    unfinished.chmod(mode)
    unfinished.replace(path)
    folder = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


def prepare_secrets(folder: Path, api: Owner, web: Owner, data: Path | None = None) -> list[str]:
    """Make the secrets that are missing; returns their names, never their values."""
    folder.mkdir(parents=True, exist_ok=True)
    # The other containers may open the files they are allowed to, not list the folder.
    folder.chmod(0o711)
    made: list[str] = []
    with _only_one_at_a_time(folder):
        marker = folder / ".installed"
        if data is not None:
            dashboard = data / ".installed"
            if (marker.exists() or dashboard.exists()) and (
                not marker.is_file()
                or not dashboard.is_file()
                or not marker.read_bytes()
                or marker.read_bytes() != dashboard.read_bytes()
                or any(not (folder / item.name).is_file() for item in secret_files(api, web))
            ):
                raise FirstStartError(
                    "Missing or mismatched installation files. "
                    "Restore all volumes from the same backup."
                )
        for item in secret_files(api, web):
            path = folder / item.name
            if path.is_symlink():
                raise FirstStartError(f"{path} must be a regular file.")
            if path.exists():
                if not path.read_text(encoding="utf-8").strip():
                    raise FirstStartError(
                        f"{path} is empty. Put it back from a backup. A new one would lock out "
                        "what already uses the old one, so none is made."
                    )
                # A restored file belongs to whoever unpacked it.
                os.chown(path, item.owner.uid, item.owner.gid)
                path.chmod(item.mode)
                continue
            _write(path, item.make(), item.owner, item.mode)
            made.append(item.name)
        if data is not None and not marker.exists():
            installation = secrets.token_hex(16)
            _write(dashboard, installation, web, 0o400)
            _write(marker, installation, Owner(os.geteuid(), os.getegid()), 0o400)
    return made


def hand_over(folder: Path, owner: Owner) -> None:
    """Give a data folder and what is in it to the user that writes there."""
    if not folder.is_dir():
        return
    for path in (folder, *folder.rglob("*")):
        now = path.lstat()
        if (now.st_uid, now.st_gid) != (owner.uid, owner.gid):
            os.lchown(path, owner.uid, owner.gid)


def main() -> int:
    if os.geteuid() != 0:
        print(
            'error: this step has to run as root (user: "0:0" in the Compose file). '
            "It ends right after it has prepared the folders.",
            file=sys.stderr,
        )
        return 1
    server = pwd.getpwnam("appuser")
    api = Owner(server.pw_uid, server.pw_gid)
    web = Owner(WEB_ID, WEB_ID)
    try:
        made = prepare_secrets(SECRETS_DIR, api, web, WEB_DATA_DIR)
        hand_over(GENETICS_DIR, api)
        hand_over(WEB_DATA_DIR, web)
        if WEB_DATA_DIR.is_dir():
            WEB_DATA_DIR.chmod(0o700)
    except FirstStartError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except UnicodeDecodeError:
        print("error: a secret is not text. Restore it from a backup.", file=sys.stderr)
        return 1
    except OSError as exc:
        print(
            f"error: {exc.filename or SECRETS_DIR} cannot be prepared ({exc.strerror}). "
            "Keep this app's folders on a disk of this server that supports Linux file "
            "owners, not on a network share or a FAT/exFAT disk.",
            file=sys.stderr,
        )
        return 1
    if made:
        print(f"Made this server's own secrets: {', '.join(made)}.")
    else:
        print("This server already has its secrets; they stay as they are.")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
