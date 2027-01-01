# Releasing HealthSave Observatory

Self-hosters install tags, not `main`. A fix that someone needs on their server
reaches them only once it ships in a tagged release, so every such fix gets one.

## Versions

Tags are `vX.Y.Z` ([semantic versioning](https://semver.org)). The version is
stated in `pyproject.toml` and in the FastAPI app (`apps/api/server/main.py`),
and the OpenAPI lock snapshots it. `docker-compose.yml` pulls that release's
images by default (`${HEALTHSAVE_VERSION:-vX.Y.Z}`), so a checkout of a tag runs
the images built from it. The connector setup files (`server.json`,
`llms-install.md`, `docs/mcp.md`) and the `npx` command in `README.md` name the
release too.
`tests/contract/test_release_version_coherence.py` fails CI when any of them
disagree.

- **Patch** (`1.1.0` → `1.1.1`): fixes and docs only. No new route, field,
  migration or setting.
- **Minor** (`1.1.0` → `1.2.0`): additive surface. A new `/api/v2/*` route or
  field, a new migration (migrations are additive by rule), or a new optional
  setting.
- **Major**: a change that breaks a shipped client or an existing install. The
  routes the App Store app depends on (`POST /api/apple/batch`,
  `GET /api/apple/status`, `GET /api/health`) never change, so a major release
  should not happen. If one seems necessary, redesign the change instead.

Plugins carry their own versions, independent of the server.

## When to release

- When a customer is told about a server fix, the fix must already be in a
  release. Link the release in the reply, not a commit.
- Deploy a release by its tag (`DEPLOY_REF=vX.Y.Z` for
  `deploy/remote-vm/deploy.sh`). That way the running server matches a
  published release, and `current-release.env` records which one.

## Cutting a release

1. Bump the version in `pyproject.toml`, `apps/api/server/main.py`, the MCP
   server (`packages/mcp/pyproject.toml`, `packages/mcp/healthsave_mcp/__init__.py`),
   the dashboard image (`apps/web/Dockerfile`) and the image tags in `docker-compose.yml` and `deploy/one-file/compose.yaml`, then run `make regen-lock` (Docker,
   pinned environment). The lock diff should be the `info.version` line plus
   any surface change you meant to make.
   Move the release named in these five files to `vX.Y.Z` as well:
   `server.json` (`version` and the image tag), `gemini-extension.json`
   (`version`), `llms-install.md`,
   `docs/mcp.md` and `README.md` (the `npx` command). People and AI agents copy these lines as they are, so an old
   tag sends them to an old server. `grep -nE 'v[0-9]|"version"' server.json gemini-extension.json llms-install.md docs/mcp.md README.md`
   lists them; the release check names any you missed.
2. Add a `## [X.Y.Z] - YYYY-MM-DD` section to the top of `CHANGELOG.md`. Write
   it for the person running the server: how to upgrade, what was fixed, what
   was added, and what stays compatible.
3. Commit, push `main`, and wait for CI to pass.
4. Run `make release VERSION=X.Y.Z DRY_RUN=1`, then `make release VERSION=X.Y.Z`.
   `scripts/release.sh` refuses to tag unless `main` is clean and pushed, CI
   passed on that exact commit, the version and changelog agree
   (`scripts/release_notes.py`), and the tag is unused. It then pushes an
   annotated tag.
5. The tag push runs `.github/workflows/release.yml`. It checks the version
   again, publishes two images for `linux/amd64` and `linux/arm64`, each
   tagged `vX.Y.Z` and `latest` and signed with cosign (keyless):
   `ghcr.io/umutkeltek/healthsave-observatory` (the API image; `migrate`,
   `worker`, `agents` and `homeassistant-mqtt` run it too) and
   `ghcr.io/umutkeltek/healthsave-observatory-web`. Then it creates the
   GitHub Release from the changelog section. Confirm the images and the
   Release exist, and that both packages are public, before you announce the
   release: `docker-compose.yml` pulls these images, so a missing or private
   one breaks every fresh install.
6. Publish `server.json` to the MCP Registry for the new release, after its
   images exist: `mcp-publisher login dns --domain healthsave.app --private-key <the
   domain's registry key>`, then `mcp-publisher publish` and `mcp-publisher logout`.
   Check that the new version is the latest:
   `curl -s 'https://registry.modelcontextprotocol.io/v0.1/servers?search=healthsave'`.

## Never

- Never move or delete a published tag. Fix forward with a new patch release.
- Never tag a commit whose CI has not passed.
- Never rewrite a release's notes to change what it shipped. Add a correction
  instead.
