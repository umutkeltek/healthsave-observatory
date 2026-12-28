from __future__ import annotations

import json
import os
import pty
import select
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "healthsave"


def _read_until(master_fd: int, needle: str, timeout: float = 2.0) -> tuple[str, bool]:
    deadline = time.monotonic() + timeout
    output = b""
    needle_bytes = needle.encode()

    while time.monotonic() < deadline:
        readable, _, _ = select.select([master_fd], [], [], 0.05)
        if not readable:
            continue
        try:
            chunk = os.read(master_fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        output += chunk
        if needle_bytes in output:
            return output.decode(errors="replace"), True

    return output.decode(errors="replace"), needle_bytes in output


def test_healthsave_help_works_from_other_directory() -> None:
    proc = subprocess.run(
        [str(CLI), "--help"],
        cwd="/tmp",
        text=True,
        capture_output=True,
        timeout=2,
        check=True,
    )

    assert "Run from this checkout with ./healthsave" in proc.stdout
    assert "Usage:\n  healthsave <command>" in proc.stdout
    assert "setup" in proc.stdout
    assert "onboard" in proc.stdout
    assert "doctor" in proc.stdout
    assert "verify" in proc.stdout
    assert "version" in proc.stdout
    assert "uninstall-cli" in proc.stdout


def test_healthsave_doctor_help_does_not_run_checks() -> None:
    proc = subprocess.run(
        [str(CLI), "doctor", "--help"],
        cwd="/tmp",
        text=True,
        capture_output=True,
        timeout=2,
        check=True,
    )

    assert "HealthSave doctor" in proc.stdout
    assert "Usage:" in proc.stdout
    assert "HealthSave Observatory doctor" not in proc.stdout


def test_healthsave_version_command() -> None:
    proc = subprocess.run(
        [str(CLI), "version"],
        cwd="/tmp",
        text=True,
        capture_output=True,
        timeout=2,
        check=True,
    )

    assert proc.stdout.strip() == "healthsave 0.3.0"


def test_healthsave_bare_command_opens_interactive_menu() -> None:
    master_fd, slave_fd = pty.openpty()
    proc = subprocess.Popen(
        [str(CLI)],
        cwd="/tmp",
        stdin=slave_fd,
        stdout=slave_fd,
        stderr=slave_fd,
        text=False,
        close_fds=True,
    )
    os.close(slave_fd)
    try:
        output, visible = _read_until(master_fd, "Enter select", timeout=2.0)
        assert visible, f"menu was not visible; output={output!r}"
        assert "Setup HealthSave Observatory" in output
        assert "Control stack and optional layers" in output
        assert "Diagnose and verify" in output
        assert "Enter select" in output

        os.write(master_fd, b"\x1b[B\r")
        output, visible = _read_until(master_fd, "Start with optional layers", timeout=2.0)
        assert visible, f"stack submenu was not visible; output={output!r}"
        assert "Start with optional layers" in output
        if "Enter select" not in output.rsplit("Start with optional layers", 1)[1]:
            output, visible = _read_until(master_fd, "Enter select", timeout=2.0)
            assert visible, f"stack submenu footer was not visible; output={output!r}"
        os.write(master_fd, b"q")
        output, visible = _read_until(master_fd, "Control Center", timeout=2.0)
        assert visible, f"menu did not return after q; output={output!r}"
        # One read can hold the whole menu, footer included.
        if "Enter select" not in output.rsplit("Control Center", 1)[1]:
            output, visible = _read_until(master_fd, "Enter select", timeout=2.0)
            assert visible, f"menu did not return after q; output={output!r}"
        os.write(master_fd, b"q")
        proc.wait(timeout=2)
        assert proc.returncode == 0
    finally:
        if proc.poll() is None:
            proc.terminate()
        os.close(master_fd)


def test_healthsave_onboard_command_opens_interactive_menu() -> None:
    master_fd, slave_fd = pty.openpty()
    proc = subprocess.Popen(
        [str(CLI), "onboard"],
        cwd="/tmp",
        stdin=slave_fd,
        stdout=slave_fd,
        stderr=slave_fd,
        text=False,
        close_fds=True,
    )
    os.close(slave_fd)
    try:
        output, visible = _read_until(master_fd, "Enter select", timeout=2.0)
        assert visible, f"menu was not visible; output={output!r}"
        assert "Setup HealthSave Observatory" in output
        os.write(master_fd, b"q")
        proc.wait(timeout=2)
        assert proc.returncode == 0
    finally:
        if proc.poll() is None:
            proc.terminate()
        os.close(master_fd)


def test_healthsave_setup_help_explains_basic_and_advanced() -> None:
    proc = subprocess.run(
        [str(CLI), "setup", "--help"],
        cwd="/tmp",
        text=True,
        capture_output=True,
        timeout=2,
        check=True,
    )

    assert "healthsave setup basic" in proc.stdout
    assert "healthsave setup advanced" in proc.stdout
    assert "--dry-run" in proc.stdout
    assert "--no-input" in proc.stdout


def test_healthsave_verify_help_does_not_run_verification() -> None:
    proc = subprocess.run(
        [str(CLI), "verify", "--help"],
        cwd="/tmp",
        text=True,
        capture_output=True,
        timeout=2,
        check=True,
    )

    assert "HealthSave verify" in proc.stdout
    assert "Runs the local verification gate" in proc.stdout
    assert "Observatory web tests and typecheck" in proc.stdout
    assert "before a release or after changing" in proc.stdout
    assert "Docker E2E stack" in proc.stdout
    assert "make verify-local" not in proc.stdout


def test_healthsave_basic_setup_dry_run_is_non_mutating() -> None:
    proc = subprocess.run(
        [str(CLI), "setup", "basic", "--dry-run", "--no-input"],
        cwd="/tmp",
        text=True,
        capture_output=True,
        timeout=15,
        check=True,
    )

    assert "DRY RUN" in proc.stdout
    assert "Basic setup" in proc.stdout
    assert "Start default layers" in proc.stdout


def test_healthsave_advanced_setup_requires_tty_unless_dry_run() -> None:
    proc = subprocess.run(
        [str(CLI), "setup", "advanced"],
        cwd="/tmp",
        text=True,
        input="",
        capture_output=True,
        timeout=15,
    )

    assert proc.returncode == 2
    assert "Advanced setup needs an interactive terminal" in proc.stderr


def test_healthsave_json_doctor_is_machine_readable() -> None:
    proc = subprocess.run(
        [str(CLI), "--json", "doctor"],
        cwd="/tmp",
        text=True,
        capture_output=True,
        timeout=25,
    )

    payload = json.loads(proc.stdout)
    assert payload["ok"] in {True, False}
    assert proc.returncode == (0 if payload["ok"] else 1)
    assert payload["script_dir"] == str(ROOT)
    assert payload["platform"]["id"]
    assert isinstance(payload["tools"]["docker_cli"], bool)
    assert isinstance(payload["tools"]["docker_daemon"], bool)
    assert isinstance(payload["tools"]["docker_compose"], bool)
    assert isinstance(payload["config"]["env_file"], bool)
    assert isinstance(payload["config"]["config_file"], bool)
    assert payload["layers"]["api"]["service"] == "api"
    assert payload["layers"]["web"]["url"] == "http://localhost:4173"


def test_healthsave_layers_json_documents_product_layers() -> None:
    proc = subprocess.run(
        [str(CLI), "--json", "layers"],
        cwd="/tmp",
        text=True,
        capture_output=True,
        timeout=5,
        check=True,
    )

    payload = json.loads(proc.stdout)
    assert payload["layers"]["database"]["service"] == "db"
    assert payload["layers"]["api"]["required"] is True
    assert payload["layers"]["worker"]["service"] == "worker"
    assert payload["layers"]["web"]["description"] == "Primary insight-first web surface"
    assert payload["layers"]["grafana"]["service"] == "grafana"
    assert payload["layers"]["local_ai"]["profile"] == "local-ai"
    assert payload["layers"]["agents"]["service"] == "agents"


def test_healthsave_status_json_is_layer_aware() -> None:
    proc = subprocess.run(
        [str(CLI), "status", "--json"],
        cwd="/tmp",
        text=True,
        capture_output=True,
        timeout=25,
        check=True,
    )

    payload = json.loads(proc.stdout)
    assert payload["layers"]["database"]["service"] == "db"
    assert payload["layers"]["api"]["url"] == "http://localhost:8000"
    assert payload["layers"]["web"]["service"] == "web"
    assert payload["layers"]["grafana"]["required"] is True


def test_healthsave_install_cli_dry_run_is_discoverable() -> None:
    proc = subprocess.run(
        [str(CLI), "install-cli", "--dry-run"],
        cwd="/tmp",
        text=True,
        capture_output=True,
        timeout=5,
        check=True,
    )

    assert "Would install wrapper" in proc.stdout
    assert "Wrapper would execute" in proc.stdout
    assert str(CLI) in proc.stdout


def test_healthsave_install_and_uninstall_cli_wrapper(tmp_path: Path) -> None:
    proc = subprocess.run(
        [str(CLI), "install-cli", "--bin-dir", str(tmp_path), "--name", "healthsave-test"],
        cwd="/tmp",
        text=True,
        capture_output=True,
        timeout=5,
        check=True,
    )

    wrapper = tmp_path / "healthsave-test"
    assert "Installed healthsave-test" in proc.stdout
    assert wrapper.exists()
    assert str(CLI) in wrapper.read_text(encoding="utf-8")

    proc = subprocess.run(
        [str(CLI), "uninstall-cli", "--bin-dir", str(tmp_path), "--name", "healthsave-test"],
        cwd="/tmp",
        text=True,
        capture_output=True,
        timeout=5,
        check=True,
    )

    assert "Removed" in proc.stdout
    assert not wrapper.exists()


def test_healthsave_install_cli_upgrades_legacy_wrapper(tmp_path: Path) -> None:
    wrapper = tmp_path / "healthsave"
    wrapper.write_text(
        f'#!/usr/bin/env bash\nexec "{ROOT}/healthsave" "$@"\n',
        encoding="utf-8",
    )
    wrapper.chmod(0o755)

    proc = subprocess.run(
        [str(CLI), "install-cli", "--bin-dir", str(tmp_path)],
        cwd="/tmp",
        text=True,
        capture_output=True,
        timeout=5,
        check=True,
    )

    assert "Installed healthsave" in proc.stdout
    text = wrapper.read_text(encoding="utf-8")
    assert "# healthsave-wrapper:" in text


def test_healthsave_uninstall_cli_accepts_legacy_wrapper(tmp_path: Path) -> None:
    wrapper = tmp_path / "healthsave"
    wrapper.write_text(
        f'#!/usr/bin/env bash\nexec "{ROOT}/healthsave" "$@"\n',
        encoding="utf-8",
    )
    wrapper.chmod(0o755)

    proc = subprocess.run(
        [str(CLI), "uninstall-cli", "--bin-dir", str(tmp_path)],
        cwd="/tmp",
        text=True,
        capture_output=True,
        timeout=5,
        check=True,
    )

    assert "Removed" in proc.stdout
    assert not wrapper.exists()


def test_healthsave_install_cli_shell_escapes_checkout_path(tmp_path: Path) -> None:
    checkout = tmp_path / "checkout $(touch pwned)"
    bin_dir = tmp_path / "bin"
    checkout.mkdir()
    bin_dir.mkdir()
    shutil.copy(ROOT / "healthsave", checkout / "healthsave")
    shutil.copy(ROOT / "setup.sh", checkout / "setup.sh")

    subprocess.run(
        [
            str(checkout / "healthsave"),
            "install-cli",
            "--bin-dir",
            str(bin_dir),
            "--name",
            "healthsave-escaped",
        ],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        timeout=5,
        check=True,
    )
    subprocess.run(
        [str(bin_dir / "healthsave-escaped"), "--help"],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        timeout=5,
        check=True,
    )

    assert not (tmp_path / "pwned").exists()


def test_healthsave_uninstall_cli_refuses_unrelated_file(tmp_path: Path) -> None:
    wrapper = tmp_path / "healthsave"
    wrapper.write_text("#!/usr/bin/env bash\necho unrelated\n", encoding="utf-8")
    wrapper.chmod(0o755)

    proc = subprocess.run(
        [str(CLI), "uninstall-cli", "--bin-dir", str(tmp_path)],
        cwd="/tmp",
        text=True,
        capture_output=True,
        timeout=5,
    )

    assert proc.returncode == 1
    assert "does not look like" in proc.stderr
    assert wrapper.exists()


def test_healthsave_install_cli_ignores_same_name_elsewhere_on_path(tmp_path: Path) -> None:
    path_bin = tmp_path / "path-bin"
    target_bin = tmp_path / "target-bin"
    path_bin.mkdir()
    target_bin.mkdir()
    existing = path_bin / "healthsave"
    existing.write_text("#!/usr/bin/env bash\necho npm shim\n", encoding="utf-8")
    existing.chmod(0o755)

    proc = subprocess.run(
        [str(CLI), "install-cli", "--bin-dir", str(target_bin), "--name", "healthsave"],
        cwd="/tmp",
        env={**os.environ, "PATH": f"{path_bin}{os.pathsep}{os.environ['PATH']}"},
        text=True,
        capture_output=True,
        timeout=5,
        check=True,
    )

    wrapper = target_bin / "healthsave"
    assert "Installed healthsave" in proc.stdout
    assert wrapper.exists()
    assert str(CLI) in wrapper.read_text(encoding="utf-8")


def test_healthsave_uninstall_cli_requires_exact_wrapper_marker(tmp_path: Path) -> None:
    wrapper = tmp_path / "healthsave"
    wrapper.write_text(
        f"#!/usr/bin/env bash\n# mentions {CLI} but is not generated\n",
        encoding="utf-8",
    )
    wrapper.chmod(0o755)

    proc = subprocess.run(
        [str(CLI), "uninstall-cli", "--bin-dir", str(tmp_path)],
        cwd="/tmp",
        text=True,
        capture_output=True,
        timeout=5,
    )

    assert proc.returncode == 1
    assert "wrapper created by" in proc.stderr
    assert wrapper.exists()


def test_healthsave_uninstall_cli_dry_run_requires_exact_wrapper_marker(
    tmp_path: Path,
) -> None:
    wrapper = tmp_path / "healthsave"
    wrapper.write_text(
        f"#!/usr/bin/env bash\n# mentions {CLI} but is not generated\n",
        encoding="utf-8",
    )
    wrapper.chmod(0o755)

    proc = subprocess.run(
        [str(CLI), "uninstall-cli", "--bin-dir", str(tmp_path), "--dry-run"],
        cwd="/tmp",
        text=True,
        capture_output=True,
        timeout=5,
    )

    assert proc.returncode == 1
    assert "Would remove" not in proc.stdout
    assert "wrapper created by" in proc.stderr
    assert wrapper.exists()


def test_healthsave_install_cli_rejects_path_command_name(tmp_path: Path) -> None:
    proc = subprocess.run(
        [str(CLI), "install-cli", "--bin-dir", str(tmp_path), "--name", "../healthsave"],
        cwd="/tmp",
        text=True,
        capture_output=True,
        timeout=5,
    )

    assert proc.returncode == 2
    assert "simple executable name" in proc.stderr


def test_healthsave_wrapper_commands_reject_symlinks_without_force(tmp_path: Path) -> None:
    target = tmp_path / "healthsave"
    target.symlink_to(tmp_path / "elsewhere")

    install_proc = subprocess.run(
        [str(CLI), "install-cli", "--bin-dir", str(tmp_path)],
        cwd="/tmp",
        text=True,
        capture_output=True,
        timeout=5,
    )
    uninstall_proc = subprocess.run(
        [str(CLI), "uninstall-cli", "--bin-dir", str(tmp_path)],
        cwd="/tmp",
        text=True,
        capture_output=True,
        timeout=5,
    )

    assert install_proc.returncode == 1
    assert "symlink" in install_proc.stderr
    assert uninstall_proc.returncode == 1
    assert "symlink" in uninstall_proc.stderr


def test_healthsave_home_assistant_external_broker_skips_bundled_mosquitto(
    tmp_path: Path,
) -> None:
    checkout = tmp_path / "checkout"
    bin_dir = tmp_path / "bin"
    calls = tmp_path / "docker-args.txt"
    checkout.mkdir()
    bin_dir.mkdir()
    shutil.copy(ROOT / "healthsave", checkout / "healthsave")
    shutil.copy(ROOT / "setup.sh", checkout / "setup.sh")
    (checkout / ".env").write_text(
        "HA_MQTT_ENABLED=false\nHA_MQTT_BROKER=mqtt\n",
        encoding="utf-8",
    )
    docker = bin_dir / "docker"
    docker.write_text(
        "#!/usr/bin/env bash\n"
        'if [ "$1" = "info" ]; then exit 0; fi\n'
        f"printf '%s\\n' \"$*\" >> {calls}\n"
        "exit 0\n",
        encoding="utf-8",
    )
    docker.chmod(0o755)
    curl = bin_dir / "curl"
    curl.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    curl.chmod(0o755)

    proc = subprocess.run(
        [str(checkout / "healthsave"), "up", "--home-assistant"],
        cwd="/tmp",
        env={
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "HA_MQTT_BROKER": "mqtt.home.arpa",
        },
        text=True,
        capture_output=True,
        timeout=5,
        check=True,
    )

    args = calls.read_text(encoding="utf-8")
    assert "--profile home-assistant" in args
    assert "--profile mosquitto" not in args
    assert "Including bundled MQTT broker" not in proc.stdout
    env = (checkout / ".env").read_text(encoding="utf-8").splitlines()
    assert "HA_MQTT_BROKER=mqtt.home.arpa" in env
    assert "HA_MQTT_BROKER=mqtt" not in env

    # The next start without the address in front keeps it, and stays off the bundled broker.
    calls.unlink()
    later_env = {k: v for k, v in os.environ.items() if k != "HA_MQTT_BROKER"}
    later_env["PATH"] = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
    subprocess.run(
        [str(checkout / "healthsave"), "up", "--home-assistant"],
        cwd="/tmp",
        env=later_env,
        text=True,
        capture_output=True,
        timeout=5,
        check=True,
    )
    assert "--profile mosquitto" not in calls.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("running", "start_lines"),
    [
        ("db api web", []),
        ("db api mqtt homeassistant-mqtt", ["healthsave up --mqtt --home-assistant"]),
        ("db api homeassistant-mqtt", ["healthsave up --home-assistant"]),
        ("api ollama agents", ["healthsave up --ai --agents"]),
        ("api tailscale", ["docker compose --profile tailscale up -d tailscale"]),
    ],
)
def test_down_stops_the_optional_services_and_says_how_to_start_them_again(
    tmp_path: Path, running: str, start_lines: list[str]
) -> None:
    checkout = tmp_path / "checkout"
    bin_dir = tmp_path / "bin"
    calls = tmp_path / "docker-args.txt"
    checkout.mkdir()
    bin_dir.mkdir()
    for name in ("healthsave", "setup.sh"):
        shutil.copy(ROOT / name, checkout / name)
    docker = bin_dir / "docker"
    docker.write_text(
        f"#!/usr/bin/env bash\nprintf '%s\\n' \"$*\" >> {calls}\n"
        f"case \"$*\" in *'ps --services') printf '%s\\n' {running} ;; esac\n",
        encoding="utf-8",
    )
    docker.chmod(0o755)

    proc = subprocess.run(
        [str(checkout / "healthsave"), "down"],
        cwd="/tmp",
        env={**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"},
        text=True,
        capture_output=True,
        timeout=5,
        check=True,
    )

    down = [line for line in calls.read_text(encoding="utf-8").splitlines() if " down" in line]
    assert down == ["compose --profile * down"]
    said = [line for line in (proc.stdout + proc.stderr).splitlines() if "running too" in line]
    assert len(said) == len(start_lines)
    assert all(line.endswith(start) for line, start in zip(said, start_lines, strict=True))


def _names_after_home_assistant_up(tmp_path: Path, env_text: str) -> str:
    checkout = tmp_path / "checkout"
    bin_dir = tmp_path / "bin"
    checkout.mkdir()
    bin_dir.mkdir()
    shutil.copy(ROOT / "healthsave", checkout / "healthsave")
    shutil.copy(ROOT / "setup.sh", checkout / "setup.sh")
    (checkout / ".env").write_text(env_text, encoding="utf-8")
    for name in ("docker", "curl"):
        fake = bin_dir / name
        fake.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
        fake.chmod(0o755)
    subprocess.run(
        [str(checkout / "healthsave"), "up", "--home-assistant"],
        cwd="/tmp",
        env={**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        timeout=10,
        check=True,
    )
    return (checkout / ".env").read_text(encoding="utf-8")


OLD_HA_NAMES = (
    "HA_MQTT_STATE_TOPIC_PREFIX=healthsave\n"
    "HA_MQTT_DEVICE_IDENTIFIER=healthsave\n"
    "HA_MQTT_DEVICE_NAME=HealthSave\n"
)


def test_first_home_assistant_start_replaces_the_old_installer_names(tmp_path: Path) -> None:
    env = _names_after_home_assistant_up(tmp_path, "HA_MQTT_ENABLED=false\n" + OLD_HA_NAMES)
    assert env == (
        "HA_MQTT_ENABLED=true\n"
        "HA_MQTT_STATE_TOPIC_PREFIX=observatory\n"
        "HA_MQTT_DEVICE_IDENTIFIER=observatory\n"
        "HA_MQTT_DEVICE_NAME=HealthSave Observatory\n"
    )


def test_home_assistant_names_already_in_use_or_chosen_stay(tmp_path: Path) -> None:
    in_use = "HA_MQTT_ENABLED=true\n" + OLD_HA_NAMES
    (tmp_path / "a").mkdir()
    assert _names_after_home_assistant_up(tmp_path / "a", in_use) == in_use
    chosen = OLD_HA_NAMES.replace("NAME=HealthSave", "NAME=My Watch")
    (tmp_path / "b").mkdir()
    env = _names_after_home_assistant_up(tmp_path / "b", "HA_MQTT_ENABLED=false\n" + chosen)
    assert env == "HA_MQTT_ENABLED=true\n" + chosen


def test_healthsave_unknown_command_exits_with_help() -> None:
    proc = subprocess.run(
        [str(CLI), "wat"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=2,
    )

    assert proc.returncode == 2
    assert "Unknown command: wat" in proc.stderr
    assert "Usage:\n  healthsave <command>" in proc.stdout


@pytest.mark.parametrize(
    ("settings", "overrides", "base"),
    [
        ("API_HOST_PORT=127.0.0.1:8000\n", {}, "http://127.0.0.1:8000"),
        ("API_HOST_PORT=192.168.1.20:8123\n", {}, "http://192.168.1.20:8123"),
        ("API_HOST_PORT=0.0.0.0:8000\n", {}, "http://localhost:8000"),
        ("API_HOST_PORT=[::]:8123\n", {}, "http://localhost:8123"),
        ("API_HOST_PORT=[::1]:8000\n", {}, "http://[::1]:8000"),
        ("API_HOST_PORT='[::1]:8123' # local\n", {}, "http://[::1]:8123"),
        ("API_HOST_PORT=:8123\n", {}, "http://localhost:8123"),
        ("API_HOST_PORT=8000 # note\n", {}, "http://localhost:8000"),
        (' API_HOST_PORT = "8123"  # note\r\n', {}, "http://localhost:8123"),
        ("API_HOST_PORT=8123\r\n", {}, "http://localhost:8123"),
        ("API_HOST_PORT=8000\nAPI_HOST_PORT=8123\n", {}, "http://localhost:8123"),
        ('API_HOST_PORT="8123"\n', {}, "http://localhost:8123"),
        ("export API_HOST_PORT=8123\n", {}, "http://localhost:8123"),
        ('  export\tAPI_HOST_PORT = "8123" # note\n', {}, "http://localhost:8123"),
        ("API_HOST_PORT=8000\nexport API_HOST_PORT=8123\n", {}, "http://localhost:8123"),
        ("exportAPI_HOST_PORT=8123\n", {}, "http://localhost:8000"),
        ("export API_URL=http://example.test:9000/\n", {}, "http://example.test:9000"),
        ("API_HOST_PORT=8123\n", {"API_HOST_PORT": "8765"}, "http://localhost:8765"),
        ("API_HOST_PORT=8123\nAPI_URL=http://example.test:9000/\n", {}, "http://example.test:9000"),
        ("API_HOST_PORT=8123\n", {"API_URL": "http://example.test/api"}, "http://example.test/api"),
        ("", {}, "http://localhost:8000"),
    ],
)
def test_api_address_for_up_status_and_doctor(tmp_path, settings, overrides, base):
    for name in ("healthsave", "setup.sh"):
        shutil.copy(ROOT / name, tmp_path / name)
    (tmp_path / ".env").write_text(settings)
    for name, body in [("docker", "exit 0"), ("curl", 'echo "$*" >> calls')]:
        fake = tmp_path / name
        fake.write_text(f"#!/bin/sh\n{body}\n")
        fake.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"}
    for key in ("API_HOST_PORT", "API_URL"):
        env.pop(key, None)
    for command in ("up", "status", "doctor"):
        args = [] if command == "up" else ["--json"]
        (tmp_path / "calls").write_text("")
        proc = subprocess.run(
            [str(tmp_path / "healthsave"), command, *args],
            cwd="/tmp",
            env={**env, **overrides},
            text=True,
            capture_output=True,
            timeout=8,
        )
        if command == "doctor":
            assert proc.returncode == 1  # the fake Docker has no running services
        else:
            assert proc.returncode == 0, proc.stderr
        if command != "up":
            assert json.loads(proc.stdout)["layers"]["api"]["url"] == base
        if command != "status":
            calls = (tmp_path / "calls").read_text().splitlines()
            assert [c.split()[-1] for c in calls if "/ready" in c] == [f"{base}/ready"]


def test_pairing_address_uses_the_lan_ip_and_only_the_published_port(tmp_path):
    shutil.copy(ROOT / "setup.sh", tmp_path / "setup.sh")
    (tmp_path / ".env").write_text("API_HOST_PORT=[::1]:8123\n")
    result = subprocess.check_output(
        [
            "bash",
            "-c",
            "HEALTHSAVE_SETUP_TEST=1 source ./setup.sh; "
            "detect_lan_ip() { echo 192.0.2.10; }; default_server_url",
        ],
        cwd=tmp_path,
        env={k: v for k, v in os.environ.items() if k != "API_HOST_PORT"},
        text=True,
    )
    assert result == "http://192.0.2.10:8123"
