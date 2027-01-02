"""Docs should describe the shipped surface, not an older migration state."""

from __future__ import annotations

import json
import re
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import yaml
from analysis.statistical.scoring import compute_recovery_score
from contracts._base import Provenance
from normalization import normalize_apple_batch
from storage.timescale.export import METRIC_EXPORTS
from storage.timescale.measurements import sleep_session_rows

ROOT = Path(__file__).resolve().parents[1]


def test_grafana_doc_lists_all_shipped_dashboards():
    grafana = (ROOT / "docs" / "surfaces" / "grafana.md").read_text()

    for expected in (
        "HealthSave Overview",
        "Activity & Movement",
        "Heart",
        "Sleep",
        "Insights",
        "Workouts",
    ):
        assert expected in grafana


def test_source_plugin_readmes_match_worker_and_ingest_state():
    whoop = (ROOT / "plugins" / "sources" / "whoop" / "README.md").read_text()
    amazfit = (ROOT / "plugins" / "sources" / "amazfit" / "README.md").read_text()

    assert "worker scheduler registration" not in whoop
    assert "remaining piece" not in whoop
    assert "raises `NotImplementedError`" not in amazfit
    assert "H-ingest ships" in amazfit


def test_source_plugin_runtime_docs_match_amazfit_ingest_state():
    docs = [
        ROOT / ".env.example",
        ROOT / "apps" / "worker" / "worker" / "sources.py",
        ROOT / "plugins" / "sources" / "amazfit" / "__init__.py",
    ]
    combined = "\n".join(path.read_text() for path in docs)

    assert "Amazfit/Zepp next" not in combined
    assert "Amazfit next" not in combined
    assert "AmazfitSource shell raises NotImplementedError" not in combined
    assert "until the H-ingest commit lands" not in combined


def test_source_plugin_capabilities_cover_manifest_emits():
    required_fields = {
        "delivery",
        "record_shape",
        "aggregation_scope",
        "credential_ownership",
        "identity_priority",
    }
    manifest_paths = sorted((ROOT / "plugins" / "sources").glob("*/plugin.yaml"))
    assert manifest_paths

    for path in manifest_paths:
        manifest = yaml.safe_load(path.read_text())
        rel = path.relative_to(ROOT)
        assert manifest["kind"] == "source"

        capabilities = manifest.get("source_capabilities") or []
        assert capabilities, f"{rel} missing source_capabilities"

        covered_metrics: set[str] = set()
        for capability in capabilities:
            assert capability["plugin_id"] == manifest["id"], rel
            assert capability.get("metrics"), f"{rel} has a capability without metrics"
            assert required_fields <= set(capability), (
                f"{rel} has incomplete source capability metadata"
            )
            assert capability["identity_priority"], f"{rel} has empty identity_priority"
            covered_metrics.update(capability["metrics"])

        emitted_metrics = set(manifest.get("emits") or [])
        assert covered_metrics == emitted_metrics, (
            f"{rel} source_capabilities must exactly cover emits; "
            f"missing={sorted(emitted_metrics - covered_metrics)} "
            f"extra={sorted(covered_metrics - emitted_metrics)}"
        )


def test_source_plugin_docs_use_docker_safe_operator_commands():
    docs = [
        ROOT / ".env.example",
        ROOT / "setup.sh",
        ROOT / "plugins" / "sources" / "whoop" / "README.md",
        ROOT / "plugins" / "sources" / "amazfit" / "README.md",
    ]
    combined = "\n".join(path.read_text() for path in docs)

    bad_bare_keygen = [
        line
        for line in combined.splitlines()
        if line.strip().startswith(
            ("python -c", "#   python -c", "HDH_TOKEN_ENC_KEY=<run `python -c")
        )
    ]
    assert bad_bare_keygen == []
    assert "docker compose run --rm --no-deps --build api python -c" in combined
    assert "docker compose run --rm --build api python scripts/whoop_authorize.py" in combined
    assert "docker compose run --rm --build api python scripts/amazfit_authorize.py" in combined


