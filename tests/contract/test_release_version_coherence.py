"""The version a tag ships is stated once and agrees everywhere.

``pyproject.toml``, the FastAPI app, the OpenAPI lock and ``CHANGELOG.md``
must all name the same release; ``.github/workflows/release.yml`` refuses to
publish a tag otherwise. This test keeps main releasable between tags, so the
disagreement is caught on the commit that introduces it, not at tag time.
See RELEASING.md.
"""

from __future__ import annotations

import json
from pathlib import Path

from scripts.release_notes import (
    absolute_links,
    changelog_section,
    problems,
    pyproject_version,
)


def test_main_is_releasable_at_its_stated_version() -> None:
    version = pyproject_version()
    assert problems(version) == []


def _fake_repo(
    tmp_path: Path,
    *,
    pyproject: str,
    app: str,
    lock: str,
    changelog: str,
    compose: str | None = None,
) -> Path:
    (tmp_path / "apps/api/server").mkdir(parents=True)
    (tmp_path / "contracts/openapi").mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text(f'[project]\nname = "x"\nversion = "{pyproject}"\n')
    (tmp_path / "apps/api/server/main.py").write_text(
        f'app = FastAPI(title="HealthSave Observatory", version="{app}", lifespan=lifespan)\n'
    )
    (tmp_path / "contracts/openapi/v1.locked.json").write_text(
        json.dumps({"info": {"version": lock}})
    )
    (tmp_path / "CHANGELOG.md").write_text(changelog)
    tag = compose if compose is not None else pyproject
    (tmp_path / "docker-compose.yml").write_text(
        "services:\n"
        "  api:\n"
        f"    image: ghcr.io/o/observatory:${{HEALTHSAVE_VERSION:-v{tag}}}\n"
        "  web:\n"
        f"    image: ghcr.io/o/observatory-web:${{HEALTHSAVE_VERSION:-v{tag}}}\n"
    )
    return tmp_path


def test_every_disagreeing_source_is_named(tmp_path: Path) -> None:
    root = _fake_repo(
        tmp_path,
        pyproject="1.2.0",
        app="1.1.0",
        lock="1.0.0",
        changelog="# Changelog\n\n## [1.1.0] - 2026-10-04\n\n- notes\n",
    )
    found = problems("1.2.0", root)
    assert any("apps/api/server/main.py says 1.1.0" in p for p in found)
    assert any("v1.locked.json says 1.0.0" in p for p in found)
    assert any("no non-empty '## [1.2.0]' section" in p for p in found)
    assert not any(p.startswith("pyproject.toml") for p in found)


def test_tags_must_be_plain_semver(tmp_path: Path) -> None:
    root = _fake_repo(
        tmp_path,
        pyproject="1.1",
        app="1.1",
        lock="1.1",
        changelog="## [1.1]\n\n- notes\n",
    )
    assert any("not X.Y.Z" in p for p in problems("1.1", root))


def test_release_notes_are_exactly_one_section(tmp_path: Path) -> None:
    root = _fake_repo(
        tmp_path,
        pyproject="1.1.0",
        app="1.1.0",
        lock="1.1.0",
        changelog=(
            "# Changelog\n\n"
            "## [1.1.1] - 2026-10-10\n\n- newer\n\n"
            "## [1.1.0] - 2026-10-04\n\n### Fixed\n\n- this one\n\n"
            "## [1.0.0] - 2026-05-03\n\n- older\n"
        ),
    )
    assert changelog_section("1.1.0", root) == "### Fixed\n\n- this one"
    assert changelog_section("1.0.1", root) is None


def test_release_page_links_point_at_the_tagged_files() -> None:
    base = "https://github.com/o/r/blob/v1.1.0/"
    notes = (
        "See [UPGRADING.md](UPGRADING.md), [docs](docs/a.md#b), "
        "[#45](https://github.com/o/r/issues/45), [here](#upgrade), [mail](mailto:x@y.z)."
    )
    assert absolute_links(notes, base) == (
        f"See [UPGRADING.md]({base}UPGRADING.md), [docs]({base}docs/a.md#b), "
        "[#45](https://github.com/o/r/issues/45), [here](#upgrade), [mail](mailto:x@y.z)."
    )


def test_compose_must_pull_the_release_images(tmp_path: Path) -> None:
    root = _fake_repo(
        tmp_path,
        pyproject="1.2.0",
        app="1.2.0",
        lock="1.2.0",
        changelog="## [1.2.0] - 2026-11-02\n\n- notes\n",
        compose="1.1.0",
    )
    assert problems("1.2.0", root) == [
        "docker-compose.yml pulls 1.1.0, release is 1.2.0",
    ]


