"""A fresh install starts on the first try: the database is waited for over TCP,
config.yaml stays readable by the containers, and doctor keeps passwords out of
the output people paste into issues."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
GRAFANA_PW = "grafana-secret-0123456789abcdef"


def test_db_healthcheck_waits_for_tcp_not_the_init_socket() -> None:
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    db = text.split("\n  db:\n", 1)[1].split("\n  migrate:\n", 1)[0]
    migrate = text.split("\n  migrate:\n", 1)[1].split("\n  api:\n", 1)[0]
    assert '"pg_isready -h 127.0.0.1 -U healthsave"' in db
    assert "start_period:" in db
    assert "db:\n        condition: service_healthy" in migrate


def test_the_database_has_room_for_long_histories_without_a_file_edit() -> None:
    """`healthsave update` stops on an edited tracked file, so the setting lives in .env."""
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    db = text.split("\n  db:\n", 1)[1].split("\n  migrate:\n", 1)[0]
    assert "max_locks_per_transaction=${DB_MAX_LOCKS_PER_TRANSACTION:-1024}" in db
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "\nDB_MAX_LOCKS_PER_TRANSACTION=\n" in example


def test_the_database_starts_with_its_usage_reports_off() -> None:
    db = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]["db"]
    assert db["command"][-2:] == ["-c", "timescaledb.telemetry_level=off"]


def _first_start_memory(tmp_path: Path, files: dict[str, str], preset: str = "") -> str:
    """What the database image's tuning script sees after our first-start file is sourced."""
    cgroup = tmp_path / "cgroup"
    cgroup.mkdir()
    for name, text in files.items():
        (cgroup / name).write_text(text, encoding="utf-8")
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal:        3884492 kB\nMemFree:  100 kB\n", encoding="utf-8")
    script = (ROOT / "db" / "first-start-memory.sh").read_text(encoding="utf-8")
    script = script.replace("/sys/fs/cgroup", str(cgroup)).replace("/proc/meminfo", str(meminfo))
    sourced = tmp_path / "first-start-memory.sh"
    sourced.write_text(script, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "TS_TUNE_MEMORY"}
    if preset:
        env["TS_TUNE_MEMORY"] = preset
    return subprocess.run(
        ["bash", "-c", f'set -Eeo pipefail; . "{sourced}"; printenv TS_TUNE_MEMORY || true'],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    ).stdout.strip()


def test_first_start_without_a_memory_controller_uses_the_machine_memory(tmp_path: Path) -> None:
    """Raspberry Pi OS ships with the memory controller off: cgroup v2 has no memory.max,
    the image's tuning script then reads 0 bytes, panics, and the install stops."""
    assert _first_start_memory(tmp_path, {"cgroup.controllers": "cpuset cpu io pids\n"}) == "3793MB"


def test_first_start_leaves_other_machines_and_own_values_alone(tmp_path: Path) -> None:
    for number, (files, preset) in enumerate(
        [
            ({"cgroup.controllers": "cpu memory\n", "memory.max": "max\n"}, ""),
            ({}, ""),
            ({"cgroup.controllers": "cpu\n"}, "1GB"),
        ]
    ):
        folder = tmp_path / str(number)
        folder.mkdir()
        assert _first_start_memory(folder, files, preset) == preset


def test_first_start_memory_is_set_before_the_image_tunes() -> None:
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    folder = "/docker-entrypoint-initdb.d/"
    line = next(row for row in text.splitlines() if "./db/first-start-memory.sh:" in row)
    name = line.split(folder, 1)[1].split(":", 1)[0]
    assert name < "001_timescaledb_tune.sh"
    assert not _mode(ROOT / "db" / "first-start-memory.sh") & 0o111, "sourced, so its value stays"


