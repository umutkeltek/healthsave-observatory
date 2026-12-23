"""Tests for pure setup.sh helpers."""

from __future__ import annotations

import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_setup_helpers_update_config_without_running_docker(tmp_path):
    config_path = tmp_path / "config.yaml"
    script = f"""
set -euo pipefail
export HEALTHSAVE_SETUP_TEST=1
source "{ROOT / "setup.sh"}"
CONFIG_FILE="{config_path}"
CONFIG_EXAMPLE="{ROOT / "config.yaml.example"}"
cp "$CONFIG_EXAMPLE" "$CONFIG_FILE"
set_config_daily_briefing_enabled true
set_config_llm_model "llama3.2:1b"
"""

    subprocess.run(["bash", "-c", script], check=True)

    data = yaml.safe_load(config_path.read_text())
    assert data["analysis"]["daily_briefing"]["enabled"] is True
    assert data["llm"]["model"] == "llama3.2:1b"


def test_setup_helpers_can_disable_daily_briefing(tmp_path):
    config_path = tmp_path / "config.yaml"
    script = f"""
set -euo pipefail
export HEALTHSAVE_SETUP_TEST=1
source "{ROOT / "setup.sh"}"
CONFIG_FILE="{config_path}"
CONFIG_EXAMPLE="{ROOT / "config.yaml.example"}"
cp "$CONFIG_EXAMPLE" "$CONFIG_FILE"
set_config_daily_briefing_enabled true
set_config_daily_briefing_enabled false
"""

    subprocess.run(["bash", "-c", script], check=True)

    data = yaml.safe_load(config_path.read_text())
    assert data["analysis"]["daily_briefing"]["enabled"] is False


def test_detect_lan_ip_prefers_windows_host_ip_under_wsl(tmp_path):
    fake_bin = tmp_path / "bin"
    powershell_args = tmp_path / "powershell-args.txt"
    fake_bin.mkdir()
    (fake_bin / "uname").write_text("#!/usr/bin/env bash\nprintf 'Linux\\n'\n", encoding="utf-8")
    (fake_bin / "powershell.exe").write_text(
        "#!/usr/bin/env bash\n"
        f"printf '%s\\n' \"$*\" > '{powershell_args}'\n"
        "printf '192.168.1.50\\r\\n'\n",
        encoding="utf-8",
    )
    (fake_bin / "hostname").write_text(
        "#!/usr/bin/env bash\nprintf '172.20.10.2 10.0.0.2\\n'\n",
        encoding="utf-8",
    )
    for executable in fake_bin.iterdir():
        executable.chmod(0o755)

    script = f"""
    set -euo pipefail
    export HEALTHSAVE_SETUP_TEST=1
    export HEALTHSAVE_TEST_WSL=1
    export PATH="{fake_bin}:$PATH"
    source "{ROOT / "setup.sh"}"
    detect_lan_ip
    """

    proc = subprocess.run(
        ["bash", "-c", script],
        text=True,
        capture_output=True,
        check=True,
    )

    assert proc.stdout.strip() == "192.168.1.50"
    command = powershell_args.read_text(encoding="utf-8")
    assert "Get-NetIPConfiguration" in command
    assert "Get-NetIPInterface" in command
    assert "InterfaceMetric" in command


def _lan_ip(tmp_path: Path, tools: dict[str, str]) -> str:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for name, body in {"uname": "echo Linux", **tools}.items():
        (fake_bin / name).write_text(f"#!/usr/bin/env bash\n{body}\n", encoding="utf-8")
        (fake_bin / name).chmod(0o755)
    script = f"""
    set -euo pipefail
    export HEALTHSAVE_SETUP_TEST=1
    export PATH="{fake_bin}:$PATH"
    source "{ROOT / "setup.sh"}"
    detect_lan_ip
    """
    return subprocess.run(
        ["bash", "-c", script], text=True, capture_output=True, check=True
    ).stdout.strip()


def test_detect_lan_ip_skips_docker_bridges_listed_first(tmp_path):
    """The address goes into the pairing code: a phone cannot reach a Docker bridge."""
    addresses = (
        "3: docker0    inet 172.17.0.1/16 scope global docker0\n"
        "4: br-f9f6e41436c6    inet 172.18.0.1/16 scope global br-f9f6e41436c6\n"
        "9: eth0    inet 192.168.1.20/24 scope global eth0"
    )
    tools = {
        "hostname": "echo '172.18.0.1 192.168.1.20 '",
        "ip": f"cat <<'EOF'\n{addresses}\nEOF",
    }
    assert _lan_ip(tmp_path, tools) == "192.168.1.20"


def test_detect_lan_ip_keeps_a_home_bridge(tmp_path):
    """A bridge someone made, such as br-lan, carries the home address."""
    addresses = (
        "2: br-lan    inet 192.168.1.5/24 scope global br-lan\n"
        "3: docker0    inet 172.17.0.1/16 scope global docker0"
    )
    ip = f"cat <<'EOF'\n{addresses}\nEOF"
    for listed in ("echo '172.17.0.1 192.168.1.5 2001:db8::5 '", "exit 1"):
        tmp = tmp_path / str(len(listed))
        tmp.mkdir()
        assert _lan_ip(tmp, {"hostname": listed, "ip": ip}) == "192.168.1.5"