def test_public_docs_describe_healthsave_delivery_receipts():
    docs = [
        ROOT / "API.md",
        ROOT / "contracts" / "IOS_CROSS_CHECK.md",
    ]
    combined = "\n".join(path.read_text() for path in docs)

    for expected in (
        "receipt_id",
        "sync_run_id",
        "records_received",
        "records_accepted",
        "verification_level",
        "delivery_receipt",
    ):
        assert expected in combined

    reserved_phrase = "not yet" + " — reserved for future dedup"
    assert reserved_phrase not in combined
    assert "not yet" not in combined.lower()


def test_api_docs_split_core_contract_from_optional_datahub_receipts():
    api = (ROOT / "API.md").read_text()
    compatibility = api.split("## Compatibility tiers", 1)[1].split(
        "### `GET /api/v2/setup/diagnostics`",
        1,
    )[0]

    assert "Core app/setup contract" in compatibility
    for endpoint in (
        "`GET /api/health`",
        "`GET /api/apple/status`",
        "`POST /api/apple/batch`",
    ):
        assert endpoint in compatibility
    assert "successful `2xx`" in compatibility
    assert "Recommended retry-safe behavior" in compatibility
    assert "Optional Data Hub extensions" in compatibility
    assert "`GET /api/v2/sync/runs/latest`" in compatibility
    assert "`GET /api/v2/sync/coverage`" in compatibility
    assert "HealthSave uses those only when present" in compatibility
    assert "must implement `/api/v2/sync/runs/latest`" not in compatibility


def test_generated_plugin_registry_uses_repo_relative_paths():
    registry = ROOT / "plugins" / ".generated" / "plugin-registry.json"
    text = registry.read_text()

    local_home = "/" + "Users" + "/"
    assert local_home not in text
    assert "plugin_dir" in text
    assert "plugins/sources/apple_health_healthsave" in text


def test_generated_plugin_registry_carries_source_operational_semantics():
    registry_path = ROOT / "plugins" / ".generated" / "plugin-registry.json"
    registry = json.loads(registry_path.read_text())

    missing = [
        entry["id"]
        for entry in registry["plugins"]
        if entry["kind"] == "source" and not entry["manifest"].get("source_capabilities")
    ]

    assert missing == []


def test_tracked_public_files_do_not_leak_absolute_local_paths():
    output = subprocess.check_output(
        ["git", "ls-files"],
        cwd=ROOT,
        text=True,
    )
    tracked_files = [
        ROOT / line
        for line in output.splitlines()
        if line and not line.startswith(".git") and not line.startswith("docs/HANDOFF.md")
    ]
    offenders: list[str] = []
    for path in tracked_files:
        if not path.is_file():
            continue
        try:
            text = path.read_text()
        except UnicodeDecodeError:
            continue
        local_home = "/" + "Users" + "/"
        if local_home in text:
            offenders.append(str(path.relative_to(ROOT)))

    assert offenders == []


def test_config_example_uses_healthsave_home_assistant_defaults():
    config_text = (ROOT / "config.yaml.example").read_text()
    compose_text = (ROOT / "docker-compose.yml").read_text()
    config = yaml.safe_load(config_text)

    mqtt = config["home_assistant"]["mqtt"]
    assert mqtt["state_topic_prefix"] == "healthsave"
    assert mqtt["device_identifier"] == "healthsave"
    assert mqtt["device_name"] == "HealthSave"
    assert "healthtrack_owl" not in config_text
    assert "healthtrack_*" not in compose_text


