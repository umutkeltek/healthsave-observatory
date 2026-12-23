#!/usr/bin/env sh
set -eu

REPO_URL="${HEALTHSAVE_OBSERVATORY_REPO:-https://github.com/umutkeltek/healthsave-observatory.git}"
RELEASES_API="${HEALTHSAVE_OBSERVATORY_RELEASES_API:-https://api.github.com/repos/umutkeltek/healthsave-observatory/releases/latest}"
# Self-hosters install releases, never main (RELEASING.md). "latest" = the newest
# published release: GitHub's "latest release", which exists only once the release
# workflow has published that tag's images, else the newest vX.Y.Z tag in the
# clone. Set HEALTHSAVE_OBSERVATORY_REF to a tag, branch or commit to override.
REF="${HEALTHSAVE_OBSERVATORY_REF:-latest}"
TARGET_DIR="${HEALTHSAVE_OBSERVATORY_HOME:-${HOME:-$(pwd)}/healthsave-observatory}"
DOCS_URL="https://github.com/umutkeltek/healthsave-observatory/blob/main/docs/operations"
BASIC=0
LAN=0

usage() {
  cat <<'EOF'
Installs HealthSave Observatory: the newest release, in ~/healthsave-observatory.

  curl -fsSL https://raw.githubusercontent.com/umutkeltek/healthsave-observatory/main/install.sh | bash
      Opens the control center, where you choose what to set up.

  ... | bash -s -- --basic
      Runs Basic setup without questions.

  ... | bash -s -- --basic --lan
      The same, and opens the dashboard to the other devices on your home
      network. It asks them for a password.

Choose another folder or release with HEALTHSAVE_OBSERVATORY_HOME=/path and
HEALTHSAVE_OBSERVATORY_REF=vX.Y.Z, set before "bash".
EOF
}

info() {
  printf '[INFO] %s\n' "$*" >&2
}

warn() {
  printf '[WARN] %s\n' "$*" >&2
}

fail() {
  printf '[ERR] %s\n' "$*" >&2
  exit 1
}

have() {
  command -v "$1" >/dev/null 2>&1
}

is_termux() {
  [ -n "${TERMUX_VERSION:-}" ] || printf '%s' "${PREFIX:-}" | grep -q '/com.termux/'
}

is_wsl() {
  [ -r /proc/version ] && grep -qiE 'microsoft|wsl' /proc/version 2>/dev/null
}

read_arguments() {
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --basic) BASIC=1 ;;
      --lan) BASIC=1 LAN=1 ;;
      -h | --help) usage && exit 0 ;;
      *)
        printf '[ERR] Unknown option: %s. Use --basic, --lan or --help.\n' "$1" >&2
        exit 2
        ;;
    esac
    shift
  done
}

# What is wrong with Docker and the way out, said before anything is downloaded.
# setup.sh says the same in explain_docker_problem; keep both alike.
say() {
  printf '%s\n' "$*" >&2
}

machine_kind() {
  if [ "$(uname -s)" = "Darwin" ]; then
    echo mac
  elif is_wsl; then
    echo wsl
  else
    echo linux
  fi
}

say_join_docker_group() {
  # shellcheck disable=SC2016
  say '         sudo usermod -aG docker "$USER"'
  say "       Then sign out and in again. For this terminal only, right now: newgrp docker"
  say "       (Members of the docker group can control this whole machine.)"
}

stop_until_fixed() {
  say "       Then paste the same command again. Nothing was downloaded or changed."
  exit 1
}

ask_docker() {
  if have timeout; then
    LC_ALL=C timeout 20 docker info 2>&1
  else
    LC_ALL=C docker info 2>&1
  fi
}

check_docker() {
  if ! have docker; then
    say "[ERR]  Docker is not installed. HealthSave Observatory runs in Docker."
    case "$(machine_kind)" in
      mac) say "       Install Docker Desktop: https://docs.docker.com/desktop/setup/install/mac-install/" ;;
      wsl) say "       Install Docker Desktop on Windows and turn on its WSL integration: https://docs.docker.com/desktop/features/wsl/" ;;
      *)
        say "       Install it with Docker's own script:"
        say "         curl -fsSL https://get.docker.com | sudo sh"
        say_join_docker_group
        say "       Other ways to install it: https://docs.docker.com/engine/install/"
        ;;
    esac
    stop_until_fixed
  fi

  if ! said="$(ask_docker)"; then
    case "$said" in
      *"permission denied"*)
        say "[ERR]  Docker is here, but your user may not use it. Add your user to the docker group:"
        say_join_docker_group
        stop_until_fixed
        ;;
    esac
    say "[ERR]  Docker is not running. Start it:"
    case "$(machine_kind)" in
      mac) say "         open -a Docker     (or start Docker Desktop, OrbStack or Colima yourself)" ;;
      wsl) say "       Start Docker Desktop on Windows, with its WSL integration turned on." ;;
      *) say "         sudo systemctl start docker     (or start Docker Desktop, if you use that)" ;;
    esac
    case "$said" in
      *"Is the docker daemon running"* | "") ;;
      *) say "       Docker says: $(printf '%s\n' "$said" | awk 'NF { last = $0 } END { print last }')" ;;
    esac
    stop_until_fixed
  fi

  if ! docker compose version >/dev/null 2>&1; then
    say "[ERR]  Docker is here, but its Compose plugin is not. Install Docker Compose, then run this again: https://docs.docker.com/compose/install/linux/"
    exit 1
  fi
}

