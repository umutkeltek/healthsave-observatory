"""Opening the dashboard to the home network, and never by accident."""

from __future__ import annotations

import os
import pty
import re
import subprocess
from pathlib import Path

import pytest

from tests.test_first_hour import _cli, _linux
from tests.test_healthsave_cli import _read_until
from tests.test_healthsave_pairing import KEY, _checkout, _env_value, _fake

SERVICES = "db\\napi\\nworker\\nweb\\ngrafana\\n"

FAKE_DOCKER = r"""
printf '%s\n' "$*" >> "__DIR__/docker.log"
case "$*" in
  "compose ps --status running --services") printf '__SERVICES__' ;;
  "compose ps -a"*) for s in db api worker web grafana; do echo "$s|running|0"; done
                    echo "migrate|exited|0" ;;
  "compose exec -T web sh -c"*) if [ -e "__DIR__/broken" ]; then exit 1; fi
                    cat "__DIR__/web-auth.json" 2>/dev/null || echo none ;;
  "compose up "*) grep '^WEB_BIND=' .env | cut -d= -f2 > "__DIR__/bound" || true ;;
  "compose port web 4173") printf '%s:4173\n' "$(cat "__DIR__/bound")" ;;
esac
exit 0
"""


def _server(
    tmp_path: Path,
    env_text: str | None,
    addresses: str = "192.168.1.20 172.17.0.1 ",
    services: str = SERVICES,
) -> tuple[Path, Path]:
    checkout, bin_dir = _checkout(tmp_path, env_text)
    _linux(bin_dir, addresses)
    _fake(
        bin_dir,
        "docker",
        FAKE_DOCKER.replace("__DIR__", str(tmp_path)).replace("__SERVICES__", services),
    )
    _fake(bin_dir, "curl", "exit 0")
    if env_text is not None:
        (checkout / "config.yaml").write_text("analysis: {}\n", encoding="utf-8")
        (checkout / "config.yaml").chmod(0o644)
        (tmp_path / "bound").write_text(_env_value(checkout, "WEB_BIND") or "127.0.0.1")
    return checkout, bin_dir


def _bound(tmp_path: Path) -> str:
    return (tmp_path / "bound").read_text().strip()


CLOSED = f"API_KEY={KEY}\nWEB_BIND=127.0.0.1\nWEB_PASSWORD=webpw123\nWEB_SESSION_SECRET=s\n"
OPEN = CLOSED.replace("127.0.0.1", "0.0.0.0")


def test_setup_leaves_the_dashboard_on_this_machine_and_names_the_way_to_open_it(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, None)
    proc = _cli(checkout, bin_dir, "setup", "basic", "--no-input")
    assert proc.returncode == 0, proc.stderr
    assert _env_value(checkout, "WEB_BIND") == "127.0.0.1"
    assert _bound(tmp_path) == "127.0.0.1"
    line = next(line for line in proc.stdout.splitlines() if "Observatory web:" in line)
    assert "http://localhost:4173" in line
    assert re.search(r"/healthsave lan on\b", line)


def test_setup_lan_opens_it_and_prints_the_address_and_the_password(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, None)
    proc = _cli(checkout, bin_dir, "setup", "basic", "--no-input", "--lan")
    assert proc.returncode == 0, proc.stderr
    assert _env_value(checkout, "WEB_BIND") == "0.0.0.0"
    assert _bound(tmp_path) == "0.0.0.0"
    assert "Observatory web: http://192.168.1.20:4173" in proc.stdout
    assert _env_value(checkout, "WEB_PASSWORD") in proc.stdout
    calls = (tmp_path / "docker.log").read_text()
    # A volume left from an earlier install can hold "sign-in off": looked at before opening.
    assert calls.index("compose exec -T web sh -c") < calls.index("compose up -d --no-deps web")


def test_setup_lan_over_a_left_over_volume_without_sign_in_stays_closed(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, None)
    (tmp_path / "web-auth.json").write_text('{\n  "version": 1,\n  "mode": "off"\n}\n')
    proc = _cli(checkout, bin_dir, "setup", "basic", "--no-input", "--lan")
    assert proc.returncode == 0, proc.stderr
    assert _env_value(checkout, "WEB_BIND") == "127.0.0.1"
    assert _bound(tmp_path) == "127.0.0.1"
    assert "sign-in is turned off" in proc.stderr


@pytest.mark.parametrize("address", ["203.0.113.7", "172.32.0.4", "100.63.1.1", "100.128.0.9"])
def test_a_public_machine_stays_closed(tmp_path, address: str) -> None:
    checkout, bin_dir = _server(tmp_path, CLOSED, addresses=f"10.0.0.4 {address} 172.17.0.1")
    proc = _cli(checkout, bin_dir, "lan", "on")
    assert proc.returncode == 1
    assert address in proc.stderr
    assert "docs/operations/remote-access.md" in proc.stderr
    assert "docs/operations/reverse-proxy.md" in proc.stderr
    assert (checkout / ".env").read_text() == CLOSED
    assert _bound(tmp_path) == "127.0.0.1"