def test_detect_lan_ip_never_offers_a_bare_ipv6_address(tmp_path):
    """`http://2001:db8::5:8000` is no address a phone can open."""
    tools = {
        "hostname": "echo '172.17.0.1 2001:db8::5 '",
        "ip": "echo '3: docker0    inet 172.17.0.1/16 scope global docker0'",
    }
    assert ":" not in _lan_ip(tmp_path, tools)


def test_detect_lan_ip_uses_hostname_when_ip_shows_nothing(tmp_path):
    tools = {"hostname": "echo '192.168.1.20 172.17.0.1 '", "ip": "exit 1"}
    assert _lan_ip(tmp_path, tools) == "192.168.1.20"


def test_setup_helpers_toggle_anomaly_detection_with_ai(tmp_path):
    config_path = tmp_path / "config.yaml"
    script = f"""
set -euo pipefail
export HEALTHSAVE_SETUP_TEST=1
source "{ROOT / "setup.sh"}"
CONFIG_FILE="{config_path}"
CONFIG_EXAMPLE="{ROOT / "config.yaml.example"}"
cp "$CONFIG_EXAMPLE" "$CONFIG_FILE"
set_config_anomaly_detection_enabled true
set_config_anomaly_detection_enabled false
set_config_anomaly_detection_enabled true
"""

    subprocess.run(["bash", "-c", script], check=True)

    data = yaml.safe_load(config_path.read_text())
    assert data["analysis"]["anomaly_detection"]["enabled"] is True


def test_setup_env_file_includes_optional_source_plugin_keys(tmp_path):
    env_path = tmp_path / ".env"
    script = f"""
set -euo pipefail
export HEALTHSAVE_SETUP_TEST=1
source "{ROOT / "setup.sh"}"
ENV_FILE="{env_path}"
write_env_file "db-pass" "grafana-pass" "api-key"
"""

    subprocess.run(["bash", "-c", script], check=True)

    body = env_path.read_text()
    for key in (
        "HDH_TOKEN_ENC_KEY=",
        "WHOOP_CLIENT_ID=",
        "WHOOP_CLIENT_SECRET=",
        "WHOOP_REDIRECT_URI=",
        "WHOOP_POLL_CRON=",
        "AMAZFIT_APP_TOKEN=",
        "AMAZFIT_USER_ID=",
        "AMAZFIT_REGION=us",
        "AMAZFIT_POLL_CRON=",
    ):
        assert key in body


def test_setup_makes_the_key_that_locks_stored_passwords(tmp_path):
    """Without it Settings cannot store a password or a token for messages."""
    from cryptography.fernet import Fernet

    script = f"""
set -euo pipefail
export HEALTHSAVE_SETUP_TEST=1
source "{ROOT / "setup.sh"}"
ENV_FILE="$1"
write_env_file "db-pass" "grafana-pass" "api-key"
rand_storage_key
printf '\\n'
command() {{ [ "$2" != openssl ] && builtin command "$@"; }}
rand_storage_key
"""
    keys = []
    for name in ("first.env", "second.env"):
        done = subprocess.run(
            ["bash", "-c", script, "bash", str(tmp_path / name)],
            check=True,
            capture_output=True,
            text=True,
        )
        body = (tmp_path / name).read_text()
        keys += [line.split("=", 1)[1] for line in body.splitlines() if "_ENC_KEY=" in line]
        keys += done.stdout.split()[-2:]

    assert len(keys) == len(set(keys)) == 6
    for key in keys:
        assert Fernet(key).decrypt(Fernet(key).encrypt(b"topic")) == b"topic"


def test_setup_env_file_includes_home_assistant_mqtt_keys(tmp_path):
    env_path = tmp_path / ".env"
    script = f"""
set -euo pipefail
export HEALTHSAVE_SETUP_TEST=1
source "{ROOT / "setup.sh"}"
ENV_FILE="{env_path}"
write_env_file "db-pass" "grafana-pass" "api-key"
"""

    subprocess.run(["bash", "-c", script], check=True)

    body = env_path.read_text()
    for key in (
        "HA_MQTT_ENABLED=false",
        "HA_MQTT_BROKER=mqtt",
        "HA_MQTT_PORT=1883",
        "HA_MQTT_USERNAME=",
        "HA_MQTT_PASSWORD=",
        "HA_MQTT_DISCOVERY_PREFIX=homeassistant",
        "HA_MQTT_STATE_TOPIC_PREFIX=observatory",
        "HA_MQTT_DEVICE_IDENTIFIER=observatory",
        "HA_MQTT_DEVICE_NAME=HealthSave Observatory",
        "HA_MQTT_LEGACY_STATE_TOPIC_PREFIX=",
        "HA_MQTT_LEGACY_DEVICE_IDENTIFIER=",
        "HA_MQTT_LEGACY_DEVICE_NAME=",
        "HA_MQTT_PUBLISH_INTERVAL_SECONDS=60",
        "MOSQUITTO_PORT=1883",
    ):
        assert key in body


def test_setup_start_services_enables_local_ai_profile_for_ollama():
    script = f"""
set -euo pipefail
export HEALTHSAVE_SETUP_TEST=1
source "{ROOT / "setup.sh"}"

compose_up() {{
    printf '%s\\n' "$*"
}}

start_compose_services 1
start_compose_services 0
"""

    proc = subprocess.run(
        ["bash", "-c", script],
        text=True,
        capture_output=True,
        check=True,
    )

    assert proc.stdout.splitlines() == [
        "--profile local-ai up -d",
        "up -d",
    ]
