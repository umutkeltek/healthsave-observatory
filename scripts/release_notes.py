"""Release gate for HealthSave Observatory tags.

One version, stated in the places that must agree before a tag ships:
``pyproject.toml``, the FastAPI app in ``apps/api/server/main.py`` (which
``contracts/openapi/v1.locked.json`` snapshots), the dashboard image
(``apps/web/Dockerfile``), the release image tag ``docker-compose.yml`` pulls
by default, the release the connector setup files name (``server.json``,
``gemini-extension.json``, ``llms-install.md``, ``docs/mcp.md``, ``README.md``),
and a ``## [X.Y.Z]`` section in ``CHANGELOG.md`` that becomes the GitHub Release
notes.

Usage:
    python scripts/release_notes.py 1.1.0          # check, then print the notes
    python scripts/release_notes.py 1.1.0 --check  # check only
    python scripts/release_notes.py 1.1.0 --link-base https://github.com/o/r/blob/v1.1.0/

Used by ``scripts/release.sh`` before tagging, by ``.github/workflows/release.yml``
before anything is published, and by ``tests/contract/test_release_version_coherence.py``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
APP_VERSION = re.compile(r'FastAPI\([^)]*\bversion="([^"]+)"')
COMPOSE_IMAGE_TAG = re.compile(r"image: ghcr\.io/\S+:\$\{HEALTHSAVE_VERSION:-v([^}]+)\}")


def pyproject_version(root: Path = REPO_ROOT) -> str:
    return tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]


def app_version(root: Path = REPO_ROOT) -> str:
    source = (root / "apps/api/server/main.py").read_text()
    match = APP_VERSION.search(source)
    if match is None:
        raise ValueError('apps/api/server/main.py: no FastAPI(..., version="...") literal')
    return match.group(1)


def lock_version(root: Path = REPO_ROOT) -> str:
    lock = json.loads((root / "contracts/openapi/v1.locked.json").read_text())
    return lock["info"]["version"]


MCP_VERSION = re.compile(r'^__version__ = "([^"]+)"', re.M)


def mcp_versions(root: Path = REPO_ROOT) -> dict[str, str]:
    """The MCP read server's stated versions (packages/mcp), when it exists.

    ``uvx --from git+...@vX.Y.Z#subdirectory=packages/mcp`` installs it from
    the release tag, so it must say the release it ships in.
    """

    found: dict[str, str] = {}
    pyproject = root / "packages/mcp/pyproject.toml"
    if pyproject.exists():
        found["packages/mcp/pyproject.toml"] = tomllib.loads(pyproject.read_text())["project"][
            "version"
        ]
    init = root / "packages/mcp/healthsave_mcp/__init__.py"
    if init.exists():
        match = MCP_VERSION.search(init.read_text())
        found["packages/mcp/healthsave_mcp/__init__.py"] = match.group(1) if match else "nothing"
    return found


WEB_VERSION = re.compile(r"^ENV OBSERVATORY_VERSION=v(\S+)$", re.M)


def web_versions(root: Path = REPO_ROOT) -> dict[str, str]:
    """The release the dashboard image says it is (Settings shows it)."""
    dockerfile = root / "apps/web/Dockerfile"
    if not dockerfile.exists():
        return {}
    match = WEB_VERSION.search(dockerfile.read_text())
    return {"apps/web/Dockerfile": match.group(1) if match else "nothing"}


# The setup files name a release by hand: the MCP Registry entry, the Gemini CLI
# extension, the install guide AI agents read, the MCP page, and the npx command in
# the README. A pinned image or git tag (``healthsave-observatory:vX.Y.Z``,
# ``healthsave-observatory@vX.Y.Z``), ``--ref vX.Y.Z`` or a release written as
# `vX.Y.Z` in backticks counts.
SETUP_FILES = (
    "server.json",
    "gemini-extension.json",
    "llms-install.md",
    "docs/mcp.md",
    "README.md",
)
SETUP_PIN = re.compile(r"(?:healthsave-observatory(?:-web)?[@:]|--ref |`)v(\d+\.\d+\.\d+)")


def setup_file_versions(root: Path = REPO_ROOT) -> dict[str, set[str]]:
    """Releases each connector setup file names, for the files that exist.

    A person or an AI agent copies these lines as they are, so after a release
    they must name that release (RELEASING.md, step 1).
    """
    found: dict[str, set[str]] = {}
    for name in SETUP_FILES:
        path = root / name
        if not path.exists():
            continue
        text = path.read_text()
        pins = set(SETUP_PIN.findall(text))
        if name.endswith(".json"):
            pins.add(json.loads(text).get("version", "nothing"))
        found[name] = pins
    return found


def compose_image_versions(root: Path = REPO_ROOT) -> set[str]:
    """Release versions whose images docker-compose.yml pulls by default.

    Exactly one, the release itself: a checkout of tag vX.Y.Z must run vX.Y.Z's
    images, or `healthsave update` would move the code and keep the old images.
    """
    return set(COMPOSE_IMAGE_TAG.findall((root / "docker-compose.yml").read_text()))


def changelog_section(version: str, root: Path = REPO_ROOT) -> str | None:
    """Body of ``## [version]`` up to the next ``## [`` heading, or None."""
    text = (root / "CHANGELOG.md").read_text()
    heading = re.compile(rf"^## \[{re.escape(version)}\][^\n]*\n", re.MULTILINE)
    match = heading.search(text)
    if match is None:
        return None
    rest = text[match.end() :]
    following = re.search(r"^## \[", rest, re.MULTILINE)
    body = rest[: following.start()] if following else rest
    return body.strip() or None