def _setup_snippet(workdir: Path, snippet: str) -> str:
    script = f"""
set -euo pipefail
export HEALTHSAVE_SETUP_TEST=1
source "{ROOT / "setup.sh"}"
cd "{workdir}"
{snippet}
"""
    return subprocess.run(["bash", "-c", script], check=True, capture_output=True, text=True).stdout


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_new_config_is_readable_by_containers_under_strict_umask(tmp_path: Path) -> None:
    shutil.copy(ROOT / "config.yaml.example", tmp_path / "config.yaml.example")
    _setup_snippet(
        tmp_path,
        "umask 077\nwrite_config_from_example\nenable_local_analysis_jobs\n"
        'set_config_llm_model "llama3.2:3b"',
    )
    config = tmp_path / "config.yaml"
    assert _mode(config) == 0o644
    text = config.read_text(encoding="utf-8")
    assert 'model: "llama3.2:3b"' in text
    assert not list(tmp_path.glob("config.yaml.tmp.*"))


def test_config_edits_keep_the_existing_file_mode_and_inode(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    shutil.copy(ROOT / "config.yaml.example", config)
    config.chmod(0o640)
    inode = config.stat().st_ino
    _setup_snippet(tmp_path, "umask 077\nenable_local_analysis_jobs")
    assert _mode(config) == 0o640
    assert config.stat().st_ino == inode


def test_files_mounted_from_a_strict_umask_clone_become_readable(tmp_path: Path) -> None:
    schema = tmp_path / "db" / "schema.sql"
    dashboards = tmp_path / "deploy" / "grafana" / "dashboards"
    dashboards.mkdir(parents=True)
    schema.parent.mkdir()
    schema.write_text("select 1;\n", encoding="utf-8")
    board = dashboards / "health.json"
    board.write_text("{}\n", encoding="utf-8")
    for path in (schema, board):
        path.chmod(0o600)
    for path in (dashboards, dashboards.parent):
        path.chmod(0o700)
    _setup_snippet(tmp_path, "umask 077\nmake_mounted_files_readable")
    assert _mode(schema) == 0o644
    assert _mode(board) == 0o644
    assert _mode(dashboards) == 0o755
    assert _mode(dashboards.parent) == 0o755


def test_every_checkout_mount_in_compose_is_made_readable() -> None:
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    mounts = {
        line.split("- ./", 1)[1].split(":", 1)[0]
        for line in text.splitlines()
        if line.strip().startswith("- ./")
    }
    listed = _setup_snippet(ROOT, 'printf "%s" "$CHECKOUT_MOUNTS"').split()
    for mount in mounts:
        assert any(mount == item or mount.startswith(item + "/") for item in listed), mount


def _fake(bin_dir: Path, name: str, body: str) -> None:
    path = bin_dir / name
    path.write_text(f"#!/usr/bin/env bash\n{body}\n", encoding="utf-8")
    path.chmod(0o755)


def _healthy_checkout(tmp_path: Path, config_mode: int) -> tuple[Path, Path]:
    checkout = tmp_path / "checkout"
    bin_dir = tmp_path / "bin"
    checkout.mkdir()
    bin_dir.mkdir()
    for name in ("healthsave", "setup.sh", ".env.example", "config.yaml.example"):
        shutil.copy(ROOT / name, checkout / name)
    (checkout / "apps/web").mkdir(parents=True)
    shutil.copy(ROOT / "apps/web/pairing.sh", checkout / "apps/web/pairing.sh")
    (checkout / ".env").write_text(
        f"DB_PASSWORD=db-secret\nGRAFANA_PASSWORD={GRAFANA_PW}\n"
        "API_KEY=0123456789abcdef0123456789abcdef0123456789abcdef\n",
        encoding="utf-8",
    )
    shutil.copy(ROOT / "config.yaml.example", checkout / "config.yaml")
    (checkout / "config.yaml").chmod(config_mode)
    _fake(
        bin_dir,
        "docker",
        'case "$*" in\n'
        '  "compose ps"*) printf "db|running|0\\nmigrate|exited|0\\napi|running|0\\n'
        'worker|running|0\\nweb|running|0\\ngrafana|running|0\\n" ;;\n'
        "  *) exit 0 ;;\n"
        "esac",
    )
    _fake(bin_dir, "curl", "exit 0")
    return checkout, bin_dir


def _doctor(checkout: Path, bin_dir: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(checkout / "healthsave"), "doctor"],
        cwd="/tmp",
        env={**os.environ, "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin"},
        text=True,
        capture_output=True,
        timeout=30,
        stdin=subprocess.DEVNULL,
    )