def test_remote_vm_deploy_docs_do_not_target_private_personal_stack():
    deploy_script = (ROOT / "deploy" / "remote-vm" / "deploy.sh").read_text()
    deploy_readme = (ROOT / "deploy" / "remote-vm" / "README.md").read_text()
    combined = deploy_script + "\n" + deploy_readme

    for private_marker in (
        "apps.internal",
        "HealthTrack",
        "personal_stack",
        "/srv/stacks/healthtrack",
        "/srv/localappdata/healthtrack",
    ):
        assert private_marker not in combined

    assert 'REMOTE_HOST="${REMOTE_HOST:-}"' in deploy_script
    assert "REMOTE_HOST=your-vm.example" in deploy_readme
    assert "apps-vm" not in deploy_script
    assert "apps-vm" not in deploy_readme


def test_runtime_docs_use_product_neutral_examples():
    docs = [
        ROOT / "apps" / "worker" / "worker" / "sources.py",
        ROOT / "plugins" / "sources" / "amazfit" / "__init__.py",
        ROOT / "plugins" / "sources" / "amazfit" / "normalize.py",
        ROOT / "plugins" / "sources" / "amazfit" / "auth.py",
        ROOT / "packages" / "py" / "homeassistant_mqtt" / "bridge.py",
        ROOT / "packages" / "py" / "homeassistant_mqtt" / "snapshot.py",
    ]
    combined = "\n".join(path.read_text() for path in docs)

    assert "personal_stack" not in combined
    assert "Umut's" not in combined


def test_ci_workflow_uses_node24_ready_action_majors():
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text()

    assert "actions/checkout@v6" in workflow
    assert "actions/setup-python@v6" in workflow
    assert "actions/checkout@v4" not in workflow
    assert "actions/setup-python@v5" not in workflow


def test_capture_doc_lists_shipped_importers():
    importers = (ROOT / "docs" / "capture" / "importers-garmin-samsung.md").read_text()

    assert "scripts/import_garmin.py" in importers
    assert "scripts/import_samsung.py" in importers
    assert "Health Sync" in importers


def _sleep_section() -> str:
    return (ROOT / "API.md").read_text().split("### Sleep Samples", 1)[1].split("\n### ", 1)[0]


def test_the_documented_sleep_batch_becomes_one_session():
    batch = json.loads(re.search(r"```json\n(.*?)```", _sleep_section(), re.S).group(1))
    [session] = sleep_session_rows(1, batch["samples"])
    assert (session["light"], session["deep"]) == (150 * 60_000, 75 * 60_000)


def test_documented_sleep_stage_names_are_the_ones_the_server_counts():
    counted = {}
    for names, meaning in re.findall(r"^\| (`.*?`) \| (.*?) \|$", _sleep_section(), re.M):
        for name in re.findall(r"`([^`]+)`", names):
            counted[name] = meaning
    counted.pop("value", None)
    assert len(counted) == 9
    start = datetime(2026, 4, 9, 22, tzinfo=UTC)
    for name, meaning in counted.items():
        sample = {
            "startDate": start.isoformat(),
            "endDate": (start + timedelta(hours=1)).isoformat(),
            "value": name,
        }
        normalized = normalize_apple_batch(
            {"metric": "sleep_analysis", "samples": [sample]},
            source_id=UUID("11111111-1111-1111-1111-111111111111"),
            provenance=Provenance(
                source_plugin_id="apple_health", sdk_version="0.1.0", captured_at=start
            ),
        )
        assert normalized.rejected == 0, name
        totals = [row for row in sleep_session_rows(1, [sample])]
        for part in ("deep", "rem", "light", "awake"):
            shown = meaning.lower().startswith(part)
            assert bool(totals and totals[0][part]) is shown, (name, part)


