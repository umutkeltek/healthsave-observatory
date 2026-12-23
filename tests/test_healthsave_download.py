"""The first start downloads over a gigabyte; without a terminal that is two lines, not 2,387."""

from __future__ import annotations

import os
import pty
import subprocess
from pathlib import Path

from tests.test_first_hour import _cli
from tests.test_healthsave_cli import _read_until
from tests.test_healthsave_lan import CLOSED, _server

DB = "timescale/timescaledb:2.17.2-pg16"
API = "ghcr.io/umutkeltek/healthsave-observatory:v1.6.14"
WEB = "ghcr.io/umutkeltek/healthsave-observatory-web:v1.6.14"
GRAFANA = "grafana/grafana-oss:11.2.0"
OLLAMA = "ollama/ollama:latest"

NOISE = " ".join(f"Image {DB} Downloading {n}" for n in range(50))


def _images(tmp_path: Path, bin_dir: Path, missing: list[str], fail: str = "") -> None:
    docker = bin_dir / "docker"
    text = docker.read_text(encoding="utf-8")
    body = "\n".join(
        [
            f'  *"config --images") printf "%s\\n" {DB} {API} {WEB} {GRAFANA}',
            f'     case "$*" in *local-ai*) echo {OLLAMA} ;; esac ;;',
            *(f'  "image inspect {image}") exit 1 ;;' for image in missing),
            f'  "compose "*"up -d"*) echo "progress=$COMPOSE_PROGRESS" >> "{tmp_path}/progress"',
            f'     if [ -n "{fail}" ]; then echo "{fail}" >&2; exit 18; fi',
            f'     [ "$COMPOSE_PROGRESS" = quiet ] || echo "{NOISE}" >&2 ;;',
        ]
    )
    docker.write_text(
        text.replace('case "$*" in\n', 'case "$*" in\n' + body + "\n", 1), encoding="utf-8"
    )


def test_setup_without_a_terminal_says_what_it_downloads_in_two_lines(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, None)
    _images(tmp_path, bin_dir, [DB, API, WEB, GRAFANA])
    proc = _cli(checkout, bin_dir, "setup", "basic", "--no-input")
    assert proc.returncode == 0, proc.stderr
    assert "Downloading" not in proc.stderr
    said = [line for line in proc.stdout.splitlines() if "ownload" in line]
    assert len(said) == 2, said
    assert "4 Docker images" in said[0]
    assert "1.2 GB" in said[0]
    assert "minutes" in said[0]
    assert "ownload" in said[1] and "[OK]" in said[1]


def test_an_update_names_only_what_is_new(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, CLOSED)
    _images(tmp_path, bin_dir, [API, WEB])
    proc = _cli(checkout, bin_dir, "up")
    assert proc.returncode == 0, proc.stderr
    assert "2 Docker images" in proc.stdout
    assert "340 MB" in proc.stdout


def test_an_image_of_unknown_size_is_named_not_guessed(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, CLOSED)
    _images(tmp_path, bin_dir, [OLLAMA])
    proc = _cli(checkout, bin_dir, "up", "--ai")
    assert proc.returncode == 0, proc.stderr
    assert OLLAMA in proc.stdout
    assert " GB" not in proc.stdout


def test_nothing_is_said_about_a_download_that_does_not_happen(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, CLOSED)
    _images(tmp_path, bin_dir, [])
    proc = _cli(checkout, bin_dir, "up")
    assert proc.returncode == 0, proc.stderr
    assert "ownload" not in proc.stdout + proc.stderr


def test_a_failed_start_shows_what_docker_said(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, None)
    _images(tmp_path, bin_dir, [WEB], fail="Error response from daemon: no space left on device")
    proc = _cli(checkout, bin_dir, "setup", "basic", "--no-input")
    assert proc.returncode != 0
    assert "no space left on device" in proc.stderr
    assert "HealthSave Observatory ready" not in proc.stdout


def _on_a_terminal(checkout: Path, bin_dir: Path, *args: str, last: str) -> str:
    master, slave = pty.openpty()
    proc = subprocess.Popen(
        [str(checkout / "healthsave"), *args],
        cwd="/tmp",
        env={**os.environ, "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin"},
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
    )
    os.close(slave)
    try:
        output, ready = _read_until(master, last, timeout=20)
        assert ready, output
        proc.wait(timeout=20)
    finally:
        if proc.poll() is None:
            proc.kill()
        os.close(master)
    return output


def test_a_terminal_still_gets_dockers_own_progress(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, CLOSED)
    _images(tmp_path, bin_dir, [DB, API, WEB, GRAFANA])
    assert "Downloading 49" in _on_a_terminal(checkout, bin_dir, "up", last="API ready")


def test_no_input_is_quiet_on_a_terminal_too(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, None)
    _images(tmp_path, bin_dir, [DB, API, WEB, GRAFANA])
    output = _on_a_terminal(checkout, bin_dir, "setup", "basic", "--no-input", last="Next step")
    assert "Downloading 49" not in output
    assert "1.2 GB" in output
