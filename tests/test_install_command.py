"""The one command a stranger pastes: what install.sh does with its flags and stops."""

from __future__ import annotations

import os
import pty
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_first_hour import DENIED, STOPPED, _docker_says, _linux, _no_docker_path
from tests.test_healthsave_cli import _read_until
from tests.test_healthsave_lan import CLOSED, FAKE_DOCKER, SERVICES, _bound
from tests.test_healthsave_pairing import _env_value, _fake
from tests.test_install_script import _git

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = (ROOT / "install.sh").read_text(encoding="utf-8")

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="git is required")

# Writes down how it was called. "setup --help" names --lan only in new releases.
STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "__LOG__"
cd "$(dirname "$0")"
case "$*" in
  "setup --help") echo "__HELP__" ;;
  "setup basic --no-input") echo "progress is ${COMPOSE_PROGRESS:-loud}" ;;
  onboard) if [ -t 0 ]; then echo "the menu has a terminal"; fi ;;
esac
"""


def _release(tmp_path: Path, knows_lan: bool = True) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    for name in ("setup.sh", ".env.example"):
        shutil.copy2(ROOT / name, repo / name)
    (repo / "docker-compose.yml").write_text("\n", encoding="utf-8")
    flags = "--lan --dry-run --no-input" if knows_lan else "--dry-run --no-input"
    cli = repo / "healthsave"
    cli.write_text(
        STUB.replace("__LOG__", str(tmp_path / "calls")).replace("__HELP__", flags),
        encoding="utf-8",
    )
    cli.chmod(0o755)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "release")
    _git(repo, "tag", "v1.6.14")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _linux(bin_dir)
    _fake(
        bin_dir,
        "docker",
        FAKE_DOCKER.replace("__DIR__", str(tmp_path)).replace("__SERVICES__", SERVICES),
    )
    _fake(bin_dir, "curl", 'case "$*" in *:4173*) exit 0 ;; esac\nexit 22')
    (tmp_path / "bound").write_text("127.0.0.1")
    return repo


def _env(tmp_path: Path, path: str | None = None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("WEB_BIND", "COMPOSE_PROGRESS")}
    return {
        **env,
        "HOME": str(tmp_path / "home"),
        "PATH": path or f"{tmp_path / 'bin'}{os.pathsep}/usr/bin:/bin",
        "HEALTHSAVE_OBSERVATORY_REPO": str(tmp_path / "repo"),
        "HEALTHSAVE_OBSERVATORY_HOME": str(tmp_path / "target"),
    }


def _paste(
    tmp_path: Path, *args: str, shell: str = "bash", path: str | None = None
) -> subprocess.CompletedProcess[str]:
    """`curl ... | bash -s -- <args>`, over a connection that has no terminal."""
    return subprocess.run(
        [shell, "-s", "--", *args],
        input=INSTALLER,
        env=_env(tmp_path, path),
        cwd=tmp_path,
        text=True,
        capture_output=True,
        timeout=60,
        start_new_session=True,
    )


def _calls(tmp_path: Path) -> list[str]:
    log = tmp_path / "calls"
    return log.read_text().splitlines() if log.exists() else []


@pytest.mark.parametrize("shell", ["bash", "sh", "dash"])
def test_basic_and_lan_reach_setup_without_a_question(tmp_path: Path, shell: str) -> None:
    if not shutil.which(shell):
        pytest.skip(f"no {shell} here")
    _release(tmp_path)
    proc = _paste(tmp_path, "--basic", "--lan", shell=shell)
    assert proc.returncode == 0, proc.stderr
    assert _calls(tmp_path)[-1] == "setup basic --no-input --lan"


def test_basic_alone_keeps_the_dashboard_on_the_machine(tmp_path: Path) -> None:
    _release(tmp_path)
    proc = _paste(tmp_path, "--basic")
    assert proc.returncode == 0, proc.stderr
    assert _calls(tmp_path)[-1] == "setup basic --no-input"
    assert _bound(tmp_path) == "127.0.0.1"


def test_lan_alone_means_basic_setup(tmp_path: Path) -> None:
    _release(tmp_path)
    assert _paste(tmp_path, "--lan").returncode == 0
    assert _calls(tmp_path)[-1] == "setup basic --no-input --lan"


def test_an_unknown_flag_stops_before_anything_is_downloaded(tmp_path: Path) -> None:
    _release(tmp_path)
    proc = _paste(tmp_path, "--bsic")
    assert proc.returncode == 2
    assert "--bsic" in proc.stderr and "--basic" in proc.stderr
    assert not (tmp_path / "target").exists()


def test_help_explains_the_flags_and_installs_nothing(tmp_path: Path) -> None:
    _release(tmp_path)
    proc = _paste(tmp_path, "--help")
    assert proc.returncode == 0
    assert "--basic" in proc.stdout and "--lan" in proc.stdout
    assert not (tmp_path / "target").exists()


def test_without_a_terminal_and_without_flags_it_names_the_next_command(tmp_path: Path) -> None:
    _release(tmp_path)
    proc = _paste(tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert "onboard" not in _calls(tmp_path)
    assert f"{tmp_path}/target/healthsave setup basic --no-input" in proc.stderr


@pytest.mark.parametrize("shell", ["bash", "sh"])
def test_without_flags_the_menu_opens_in_the_terminal(tmp_path: Path, shell: str) -> None:
    _release(tmp_path)
    script = tmp_path / "install.sh"
    script.write_text(INSTALLER, encoding="utf-8")
    pid, terminal = pty.fork()
    if pid == 0:
        os.chdir(tmp_path)
        os.execve("/bin/sh", ["sh", "-c", f"cat '{script}' | {shell}"], _env(tmp_path))
    try:
        said, found = _read_until(terminal, "the menu has a terminal")
        assert found, said
    finally:
        os.waitpid(pid, 0)
        os.close(terminal)


def test_an_installed_observatory_keeps_its_version(tmp_path: Path) -> None:
    repo = _release(tmp_path)
    assert _paste(tmp_path, "--basic").returncode == 0
    (repo / "docker-compose.yml").write_text("# newer\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "newer")
    _git(repo, "tag", "v1.7.0")
    proc = _paste(tmp_path, "--basic")
    assert proc.returncode == 0, proc.stderr
    assert "v1.6.14" in proc.stderr
    assert "healthsave update" in proc.stderr
    assert _git(tmp_path / "target", "describe", "--tags").strip() == "v1.6.14"


# ---- the newest release does not know --lan yet: install.sh opens the dashboard


def _old_release(tmp_path: Path, env_text: str = CLOSED) -> None:
    repo = _release(tmp_path, knows_lan=False)
    # What its own setup would have written.
    (repo / ".env").write_text(env_text, encoding="utf-8")
    _git(repo, "add", "-f", ".env")
    _git(repo, "commit", "-qm", "with settings")
    _git(repo, "tag", "-f", "v1.6.14")


@pytest.mark.parametrize("shell", ["bash", "sh", "dash"])
def test_an_older_release_is_opened_by_the_installer(tmp_path: Path, shell: str) -> None:
    if not shutil.which(shell):
        pytest.skip(f"no {shell} here")
    _old_release(tmp_path)
    proc = _paste(tmp_path, "--basic", "--lan", shell=shell)
    assert proc.returncode == 0, proc.stderr
    assert _calls(tmp_path)[-1] == "setup basic --no-input"
    assert _env_value(tmp_path / "target", "WEB_BIND") == "0.0.0.0"
    assert _bound(tmp_path) == "0.0.0.0"
    assert "http://192.168.1.20:4173" in proc.stdout
    assert "never forward port 4173" in proc.stdout


def test_an_older_release_does_not_flood_a_connection_without_a_terminal(tmp_path: Path) -> None:
    _old_release(tmp_path)
    proc = _paste(tmp_path, "--basic")
    assert "progress is quiet" in proc.stdout
    assert "1.2 GB" in proc.stderr
    assert _bound(tmp_path) == "127.0.0.1"


@pytest.mark.parametrize("address", ["203.0.113.7", "172.32.0.4", "100.63.1.1", "100.128.0.9"])
def test_an_older_release_stays_closed_on_a_public_machine(tmp_path: Path, address: str) -> None:
    _old_release(tmp_path)
    _linux(tmp_path / "bin", f"10.0.0.4 {address} 172.17.0.1")
    proc = _paste(tmp_path, "--basic", "--lan")
    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "target" / ".env").read_text() == CLOSED
    assert _bound(tmp_path) == "127.0.0.1"
    assert address in proc.stderr
    assert "remote-access.md" in proc.stderr and "reverse-proxy.md" in proc.stderr


@pytest.mark.parametrize("fault", ["no addresses", "no password", "sign-in off", "unreadable"])
def test_an_older_release_stays_closed_when_it_is_not_safe(tmp_path: Path, fault: str) -> None:
    text = CLOSED.replace("webpw123", "") if fault == "no password" else CLOSED
    _old_release(tmp_path, text)
    if fault == "no addresses":
        _linux(tmp_path / "bin", "")
        _fake(tmp_path / "bin", "ip", "exit 1")
    if fault == "sign-in off":
        (tmp_path / "web-auth.json").write_text('{\n  "version": 1,\n  "mode": "off"\n}\n')
    if fault == "unreadable":
        (tmp_path / "broken").touch()
    proc = _paste(tmp_path, "--basic", "--lan")
    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "target" / ".env").read_text() == text
    assert _bound(tmp_path) == "127.0.0.1"
    assert "stays on this machine" in proc.stderr


# ---- Docker is not ready: the same words as the healthsave command, before any download


def _setup_says(tmp_path: Path, path: str) -> list[str]:
    said = subprocess.run(
        ["bash", "-c", f'source "{ROOT}/setup.sh"; require_docker; require_compose'],
        env={**_env(tmp_path, path), "HEALTHSAVE_SETUP_TEST": "1"},
        text=True,
        capture_output=True,
        timeout=30,
        stdin=subprocess.DEVNULL,
    ).stderr
    return [line.replace("[ERR]", "").strip() for line in said.splitlines() if line.strip()]


@pytest.mark.parametrize("system", ["Linux", "Darwin"])
@pytest.mark.parametrize(
    "problem", ["missing", "denied", "stopped", "no compose", "dial tcp: lookup far-host"]
)
@pytest.mark.parametrize("shell", ["bash", "dash"])
def test_docker_problems_stop_before_the_download(
    tmp_path: Path, system: str, problem: str, shell: str
) -> None:
    if not shutil.which(shell):
        pytest.skip(f"no {shell} here")
    _release(tmp_path)
    bin_dir = tmp_path / "bin"
    _fake(bin_dir, "uname", f"echo {system}")
    path = f"{bin_dir}{os.pathsep}/usr/bin:/bin"
    if problem == "missing":
        (bin_dir / "docker").unlink()
        path = _no_docker_path(tmp_path, bin_dir)
    elif problem == "no compose":
        _fake(bin_dir, "docker", '[ "$1" = info ] && exit 0\nexit 1')
    else:
        _docker_says(bin_dir, {"denied": DENIED, "stopped": STOPPED}.get(problem, problem))
    proc = _paste(tmp_path, "--basic", "--lan", shell=shell, path=path)
    assert proc.returncode == 1
    assert not (tmp_path / "target").exists()
    expected = _setup_says(tmp_path, path)
    assert expected
    said = [line.replace("[ERR]", "").strip() for line in proc.stderr.splitlines()]
    assert [line for line in expected if line not in said] == []