def test_api_guide_names_csv_files_that_exist():
    guide = (ROOT / "docs" / "guides" / "apple-health-api-webhook.md").read_text()
    section = guide.split("### Which CSV file has it")[1].split("\n## ")[0]
    rows = re.findall(r"^\| [^|`]+ \| (`.*?) \|$", section, re.M)
    named = {name for row in rows for name in re.findall(r"`([a-z0-9_]+)`", row)}
    named.discard("metric_name")

    assert named <= set(METRIC_EXPORTS)
    assert {"daily_activity", "quantity_samples", "heart_rate", "sleep_sessions"} <= named
    assert "metric_name" in METRIC_EXPORTS["quantity_samples"].columns
    assert "steps" not in METRIC_EXPORTS


def test_update_texts_promise_a_backup_only_for_a_running_database():
    """`healthsave update` makes no backup while the database is stopped."""
    pages = [
        ROOT / "README.md",
        ROOT / "UPGRADING.md",
        ROOT / "docs" / "operations" / "deployment.md",
        ROOT / "docs" / "operations" / "observatory-care.md",
        ROOT / "apps" / "web" / "app" / "components" / "sections" / "SettingsSections.tsx",
    ]
    backup = re.compile(r"takes? a backup|backup taken first|saves? a backup|backs (?:it )?up")
    for page in pages:
        text = page.read_text()
        for sentence in re.split(r"(?<=[.!?])\s|\n\n|\n(?=[|.])", text):
            if "update" in sentence and backup.search(sentence) or "saves a backup" in sentence:
                assert "running" in sentence, (page.name, sentence)
    assert "With the database stopped, `update` makes no backup." in pages[0].read_text()


def test_the_readme_leads_to_the_way_back():
    assert "(UPGRADING.md#going-back)" in (ROOT / "README.md").read_text()
    back = (ROOT / "UPGRADING.md").read_text().split("\n## Going back\n")[1].split("\n---\n")[0]
    release = re.search(r"git checkout v([0-9.]+)\nhealthsave up\n", back)
    assert release, back
    assert f"\n## [{release[1]}]" in (ROOT / "CHANGELOG.md").read_text()


def test_every_install_guide_says_how_to_see_sample_data_first():
    for page in ("README.md", "docs/quick-start.md", "docs/one-file-install.md"):
        text = (ROOT / page).read_text()
        quick = (
            text.split("\n## Quick start\n")[1].split("\n## ")[0] if page == "README.md" else text
        )
        assert "`/demo`" in quick, page
        assert "adds nothing to your data" in quick, page
    label = "Explore demo"
    assert f"**{label}**" in (ROOT / "README.md").read_text()
    today = ROOT / "apps" / "web" / "app" / "components" / "sections" / "TodaySections.tsx"
    assert f'<a href="/demo">{{tr("{label}")}}</a>' in today.read_text()
    assert (ROOT / "apps" / "web" / "app" / "demo" / "page.tsx").exists()


def test_disk_space_covers_the_largest_measured_install():
    measured_gb = 5.2
    for page in ("README.md", "docs/operations/deployment.md"):
        found = re.findall(r"([0-9.]+) to ([0-9.]+) GB", (ROOT / page).read_text())
        assert found, page
        assert max(float(high) for _, high in found) >= measured_gb, (page, found)


def test_the_demo_score_is_what_the_open_formula_gives_for_its_own_numbers():
    page = (ROOT / "apps" / "web" / "app" / "demo" / "page.tsx").read_text()
    changes = dict(re.findall(r'name: "([^"]+)", val: "([^"]+)"', page))
    resting = float(re.search(r"const DEMO_RHR = (\d+)", page)[1])

    def number(name):
        return float(re.match(r"[+−][0-9.]+", changes[name])[0].replace("−", "-"))

    assert changes["Resting HR"].endswith(" bpm")
    assert int(re.search(r"const DEMO_RECOVERY = (\d+)", page)[1]) == compute_recovery_score(
        hrv_vs_baseline=number("HRV"),
        rhr_vs_baseline=number("Resting HR") / resting * 100,
        sleep_efficiency=None,
        temp_deviation=number("Wrist temp"),
        resp_rate_vs_baseline=number("Resp. rate"),
    )
