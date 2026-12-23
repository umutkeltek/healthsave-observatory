"""What a person meets in the first hour: Docker not ready, the next step, macOS bash."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests.test_healthsave_pairing import KEY, _checkout, _fake

DENIED = (
    "permission denied while trying to connect to the docker API at unix:///var/run/docker.sock"
)
DENIED_OLD = (
    "Got permission denied while trying to connect to the Docker daemon socket at "
    "unix:///var/run/docker.sock"
)
STOPPED = (
    "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. "
    "Is the docker daemon running?"
)


def _cli(
    checkout: Path,
    bin_dir: Path,
    *args: str,
    cwd: Path | str = "/tmp",
    path: str | None = None,
    home: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "WEB_BIND"}
    if home:
        env["HOME"] = str(home)
    return subprocess.run(
        [str(checkout / "healthsave"), *args],
        cwd=cwd,
        env={**env, "PATH": path or f"{bin_dir}{os.pathsep}/usr/bin:/bin"},
        text=True,
        capture_output=True,
        timeout=30,
        stdin=subprocess.DEVNULL,
    )


def _docker_says(bin_dir: Path, message: str) -> None:
    _fake(
        bin_dir,
        "docker",
        f'if [ "$1" = info ]; then echo "{message}" >&2; exit 1; fi\n'
        'if [ "$1 $2" = "compose version" ]; then exit 0; fi\nexit 1',
    )


def _linux(bin_dir: Path, addresses: str = "192.168.1.20 172.17.0.1 ") -> None:
    _fake(bin_dir, "uname", 'if [ "${1:-}" = -m ]; then echo x86_64; else echo Linux; fi')
    _fake(bin_dir, "hostname", f'if [ "${{1:-}}" = -I ]; then echo "{addresses}"; else echo h; fi')


def _no_docker_path(tmp_path: Path, bin_dir: Path) -> str:
    """A PATH with the system tools but without docker, which CI machines have in /usr/bin."""
    tools = tmp_path / "tools"
    tools.mkdir()
    for folder in ("/bin", "/usr/bin"):
        for tool in Path(folder).iterdir():
            link = tools / tool.name
            if not tool.name.startswith("docker") and not link.is_symlink():
                link.symlink_to(tool)
    return f"{bin_dir}{os.pathsep}{tools}"


def test_setup_without_docker_says_how_to_install_it(tmp_path: Path) -> None:
    checkout, bin_dir = _checkout(tmp_path, None)
    _linux(bin_dir)
    proc = _cli(
        checkout, bin_dir, "setup", "basic", "--no-input", path=_no_docker_path(tmp_path, bin_dir)
    )
    assert proc.returncode == 1
    assert "Docker is not installed" in proc.stderr
    assert "curl -fsSL https://get.docker.com | sudo sh" in proc.stderr
    assert 'sudo usermod -aG docker "$USER"' in proc.stderr
    assert "not running" not in proc.stderr
    assert not (checkout / ".env").exists()


@pytest.mark.parametrize("message", [DENIED, DENIED_OLD])
@pytest.mark.parametrize("command", [("setup", "basic", "--no-input"), ("status",), ("doctor",)])
def test_a_user_outside_the_docker_group_is_told_to_join_it(
    tmp_path: Path, message: str, command: tuple[str, ...]
) -> None:
    checkout, bin_dir = _checkout(tmp_path, None)
    _linux(bin_dir)
    _docker_says(bin_dir, message)
    proc = _cli(checkout, bin_dir, *command)
    assert proc.returncode == 1
    assert "your user may not use it" in proc.stderr
    assert 'sudo usermod -aG docker "$USER"' in proc.stderr
    assert "sign out and in again" in proc.stderr
    assert "newgrp docker" in proc.stderr
    assert "not running" not in proc.stderr
    assert "not installed" not in proc.stderr


@pytest.mark.parametrize("command", [("setup", "basic", "--no-input"), ("up",), ("doctor",)])
def test_stopped_docker_is_told_to_start(tmp_path: Path, command: tuple[str, ...]) -> None:
    checkout, bin_dir = _checkout(tmp_path, None)
    _linux(bin_dir)
    _docker_says(bin_dir, STOPPED)
    proc = _cli(checkout, bin_dir, *command)
    assert proc.returncode == 1
    assert "Docker is not running" in proc.stderr
    assert "sudo systemctl start docker" in proc.stderr
    assert "Docker Desktop" in proc.stderr
    assert "usermod" not in proc.stderr


def test_an_unknown_docker_error_is_shown_in_dockers_own_words(tmp_path: Path) -> None:
    checkout, bin_dir = _checkout(tmp_path, None)
    _linux(bin_dir)
    _docker_says(bin_dir, "error during connect: lookup far-host: no such host")
    proc = _cli(checkout, bin_dir, "up")
    assert proc.returncode == 1
    assert "lookup far-host: no such host" in proc.stderr


def test_setup_without_the_compose_plugin_says_so_before_writing_files(tmp_path: Path) -> None:
    checkout, bin_dir = _checkout(tmp_path, None)
    _linux(bin_dir)
    _fake(bin_dir, "docker", '[ "$1" = info ] && exit 0\nexit 1')
    proc = _cli(checkout, bin_dir, "setup", "basic", "--no-input")
    assert proc.returncode == 1
    assert "Docker Compose" in proc.stderr
    assert "https://docs.docker.com/compose/install/linux/" in proc.stderr
    assert not (checkout / ".env").exists()


def test_status_waits_for_a_slow_docker(tmp_path: Path) -> None:
    checkout, bin_dir = _checkout(tmp_path, f"API_KEY={KEY}\n")
    _fake(
        bin_dir,
        "docker",
        'case "$*" in "compose ps -a"*) sleep 1.2; '
        'for s in db api worker web grafana; do echo "$s|running|0"; done; '
        "echo 'migrate|exited|0' ;; esac\nexit 0",
    )
    _fake(bin_dir, "curl", "exit 0")
    # Without `timeout` in PATH the limit never applied, so this needs one.
    _fake(
        bin_dir,
        "timeout",
        '[ "${1#--}" != "$1" ] && shift\nlimit="$1"; shift\n"$@" & pid=$!\n'
        '( sleep "$limit"; kill $pid 2>/dev/null ) >/dev/null 2>&1 &\nwait $pid',
    )
    proc = _cli(checkout, bin_dir, "status")
    assert proc.returncode == 0, proc.stderr
    assert "not_created" not in "".join(
        line for line in proc.stdout.splitlines() if line.startswith("web ")
    )


def _healthy(bin_dir: Path) -> None:
    _fake(
        bin_dir,
        "docker",
        'case "$*" in "compose ps -a"*) '
        'for s in db api worker web grafana; do echo "$s|running|0"; done; '
        "echo 'migrate|exited|0' ;; esac\nexit 0",
    )
    _fake(bin_dir, "curl", "exit 0")


def _installed(tmp_path: Path) -> tuple[Path, Path]:
    checkout, bin_dir = _checkout(tmp_path, f"API_KEY={KEY}\nWEB_PASSWORD=pw\n")
    (checkout / "config.yaml").write_text("analysis: {}\n", encoding="utf-8")
    (checkout / "config.yaml").chmod(0o644)
    _healthy(bin_dir)
    return checkout, bin_dir


def test_the_next_step_runs_from_any_folder_when_the_command_is_not_on_path(
    tmp_path: Path,
) -> None:
    checkout, bin_dir = _checkout(tmp_path, None)
    _healthy(bin_dir)
    proc = _cli(checkout, bin_dir, "setup", "basic", "--no-input", home=tmp_path / "elsewhere")
    assert proc.returncode == 0, proc.stderr
    assert f"Next step: {checkout.resolve()}/healthsave doctor" in proc.stdout.replace(
        str(checkout), str(checkout.resolve())
    )


def test_the_next_step_is_written_from_the_home_folder_when_it_is_in_there(tmp_path: Path) -> None:
    checkout, bin_dir = _checkout(tmp_path.resolve(), None)
    _healthy(bin_dir)
    proc = _cli(checkout, bin_dir, "setup", "basic", "--no-input", home=tmp_path.resolve())
    assert proc.returncode == 0, proc.stderr
    assert f"Next step: ~/{checkout.name}/healthsave doctor" in proc.stdout


def test_the_next_step_is_short_inside_the_checkout(tmp_path: Path) -> None:
    checkout, bin_dir = _checkout(tmp_path, None)
    _healthy(bin_dir)
    proc = _cli(checkout, bin_dir, "setup", "basic", "--no-input", cwd=checkout)
    assert "Next step: ./healthsave doctor" in proc.stdout


def test_the_next_step_is_the_plain_command_once_it_is_on_path(tmp_path: Path) -> None:
    checkout, bin_dir = _checkout(tmp_path, None)
    _healthy(bin_dir)
    assert _cli(checkout, bin_dir, "install-cli", "--bin-dir", str(bin_dir)).returncode == 0
    proc = _cli(checkout, bin_dir, "setup", "basic", "--no-input")
    assert "Next step: healthsave doctor" in proc.stdout


def test_another_installs_command_on_path_is_not_advised(tmp_path: Path) -> None:
    checkout, bin_dir = _checkout(tmp_path, None)
    _healthy(bin_dir)
    _fake(bin_dir, "healthsave", 'exec "/opt/other/healthsave" "$@"')
    proc = _cli(checkout, bin_dir, "setup", "basic", "--no-input", cwd=checkout)
    assert "Next step: ./healthsave doctor" in proc.stdout


def test_a_folder_with_a_space_gives_a_command_that_still_runs(tmp_path: Path) -> None:
    parent = tmp_path / "my server"
    parent.mkdir()
    checkout, bin_dir = _checkout(parent, None)
    _healthy(bin_dir)
    proc = _cli(checkout, bin_dir, "setup", "basic", "--no-input")
    line = next(line for line in proc.stdout.splitlines() if "Next step: " in line)
    advised = line.split("Next step: ", 1)[1].removesuffix(" doctor")
    ran = subprocess.run(
        ["bash", "-c", f"{advised} version"], capture_output=True, text=True, cwd="/"
    )
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.startswith("healthsave ")


def test_doctor_does_not_send_people_to_doctor(tmp_path: Path) -> None:
    checkout, bin_dir = _installed(tmp_path)
    proc = _cli(checkout, bin_dir, "doctor")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "HealthSave Observatory ready" in proc.stdout
    assert "Next step" not in proc.stdout
    assert "healthsave doctor" not in proc.stdout


def test_up_without_profiles_works_with_macos_bash(tmp_path: Path) -> None:
    checkout, bin_dir = _installed(tmp_path)
    _fake(bin_dir, "docker", f'echo "$*" >> "{tmp_path}/docker.log"\nexit 0')
    shell = "/bin/bash"  # 3.2 on a Mac, where "${empty[@]}" is an error under set -u
    proc = subprocess.run(
        [shell, str(checkout / "healthsave"), "up"],
        cwd="/tmp",
        env={**os.environ, "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin"},
        text=True,
        capture_output=True,
        timeout=30,
        stdin=subprocess.DEVNULL,
    )
    assert proc.returncode == 0, proc.stderr
    assert "unbound variable" not in proc.stderr
    assert "compose up -d" in (tmp_path / "docker.log").read_text()


def test_a_finished_migration_does_not_look_like_a_crash(tmp_path: Path) -> None:
    checkout, bin_dir = _installed(tmp_path)
    _healthy(bin_dir)
    proc = _cli(checkout, bin_dir, "status")
    row = next(line for line in proc.stdout.splitlines() if line.startswith("migrations"))
    assert row.split() == ["migrations", "migrate", "done"]