check_platform() {
  if is_termux; then
    fail "Termux is not supported because HealthSave Observatory needs Docker Compose. Use Linux, macOS, or Windows with WSL2 + Docker Desktop WSL integration."
  fi
  check_docker
}

latest_tag_in_checkout() {
  git -C "$1" tag --list 'v[0-9]*' --sort=-v:refname | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | head -n 1
}

latest_tag_from_api() {
  have curl || return 0
  curl -fsSL --max-time 10 "$RELEASES_API" 2>/dev/null | sed -n 's/.*"tag_name"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -n 1
}

# The published release if this clone has its tag, else the clone's newest tag.
latest_release_tag() {
  published="$(latest_tag_from_api)"
  if printf '%s\n' "$published" | grep -qE '^v[0-9]+\.[0-9]+\.[0-9]+$' \
    && git -C "$1" rev-parse --verify --quiet "refs/tags/$published" >/dev/null; then
    printf '%s\n' "$published"
    return 0
  fi
  latest_tag_in_checkout "$1"
}

is_checkout() {
  [ -x "$1/healthsave" ] && [ -f "$1/setup.sh" ] && [ -f "$1/docker-compose.yml" ]
}

ensure_checkout() {
  if is_checkout "$TARGET_DIR"; then
    installed="$(git -C "$TARGET_DIR" describe --tags --exact-match 2>/dev/null || true)"
    info "Observatory${installed:+ $installed} is already in $TARGET_DIR, so nothing is downloaded. $TARGET_DIR/healthsave update moves it to the newest release."
    return 0
  fi

  if [ -e "$TARGET_DIR" ] && [ "$(find "$TARGET_DIR" -mindepth 1 -maxdepth 1 2>/dev/null | wc -l | tr -d ' ')" != "0" ]; then
    fail "$TARGET_DIR exists but is not a HealthSave Observatory checkout. Set HEALTHSAVE_OBSERVATORY_HOME to an empty directory or existing checkout."
  fi

  mkdir -p "$(dirname "$TARGET_DIR")"

  if have git; then
    info "Cloning HealthSave Observatory into $TARGET_DIR"
    git clone "$REPO_URL" "$TARGET_DIR"
    ref="$REF"
    if [ "$ref" = "latest" ]; then
      ref="$(latest_release_tag "$TARGET_DIR")"
      if [ -z "$ref" ]; then
        rm -rf "$TARGET_DIR"
        fail "$REPO_URL has no vX.Y.Z release tag. Set HEALTHSAVE_OBSERVATORY_REF to choose a branch or commit."
      fi
    fi
    info "Checking out $ref"
    if ! git -C "$TARGET_DIR" checkout --quiet "$ref"; then
      rm -rf "$TARGET_DIR"
      fail "Could not check out $ref."
    fi
    return 0
  fi

  have curl || fail "git is missing and curl is not available for tarball fallback."
  have tar || fail "git is missing and tar is not available for tarball fallback."

  tarball_url="${HEALTHSAVE_OBSERVATORY_TARBALL:-}"
  if [ -z "$tarball_url" ]; then
    ref="$REF"
    if [ "$ref" = "latest" ]; then
      ref="$(latest_tag_from_api)"
      [ -n "$ref" ] || fail "Could not look up the latest release. Install git, or set HEALTHSAVE_OBSERVATORY_REF=vX.Y.Z."
    fi
    tarball_url="https://github.com/umutkeltek/healthsave-observatory/archive/${ref}.tar.gz"
  fi

  tmp_dir="$(mktemp -d)"
  trap 'rm -rf "$tmp_dir"' EXIT HUP INT TERM
  mkdir -p "$TARGET_DIR"
  info "Downloading HealthSave Observatory into $TARGET_DIR (git is not installed; 'healthsave update' will need it later)"
  curl -fsSL "$tarball_url" -o "$tmp_dir/healthsave-observatory.tar.gz"
  tar -xzf "$tmp_dir/healthsave-observatory.tar.gz" -C "$TARGET_DIR" --strip-components=1
}

can_use_terminal() {
  # curl | sh takes stdin, and the menu needs the real terminal. /dev/tty exists
  # even where there is none (ssh with a command), so try to open it.
  (: </dev/tty) 2>/dev/null
}

setup_knows_lan() {
  "$TARGET_DIR/healthsave" setup --help </dev/null 2>/dev/null | grep -q -- '--lan'
}