RELATIVE_LINK = re.compile(r"\]\((?!https?://|mailto:|#)([^)\s]+)\)")


def absolute_links(markdown: str, base: str) -> str:
    """Point relative links at ``base``: a GitHub Release page resolves them against
    ``/releases/tag/``, where ``UPGRADING.md`` and the like do not exist."""
    return RELATIVE_LINK.sub(lambda m: f"]({base}{m.group(1)})", markdown)


def problems(version: str, root: Path = REPO_ROOT) -> list[str]:
    found: list[str] = []
    if not SEMVER.match(version):
        found.append(f"{version!r} is not X.Y.Z (tags are v<semver>, e.g. v1.1.0)")
    stated = {
        "pyproject.toml": pyproject_version(root),
        "apps/api/server/main.py": app_version(root),
        "contracts/openapi/v1.locked.json": lock_version(root),
        **mcp_versions(root),
        **web_versions(root),
    }
    for where, value in stated.items():
        if value != version:
            found.append(f"{where} says {value}, release is {version}")
    for where, pins in setup_file_versions(root).items():
        if pins != {version}:
            names = ", ".join(sorted(pins)) or "no release"
            found.append(
                f"{where} names {names}, release is {version} "
                f"(move it to v{version}: RELEASING.md step 1)"
            )
    one_file = root / "deploy/one-file/compose.yaml"
    if one_file.exists():
        versions = re.findall(r"image: ghcr\.io/\S+:v(\S+)", one_file.read_text())
        if versions != [version] * 5:
            found.append(f"deploy/one-file/compose.yaml must pull all five images at v{version}")
    pulled = compose_image_versions(root)
    if pulled != {version}:
        names = ", ".join(sorted(pulled)) or "no ghcr.io release image"
        found.append(f"docker-compose.yml pulls {names}, release is {version}")
    if changelog_section(version, root) is None:
        found.append(f"CHANGELOG.md has no non-empty '## [{version}]' section")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("version", help="X.Y.Z, without the leading v")
    parser.add_argument(
        "--check", action="store_true", help="validate only, print nothing on success"
    )
    parser.add_argument(
        "--link-base", help="prefix for relative links, e.g. https://github.com/o/r/blob/v1.1.0/"
    )
    args = parser.parse_args(argv)

    version = args.version.removeprefix("v")
    found = problems(version)
    if found:
        for problem in found:
            print(f"release check failed: {problem}", file=sys.stderr)
        return 1
    if not args.check:
        notes = changelog_section(version) or ""
        print(absolute_links(notes, args.link_base) if args.link_base else notes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