def test_compose_without_release_images_is_named(tmp_path: Path) -> None:
    root = _fake_repo(
        tmp_path,
        pyproject="1.2.0",
        app="1.2.0",
        lock="1.2.0",
        changelog="## [1.2.0] - 2026-11-02\n\n- notes\n",
    )
    (root / "docker-compose.yml").write_text("services:\n  api:\n    build: .\n")
    assert problems("1.2.0", root) == [
        "docker-compose.yml pulls no ghcr.io release image, release is 1.2.0",
    ]


def test_the_mcp_server_must_say_the_release_it_ships_in(tmp_path: Path) -> None:
    root = _fake_repo(
        tmp_path,
        pyproject="1.4.0",
        app="1.4.0",
        lock="1.4.0",
        changelog="## [1.4.0] - 2026-11-07\n\n### Added\n- MCP\n",
    )
    (root / "packages/mcp/healthsave_mcp").mkdir(parents=True)
    (root / "packages/mcp/pyproject.toml").write_text('[project]\nname = "m"\nversion = "1.3.0"\n')
    (root / "packages/mcp/healthsave_mcp/__init__.py").write_text('__version__ = "1.4.0"\n')
    assert problems("1.4.0", root) == ["packages/mcp/pyproject.toml says 1.3.0, release is 1.4.0"]


def test_the_dashboard_image_must_say_the_release_it_ships_in(tmp_path: Path) -> None:
    root = _fake_repo(
        tmp_path,
        pyproject="1.7.0",
        app="1.7.0",
        lock="1.7.0",
        changelog="## [1.7.0] - 2026-12-23\n\n- notes\n",
    )
    dockerfile = root / "apps/web/Dockerfile"
    dockerfile.parent.mkdir(parents=True)
    dockerfile.write_text("ENV OBSERVATORY_VERSION=v1.6.14\n")
    assert problems("1.7.0", root) == ["apps/web/Dockerfile says 1.6.14, release is 1.7.0"]
    dockerfile.write_text("FROM node:22-slim\n")
    assert problems("1.7.0", root) == ["apps/web/Dockerfile says nothing, release is 1.7.0"]


def test_the_connector_setup_files_must_name_the_release(tmp_path: Path) -> None:
    root = _fake_repo(
        tmp_path,
        pyproject="1.5.4",
        app="1.5.4",
        lock="1.5.4",
        changelog="## [1.5.4] - 2026-12-01\n\n- notes\n",
    )
    (root / "docs").mkdir()
    (root / "server.json").write_text(
        json.dumps(
            {
                "version": "1.5.4",
                "packages": [{"identifier": "ghcr.io/o/healthsave-observatory:v1.5.4"}],
            }
        )
    )
    (root / "llms-install.md").write_text(
        "`v1.5.4` below is the current release.\n"
        "--from git+https://github.com/o/healthsave-observatory@v1.5.4#subdirectory=packages/mcp\n"
    )
    (root / "docs/mcp.md").write_text(
        "uvx --from git+https://github.com/o/healthsave-observatory@v1.5.3#subdirectory=packages/mcp\n"
        "Elevation gain needs Observatory 1.5.0 or later.\n"
    )
    assert problems("1.5.4", root) == [
        "docs/mcp.md names 1.5.3, release is 1.5.4 (move it to v1.5.4: RELEASING.md step 1)",
    ]

    (root / "README.md").write_text("npx -y healthsave@0.1.5 setup basic --ref v1.5.2\n")
    assert "README.md names 1.5.2, release is 1.5.4 (move it to v1.5.4: RELEASING.md step 1)" in (
        problems("1.5.4", root)
    )
    (root / "README.md").unlink()

    (root / "docs/mcp.md").write_text("No pinned release here.\n")
    assert problems("1.5.4", root) == [
        "docs/mcp.md names no release, release is 1.5.4 (move it to v1.5.4: RELEASING.md step 1)",
    ]


def test_the_gemini_extension_must_name_the_release(tmp_path: Path) -> None:
    root = _fake_repo(
        tmp_path,
        pyproject="1.9.0",
        app="1.9.0",
        lock="1.9.0",
        changelog="## [1.9.0] - 2026-12-24\n\n- notes\n",
    )
    (root / "gemini-extension.json").write_text(json.dumps({"version": "1.8.0"}))
    assert problems("1.9.0", root) == [
        "gemini-extension.json names 1.8.0, release is 1.9.0 "
        "(move it to v1.9.0: RELEASING.md step 1)",
    ]


def test_wrong_one_file_tag_blocks_release(tmp_path: Path) -> None:
    root = _fake_repo(
        tmp_path, pyproject="1.2.0", app="1.2.0", lock="1.2.0", changelog="## [1.2.0]\n"
    )
    path = root / "deploy/one-file/compose.yaml"
    path.parent.mkdir(parents=True)
    path.write_text("image: ghcr.io/o/server:v1.2.0\n" * 4 + "image: ghcr.io/o/web:v1.1.0\n")
    assert any("one-file" in problem for problem in problems("1.2.0", root))