@pytest.mark.parametrize(
    "address",
    ["10.9.8.7", "172.16.0.1", "172.31.255.1", "192.168.0.2", "100.64.0.1", "100.127.9.9"],
)
def test_home_and_tailscale_addresses_are_not_public(tmp_path, address: str) -> None:
    checkout, bin_dir = _server(tmp_path, CLOSED, addresses=f"{address} 169.254.3.4 fd00::1")
    proc = _cli(checkout, bin_dir, "lan", "on")
    assert proc.returncode == 0, proc.stderr
    assert f"http://{address}:4173" in proc.stdout
    assert _bound(tmp_path) == "0.0.0.0"


def test_setup_lan_on_a_public_machine_installs_but_does_not_open(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, None, addresses="203.0.113.7")
    proc = _cli(checkout, bin_dir, "setup", "basic", "--no-input", "--lan")
    assert proc.returncode == 0, proc.stderr
    assert _env_value(checkout, "WEB_BIND") == "127.0.0.1"
    assert "203.0.113.7" in proc.stderr
    assert "docs/operations/remote-access.md" in proc.stderr
    assert "http://localhost:4173" in proc.stdout


def test_a_machine_whose_addresses_cannot_be_read_stays_closed(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, CLOSED, addresses="")
    _fake(bin_dir, "ip", "exit 1")
    proc = _cli(checkout, bin_dir, "lan", "on")
    assert proc.returncode == 1
    assert _bound(tmp_path) == "127.0.0.1"


def test_lan_on_makes_a_password_when_there_is_none(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, f"API_KEY={KEY}\n")
    proc = _cli(checkout, bin_dir, "lan", "on")
    assert proc.returncode == 0, proc.stderr
    password = _env_value(checkout, "WEB_PASSWORD")
    assert re.fullmatch(r"[0-9a-f]{32}", password)
    assert re.fullmatch(r"[0-9a-f]{48}", _env_value(checkout, "WEB_SESSION_SECRET"))
    assert password in proc.stdout
    assert _bound(tmp_path) == "0.0.0.0"


def test_lan_on_keeps_the_password_and_does_not_print_it(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, CLOSED)
    proc = _cli(checkout, bin_dir, "lan", "on")
    assert proc.returncode == 0, proc.stderr
    assert (checkout / ".env").read_text() == OPEN
    assert "webpw123" not in proc.stdout + proc.stderr
    assert "http://192.168.1.20:4173" in proc.stdout
    assert "healthsave pair" in proc.stdout  # where the password is
    assert "healthsave lan off" in proc.stdout


def test_lan_on_accepts_a_password_set_in_settings(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, f"API_KEY={KEY}\n")
    (tmp_path / "web-auth.json").write_text('{"version": 1, "mode": "password", "hash": "x"}')
    proc = _cli(checkout, bin_dir, "lan", "on")
    assert proc.returncode == 0, proc.stderr
    assert _env_value(checkout, "WEB_PASSWORD") == ""
    assert _bound(tmp_path) == "0.0.0.0"


@pytest.mark.parametrize("fault", ["off", "unreadable"])
def test_lan_on_refuses_without_a_working_sign_in(tmp_path, fault: str) -> None:
    checkout, bin_dir = _server(tmp_path, CLOSED)
    if fault == "off":
        (tmp_path / "web-auth.json").write_text('{\n  "version": 1,\n  "mode": "off"\n}\n')
    else:
        (tmp_path / "broken").touch()
    proc = _cli(checkout, bin_dir, "lan", "on")
    assert proc.returncode == 1
    assert (checkout / ".env").read_text() == CLOSED
    assert _bound(tmp_path) == "127.0.0.1"
    if fault == "off":
        assert "healthsave web-password reset" in proc.stderr


def test_lan_on_needs_the_dashboard_running(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, CLOSED, services="")
    proc = _cli(checkout, bin_dir, "lan", "on")
    assert proc.returncode == 1
    assert "healthsave up" in proc.stderr
    assert (checkout / ".env").read_text() == CLOSED


def test_lan_on_keeps_an_address_someone_chose(tmp_path) -> None:
    chosen = CLOSED.replace("127.0.0.1", "192.168.1.20")
    checkout, bin_dir = _server(tmp_path, chosen, addresses="192.168.1.20 192.168.9.1")
    proc = _cli(checkout, bin_dir, "lan", "on")
    assert proc.returncode == 0, proc.stderr
    assert (checkout / ".env").read_text() == chosen
    assert "http://192.168.1.20:4173" in proc.stdout


def test_lan_off_closes_it(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, OPEN)
    proc = _cli(checkout, bin_dir, "lan", "off")
    assert proc.returncode == 0, proc.stderr
    assert (checkout / ".env").read_text() == CLOSED
    assert _bound(tmp_path) == "127.0.0.1"
    assert "http://localhost:4173" in proc.stdout