run_basic_setup() {
  if setup_knows_lan; then
    [ "$LAN" = 0 ] || exec "$TARGET_DIR/healthsave" setup basic --no-input --lan </dev/null
    exec "$TARGET_DIR/healthsave" setup basic --no-input </dev/null
  fi

  if [ ! -t 2 ]; then
    info "Downloading and starting the Docker images, about 1.2 GB the first time. Nothing more is printed until it is done."
    export COMPOSE_PROGRESS=quiet
  fi
  "$TARGET_DIR/healthsave" setup basic --no-input </dev/null
  [ "$LAN" = 0 ] || open_older_release
}

# ---- Releases up to v1.6.14 cannot open the dashboard themselves. This file is
# read from main, so for some hours it installs the release before its own. The
# rules are those of open_dashboard in setup.sh. Remove once v1.6.15 is out.

stays_closed() {
  warn "$* The dashboard stays on this machine."
  exit 0
}

own_addresses() {
  {
    if [ "$(uname -s)" = "Darwin" ]; then
      /sbin/ifconfig 2>/dev/null | awk '$1 == "inet" { print $2 }'
    else
      hostname -I 2>/dev/null | tr ' ' '\n'
      ip -4 -o addr show 2>/dev/null | awk '{ sub("/.*", "", $4); print $4 }'
    fi
    home_address
    echo
  } | grep -E '^[0-9]+(\.[0-9]+){3}$' | sort -u || true
}

home_address() {
  HEALTHSAVE_SETUP_TEST=1 bash -c '. ./setup.sh && detect_lan_ip' </dev/null 2>/dev/null
}

open_older_release() {
  cd "$TARGET_DIR"
  addresses="$(own_addresses)"
  [ -n "$addresses" ] || stays_closed "Could not read this machine's network addresses."
  for address in $addresses; do
    case "$address" in
      0.* | 10.* | 127.* | 169.254.* | 192.168.* | 198.1[89].*) ;;
      172.1[6-9].* | 172.2[0-9].* | 172.3[01].*) ;;
      100.6[4-9].* | 100.[7-9][0-9].* | 100.1[01][0-9].* | 100.12[0-7].*) ;;
      *)
        stays_closed "This machine has the public address $address. Sign-in goes over plain HTTP, so an open dashboard would show your password and your health data to the internet. Reach it with Tailscale ($DOCS_URL/remote-access.md) or your own domain with HTTPS ($DOCS_URL/reverse-proxy.md)."
        ;;
    esac
  done

  # shellcheck disable=SC2016
  sign_in="$(docker compose exec -T web sh -c \
    'f="${WEB_AUTH_FILE:-/app/data/web-auth.json}"; if [ -e "$f" ]; then grep -Eo "\"mode\": *\"[a-z]+\"" "$f"; else echo none; fi' \
    </dev/null 2>/dev/null | tr -d ' ' || true)"
  case "$sign_in" in
    '"mode":"password"') ;;
    none) grep -q '^WEB_PASSWORD=[^[:space:]]' .env || stays_closed "The dashboard has no password." ;;
    '"mode":"off"') stays_closed "The dashboard's sign-in is turned off in its Settings." ;;
    *) stays_closed "Could not read whether the dashboard asks for a password." ;;
  esac

  grep -q '^WEB_BIND=127\.' .env || stays_closed "WEB_BIND in $TARGET_DIR/.env was changed by hand, so it is left alone."
  sed -i.bak 's/^WEB_BIND=127\..*/WEB_BIND=0.0.0.0/' .env && rm -f .env.bak
  COMPOSE_PROGRESS=quiet docker compose up -d --no-deps web </dev/null
  tries=0
  until curl -fsS --max-time 3 http://localhost:4173/ >/dev/null 2>&1; do
    tries=$((tries + 1))
    [ "$tries" -lt 30 ] || fail "The dashboard does not answer. Look at: $TARGET_DIR/healthsave logs web"
    sleep 1
  done

  cat <<EOF

[OK]   The dashboard is open to your home network: http://$(home_address):4173
  Sign in with the web sign-in password printed above.
  It uses plain HTTP: fine at home, but never forward port 4173 on your router.
  To close it: set WEB_BIND=127.0.0.1 in $TARGET_DIR/.env, then run $TARGET_DIR/healthsave up
EOF
}

launch_checkout() {
  ensure_checkout
  if ! is_checkout "$TARGET_DIR"; then
    fail "$TARGET_DIR does not contain a usable HealthSave Observatory checkout after download."
  fi

  if "$TARGET_DIR/healthsave" install-cli </dev/null >/dev/null 2>&1; then
    info "Installed the 'healthsave' command. New terminals find it when ~/.local/bin is on their PATH."
  else
    warn "Could not install the 'healthsave' command. Use $TARGET_DIR/healthsave instead."
  fi

  if [ "$BASIC" = 1 ]; then
    run_basic_setup
  elif can_use_terminal; then
    exec "$TARGET_DIR/healthsave" onboard </dev/tty
  else
    info "This connection has no terminal, so the control center cannot open. To set up without questions, run: $TARGET_DIR/healthsave setup basic --no-input"
  fi
}

main() {
  read_arguments "$@"
  check_platform
  info "HealthSave Observatory installer"
  launch_checkout
}

main "$@"
