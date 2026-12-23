"""A pairing code in the terminal: drawn without extra packages, and the key stays private."""

from __future__ import annotations

from pathlib import Path

from tests.test_first_hour import _cli
from tests.test_healthsave_lan import CLOSED, OPEN, _server
from tests.test_healthsave_pairing import KEY, _fake

PAYLOAD = f"healthsave://pair?url=http%3A%2F%2F192.168.1.20%3A8000&key={KEY}"


def _web_draws(tmp_path: Path, bin_dir: Path, body: str) -> None:
    docker = bin_dir / "docker"
    text = docker.read_text(encoding="utf-8")
    docker.write_text(
        text.replace(
            'case "$*" in\n',
            f'case "$*" in\n  "compose exec -T web node -e"*) {body} ;;\n',
            1,
        ),
        encoding="utf-8",
    )


def test_pair_draws_the_code_in_the_running_dashboard_container(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, CLOSED)
    _web_draws(tmp_path, bin_dir, f'cat > "{tmp_path}/payload"; echo "THE CODE"')
    proc = _cli(checkout, bin_dir, "pair")
    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "payload").read_text() == PAYLOAD
    assert "THE CODE" in proc.stdout
    assert "qrencode" not in proc.stdout + proc.stderr
    # The arguments of a command are in the process list for every user of the machine.
    assert KEY not in (tmp_path / "docker.log").read_text()


def test_qrencode_gets_the_key_on_stdin_too(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, CLOSED)
    _fake(
        bin_dir,
        "qrencode",
        f'echo "$*" > "{tmp_path}/args"; cat > "{tmp_path}/payload"; echo CODE',
    )
    proc = _cli(checkout, bin_dir, "pair")
    assert proc.returncode == 0, proc.stderr
    assert "CODE" in proc.stdout
    assert (tmp_path / "payload").read_text() == PAYLOAD
    assert KEY not in (tmp_path / "args").read_text()


def test_without_a_code_an_open_dashboard_is_the_way(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, OPEN)
    _web_draws(tmp_path, bin_dir, "exit 1")
    proc = _cli(checkout, bin_dir, "pair")
    assert proc.returncode == 0, proc.stderr
    assert "http://192.168.1.20:4173/settings/pair" in proc.stdout


def test_without_a_code_or_an_open_dashboard_the_two_values_are_typed(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, CLOSED, services="")
    proc = _cli(checkout, bin_dir, "pair")
    assert proc.returncode == 0, proc.stderr
    assert "/settings/pair" not in proc.stdout
    assert "Type the two values" in proc.stdout
    assert "qrencode" in proc.stdout


def test_a_participants_code_never_points_to_the_owners_pair_page(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, OPEN)
    _web_draws(tmp_path, bin_dir, "exit 1")
    docker = bin_dir / "docker"
    docker.write_text(
        docker.read_text(encoding="utf-8").replace(
            'case "$*" in\n',
            'case "$*" in\n  *scripts.participants*) '
            'printf "key=participant-key\\nowner_id=2\\nlabel=Alice\\n" ;;\n',
            1,
        ),
        encoding="utf-8",
    )
    proc = _cli(checkout, bin_dir, "participants", "add", "Alice")
    assert proc.returncode == 0, proc.stderr
    assert "participant-key" in proc.stdout
    assert "/settings/pair" not in proc.stdout