def test_lan_off_is_saved_even_when_docker_is_down(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, OPEN)
    _fake(bin_dir, "docker", "exit 1")
    proc = _cli(checkout, bin_dir, "lan", "off")
    assert proc.returncode == 0, proc.stderr
    assert _env_value(checkout, "WEB_BIND") == "127.0.0.1"


def test_lan_status_tells_open_from_closed(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, OPEN)
    proc = _cli(checkout, bin_dir, "lan", "status")
    assert proc.returncode == 0
    assert "http://192.168.1.20:4173" in proc.stdout
    assert "healthsave lan off" in proc.stdout
    _cli(checkout, bin_dir, "lan", "off")
    proc = _cli(checkout, bin_dir, "lan", "status")
    assert "only opens on this machine" in proc.stdout
    assert "healthsave lan on" in proc.stdout


def test_lan_status_says_when_the_running_dashboard_does_not_match_env(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, CLOSED)
    (tmp_path / "bound").write_text("0.0.0.0")
    proc = _cli(checkout, bin_dir, "lan", "status")
    assert "still listens on 0.0.0.0" in proc.stdout + proc.stderr
    assert "healthsave up" in proc.stdout + proc.stderr


def test_lan_without_a_word_or_with_a_wrong_one(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, CLOSED)
    assert "healthsave lan on" in _cli(checkout, bin_dir, "lan", "--help").stdout
    assert "only opens on this machine" in _cli(checkout, bin_dir, "lan").stdout
    assert _cli(checkout, bin_dir, "lan", "maybe").returncode == 2


@pytest.mark.parametrize("command", [("pair",), ("doctor",), ("status",)])
def test_every_place_prints_the_address_that_works(tmp_path, command: tuple[str, ...]) -> None:
    checkout, bin_dir = _server(tmp_path, OPEN)
    out = _cli(checkout, bin_dir, *command).stdout
    assert "http://192.168.1.20:4173" in out
    assert "localhost:4173" not in out
    assert "lan on" not in out

    (checkout / ".env").write_text(CLOSED)
    out = _cli(checkout, bin_dir, *command).stdout
    assert "http://localhost:4173" in out
    assert "192.168.1.20:4173" not in out
    assert "healthsave lan on" in out


def test_doctor_checks_the_dashboard_where_it_listens(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, CLOSED.replace("127.0.0.1", "192.168.1.20"))
    _fake(bin_dir, "curl", 'case "$*" in *localhost:4173*) exit 7 ;; esac\nexit 0')
    proc = _cli(checkout, bin_dir, "doctor")
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_doctor_warns_when_sign_in_was_turned_off_in_settings(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, OPEN)
    (tmp_path / "web-auth.json").write_text('{"version": 1, "mode": "off"}')
    out = _cli(checkout, bin_dir, "doctor")
    assert "web sign-in on" not in out.stdout
    assert "listens on 0.0.0.0 with no password" in out.stderr


def test_doctor_warns_when_an_open_dashboard_has_a_public_address(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, OPEN, addresses="203.0.113.7")
    out = _cli(checkout, bin_dir, "doctor")
    assert "203.0.113.7" in out.stderr
    assert "healthsave lan off" in out.stderr


def _setup_with_answer(checkout: Path, bin_dir: Path, answer: bytes | None) -> str:
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin"}
    master, slave = pty.openpty()
    proc = subprocess.Popen(
        [str(checkout / "healthsave"), "setup", "basic"],
        cwd="/tmp",
        env=env,
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
    )
    os.close(slave)
    output = ""
    try:
        if answer is not None:
            output, asked = _read_until(master, "[y/N]", timeout=20)
            assert asked, output
            os.write(master, answer)
        tail, done = _read_until(master, "Next step", timeout=20)
        output += tail
        assert done, output
        proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
        os.close(master)
    return output


def test_interactive_setup_asks_and_enter_means_no(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, None)
    output = _setup_with_answer(checkout, bin_dir, b"\r")
    assert "home network" in output
    assert _env_value(checkout, "WEB_BIND") == "127.0.0.1"


def test_interactive_setup_opens_on_yes(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, None)
    output = _setup_with_answer(checkout, bin_dir, b"y\r")
    assert _env_value(checkout, "WEB_BIND") == "0.0.0.0"
    assert "http://192.168.1.20:4173" in output


def test_interactive_setup_does_not_ask_when_it_is_already_open(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, OPEN)
    output = _setup_with_answer(checkout, bin_dir, None)
    assert "[y/N]" not in output
    assert _env_value(checkout, "WEB_BIND") == "0.0.0.0"


def test_a_plain_up_does_not_open_anything(tmp_path) -> None:
    checkout, bin_dir = _server(tmp_path, f"API_KEY={KEY}\n")
    assert _cli(checkout, bin_dir, "up").returncode == 0
    assert (checkout / ".env").read_text() == f"API_KEY={KEY}\n"