def test_doctor_does_not_print_the_grafana_password(tmp_path: Path) -> None:
    checkout, bin_dir = _healthy_checkout(tmp_path, 0o644)
    proc = _doctor(checkout, bin_dir)
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out
    assert "HealthSave Observatory ready." in out
    assert GRAFANA_PW not in out
    assert "GRAFANA_PASSWORD in .env" in out
    assert "readable only by you" not in out


def test_doctor_warns_when_config_is_private_to_the_owner(tmp_path: Path) -> None:
    checkout, bin_dir = _healthy_checkout(tmp_path, 0o600)
    proc = _doctor(checkout, bin_dir)
    out = proc.stdout + proc.stderr
    assert "config.yaml is readable only by you" in out
    assert "chmod 644 config.yaml" in out


def test_basic_setup_waits_for_grafana_before_it_reports(tmp_path: Path) -> None:
    checkout, bin_dir = _healthy_checkout(tmp_path, 0o644)
    (checkout / ".env").unlink()
    (checkout / "config.yaml").unlink()
    calls = tmp_path / "curl-calls"
    _fake(bin_dir, "curl", f'printf "%s\\n" "$*" >> "{calls}"\nexit 0')
    proc = subprocess.run(
        [str(checkout / "healthsave"), "setup", "basic", "--no-input"],
        cwd="/tmp",
        env={**os.environ, "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin"},
        text=True,
        capture_output=True,
        timeout=30,
        stdin=subprocess.DEVNULL,
    )
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out
    assert "Grafana ready." in out
    assert "localhost:3000/api/health" in calls.read_text(encoding="utf-8")
    assert out.index("Grafana ready.") < out.index("HealthSave Observatory ready.")


def test_setup_and_doctor_warn_without_printing_inline_llm_key(tmp_path: Path) -> None:
    checkout, bin_dir = _healthy_checkout(tmp_path, 0o644)
    config = checkout / "config.yaml"
    original = config.read_text().replace('api_key: ""', 'api_key: "example#private"')
    config.write_text(original)
    for args in (("doctor",), ("doctor", "--json"), ("setup", "basic", "--no-input")):
        proc = subprocess.run(
            [str(checkout / "healthsave"), *args],
            cwd=checkout,
            env={**os.environ, "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin"},
            text=True,
            capture_output=True,
            timeout=30,
            stdin=subprocess.DEVNULL,
        )
        assert proc.returncode == 0, proc.stderr
        assert "example#private" not in proc.stdout + proc.stderr
        assert "config.yaml" in proc.stderr and "LLM_API_KEY in .env" in proc.stderr
        if "--json" in args:
            assert json.loads(proc.stdout)["ok"] is True
        assert config.read_text() == original


def test_doctor_avoids_advising_public_read_on_a_key(tmp_path: Path) -> None:
    checkout, bin_dir = _healthy_checkout(tmp_path, 0o600)
    (checkout / "config.yaml").write_text("llm:\n  api_key: example-value # optional\n")
    proc = _doctor(checkout, bin_dir)
    assert "LLM_API_KEY in .env" in proc.stderr
    assert "chmod 644" not in proc.stderr
    assert "example-value" not in proc.stdout + proc.stderr


def test_doctor_ignores_empty_and_commented_keys(tmp_path: Path) -> None:
    checkout, bin_dir = _healthy_checkout(tmp_path, 0o644)
    (checkout / "config.yaml").write_text("llm:\n  # api_key: example\n  api_key: ''  # unused\n")
    proc = _doctor(checkout, bin_dir)
    assert proc.returncode == 0
    assert "LLM_API_KEY" not in proc.stderr


def test_doctor_warns_on_inline_yaml_mapping(tmp_path: Path) -> None:
    checkout, bin_dir = _healthy_checkout(tmp_path, 0o644)
    (checkout / "config.yaml").write_text('llm: {provider: ollama, "api_key": "example-value"}\n')
    proc = _doctor(checkout, bin_dir)
    assert "LLM_API_KEY in .env" in proc.stderr
    assert "example-value" not in proc.stdout + proc.stderr
