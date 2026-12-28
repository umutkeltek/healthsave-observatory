#!/usr/bin/env bash
#
# HealthSave Observatory - compatibility setup wrapper.
#
# Preferred CLI:
#   ./healthsave setup    # interactive setup
#   ./healthsave doctor   # post-install health checks
#
# Designed to be idempotent: re-running preserves existing passwords and
# updates only AI-related config based on the setup answers.

set -euo pipefail

# ---------------------------------------------------------------- logging
if [ -t 1 ]; then
    COLOR_RESET="$(printf '\033[0m')"
    COLOR_INFO="$(printf '\033[1;34m')"
    COLOR_WARN="$(printf '\033[1;33m')"
    COLOR_ERR="$(printf '\033[1;31m')"
    COLOR_OK="$(printf '\033[1;32m')"
else
    COLOR_RESET=""
    COLOR_INFO=""
    COLOR_WARN=""
    COLOR_ERR=""
    COLOR_OK=""
fi

log_info()  { printf '%s[INFO]%s %s\n' "$COLOR_INFO" "$COLOR_RESET" "$*"; }
log_warn()  { printf '%s[WARN]%s %s\n' "$COLOR_WARN" "$COLOR_RESET" "$*" >&2; }
log_error() { printf '%s[ERR]%s  %s\n' "$COLOR_ERR"  "$COLOR_RESET" "$*" >&2; }
log_ok()    { printf '%s[OK]%s   %s\n' "$COLOR_OK"   "$COLOR_RESET" "$*"; }

# -------------------------------------------------------------- constants
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

ENV_FILE=".env"
ENV_EXAMPLE=".env.example"
CONFIG_FILE="config.yaml"
CONFIG_EXAMPLE="config.yaml.example"
COMPOSE_OVERRIDE="docker-compose.override.yml"
COMPOSE_OVERRIDE_EXAMPLE="docker-compose.override.yml.example"

env_file_value() {
    # env_file_value <KEY> - the whole value from .env ('=' kept), quotes removed.
    local value
    [ -f "$ENV_FILE" ] || return 0
    value="$(grep -E "^$1=" "$ENV_FILE" 2>/dev/null | head -n 1 | cut -d= -f2- || true)"
    case "$value" in
        \"*\") value="${value#\"}"; value="${value%\"}" ;;
        \'*\') value="${value#\'}"; value="${value%\'}" ;;
    esac
    printf '%s' "$value"
}

# Compose accepts an address before the published port and uses the last setting.
api_setting() {
    [ -f "$ENV_FILE" ] || return 0
    awk -v key="$1" '
        $0 ~ "^[[:space:]]*(export[[:space:]]+)?" key "[[:space:]]*=" {
            sub(/^[^=]*=[[:space:]]*/, "")
            sub(/[[:space:]]+#.*/, "")
            sub(/[[:space:]]+$/, "")
            if (/^".*"$/ || /^\047.*\047$/) $0 = substr($0, 2, length($0) - 2)
            value = $0
        }
        END { printf "%s", value }
    ' "$ENV_FILE"
}

API_CHECK_BIND="${API_HOST_PORT:-$(api_setting API_HOST_PORT)}"
API_PORT="${API_CHECK_BIND##*:}"
API_PORT="${API_PORT:-8000}"
case "$API_CHECK_BIND" in
    *:*) API_CHECK_HOST="${API_CHECK_BIND%:*}" ;;
    *) API_CHECK_HOST="" ;;
esac
case "$API_CHECK_HOST" in
    ""|0.0.0.0|"[::]") API_CHECK_HOST=localhost ;;
esac
API_URL_DEFAULT="${API_URL:-$(api_setting API_URL)}"
API_URL_DEFAULT="${API_URL_DEFAULT:-http://$API_CHECK_HOST:$API_PORT}"
API_URL_DEFAULT="${API_URL_DEFAULT%/}"
WEB_URL_DEFAULT="http://localhost:4173"
GRAFANA_URL_DEFAULT="http://localhost:3000"
OLLAMA_URL_DEFAULT="http://localhost:11434"

# Commands shown to the person have to work in the shell they are in.
called_from_checkout() {
    [ "${CALLER_DIR:-$SCRIPT_DIR}" -ef "$SCRIPT_DIR" ]
}

checkout_path() {
    if [ -n "${HOME:-}" ] && [ "${SCRIPT_DIR#"$HOME"/}" != "$SCRIPT_DIR" ]; then
        # shellcheck disable=SC2088
        printf '~/%q' "${SCRIPT_DIR#"$HOME"/}"
    else
        printf '%q' "$SCRIPT_DIR"
    fi
}

cli_command() {
    # The plain name only when the one on PATH runs this very checkout.
    local on_path
    on_path="$(command -v healthsave 2>/dev/null || true)"
    if [ -n "$on_path" ] && grep -Fq "$SCRIPT_DIR/healthsave" "$on_path" 2>/dev/null; then
        printf 'healthsave'
    elif called_from_checkout; then
        printf './healthsave'
    else
        printf '%s/healthsave' "$(checkout_path)"
    fi
}

CLI="$(cli_command)"

# ----------------------------------------------------------------- helpers
print_usage() {
    cat <<'EOF'
HealthSave Observatory bootstrap compatibility wrapper.

Preferred CLI:
  ./healthsave setup
  ./healthsave doctor

Usage:
  ./setup.sh            Run interactive setup (default).
  ./setup.sh setup      Same as ./setup.sh with no args.
  ./setup.sh doctor     Run post-install health checks against
                        the running stack.
  ./setup.sh --help     Show this message.
  ./setup.sh -h         Show this message.
EOF
}

rand_hex() {
    # 32-char hex string. Prefer openssl; fall back to /dev/urandom.
    if command -v openssl >/dev/null 2>&1; then
        openssl rand -hex 16
    else
        head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n'
    fi
}

rand_api_key() {
    # 48-char hex API key, the same length deploy/remote-vm/deploy.sh mints.
    if command -v openssl >/dev/null 2>&1; then
        openssl rand -hex 24
    else
        head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n'
    fi
}

rand_storage_key() {
    # 32 random bytes in URL-safe base64: the Fernet format the api expects.
    {
        if command -v openssl >/dev/null 2>&1; then
            openssl rand -base64 32
        else
            head -c 32 /dev/urandom | base64
        fi
    } | tr '+/' '-_' | tr -d '\n'
}

build_pairing_url() {
    source "$SCRIPT_DIR/apps/web/pairing.sh" || return 1
    pairing_payload "$@"
}

print_web_password() {
    # Prints the web dashboard password in full; same rule as print_pairing_block.
    local password
    password="$(read_env_value WEB_PASSWORD)"
    if [ -n "$password" ]; then
        echo "  Observatory web sign-in password: ${password}"
        echo "    (from .env; if you changed it in Settings -> Web sign-in, use that one)"
        echo
    fi
}

print_pairing_block() {
    # print_pairing_block <server_url> <api_key> [participant] - what the
    # HealthSave app needs, plus a scannable code. Prints the full key, so only
    # call it from commands that exist to show it (setup, pair).
    local server_url="$1"
    local api_key="$2"
    echo "  HealthSave app → Settings → Server Sync"
    echo "    Server URL:  ${server_url}"
    if [ -n "$api_key" ]; then
        echo "    API key:     ${api_key}"
    else
        log_warn "No API key is set: anyone who can reach this server can read and write your health data. Run '${CLI} pair --new-key'."
    fi
    local code
    code="$(draw_pairing_code "$(build_pairing_url "$server_url" "$api_key")" || true)"
    echo
    if [ -n "$code" ]; then
        echo "  Or scan this with the iPhone Camera. It opens HealthSave with both filled in."
        printf '%s\n' "$code"
    elif [ "${3:-}" != "participant" ] && web_is_open; then
        echo "  To scan a code instead, sign in at $(web_url)/settings/pair on another screen."
    else
        echo "  Type the two values into the app. To scan a code instead, start the dashboard"
        echo "  with '${CLI} up' or install qrencode, then run this again."
    fi
    case "$server_url" in
        http://*)
            echo
            echo "  Android phone? HealthSave for Android needs an https:// address:"
            echo "  docs/capture/android-health-connect.md"
            ;;
    esac
}

draw_pairing_code() {
    # draw_pairing_code <payload> - a code for the terminal, or nothing. The payload
    # holds the API key, so it travels over stdin: arguments are in the process list.
    if command -v qrencode >/dev/null 2>&1; then
        printf '%s' "$1" | qrencode -t ANSIUTF8 -m 2 2>/dev/null && return 0
    fi
    command -v docker >/dev/null 2>&1 || return 1
    running_services | grep -qx web || return 1
    printf '%s' "$1" | run_with_timeout 15 docker compose exec -T web node -e "$(pairing_code_js)" 2>/dev/null
}

pairing_code_js() {
    # Runs in the dashboard container, with the QR library that npm itself brings in
    # the Node image. Two modules per character, dark on white whatever the theme.
    cat <<'JS'
const payload = require("fs").readFileSync(0, "utf8");
const library = "/usr/local/lib/node_modules/npm/node_modules/qrcode-terminal/vendor/QRCode";
const QRCode = require(library);
const levels = require(library + "/QRErrorCorrectLevel");
const code = new QRCode(-1, levels.L);
code.addData(payload);
code.make();
const size = code.getModuleCount();
const edge = 4;
const dark = (row, column) =>
  row >= 0 && column >= 0 && row < size && column < size && code.modules[row][column];
for (let row = -edge; row < size + edge; row += 2) {
  let line = "";
  for (let column = -edge; column < size + edge; column++) {
    const top = dark(row, column);
    const bottom = dark(row + 1, column);
    line += top ? (bottom ? "\u2588" : "\u2580") : bottom ? "\u2584" : " ";
  }
  console.log("\u001b[38;5;16m\u001b[48;5;231m" + line + "\u001b[0m");
}
JS
}

default_server_url() {
    printf 'http://%s:%s' "$(detect_lan_ip)" "$API_PORT"
}

# awk test for an interface of Docker or libvirt. Docker names a network's bridge
# br- and 12 hex digits; a bridge someone made, such as br-lan, is the home network.
INNER_INTERFACE='($2 ~ /^(docker|veth|virbr)/ || ($2 ~ /^br-[0-9a-f]+$/ && length($2) == 15))'

first_lan_address() {
    # The first IPv4 address of `hostname -I` (stdin) that is not a Docker or VM bridge:
    # those can come first in the list, and no phone can reach them.
    local bridges
    bridges="$(ip -4 -o addr show 2>/dev/null \
        | awk "$INNER_INTERFACE"' { sub("/.*", "", $4); print $4 }' | tr '\n' ' ' || true)"
    awk -v bridges=" $bridges " '{
        for (i = 1; i <= NF; i++) if ($i !~ /:/ && !index(bridges, " " $i " ")) { print $i; exit }
        print $1
    }'
}

detect_lan_ip() {
    local ip=""
    case "$(uname -s)" in
        Darwin)
            ip="$(ipconfig getifaddr en0 2>/dev/null || true)"
            if [ -z "$ip" ]; then
                ip="$(ipconfig getifaddr en1 2>/dev/null || true)"
            fi
            ;;
        Linux)
            if { [ "${HEALTHSAVE_TEST_WSL:-0}" = "1" ] || { [ -r /proc/version ] && grep -qiE 'microsoft|wsl' /proc/version 2>/dev/null; }; }; then
                if command -v powershell.exe >/dev/null 2>&1; then
                    ip="$(
                        powershell.exe -NoProfile -Command \
                            "\$interfaces = Get-NetIPInterface -AddressFamily IPv4 | Group-Object -AsHashTable -Property InterfaceIndex; \$cfg = Get-NetIPConfiguration | Where-Object { \$_.IPv4DefaultGateway -and \$_.IPv4Address } | Sort-Object { \$iface = \$interfaces[[uint32]\$_.InterfaceIndex]; if (\$iface) { \$iface.InterfaceMetric } else { [int]::MaxValue } } | Select-Object -First 1; if (\$cfg) { \$cfg.IPv4Address | Where-Object { \$_.IPAddress -notlike '127.*' -and \$_.IPAddress -notlike '169.254.*' } | Select-Object -First 1 -ExpandProperty IPAddress }" \
                            2>/dev/null | tr -d '\r' | awk 'NF {print; exit}'
                    )"
                fi
            fi
            if command -v hostname >/dev/null 2>&1; then
                ip="${ip:-$(hostname -I 2>/dev/null | first_lan_address || true)}"
            fi
            if [ -z "$ip" ]; then
                ip="$(ip -4 -o addr show scope global 2>/dev/null | awk "!$INNER_INTERFACE"' { sub("/.*", "", $4); print $4; exit }' || true)"
            fi
            ;;
    esac
    if [ -z "$ip" ]; then
        ip="your-host-ip"
    fi
    printf '%s' "$ip"
}

# ------------------------------------------ dashboard from other devices
# The dashboard shows a health record, so it answers only on this machine until
# the person opens it, and never on a machine whose own address is public.
compose_env_value() {
    # compose_env_value <KEY> - from .env as Compose reads it: the last line wins,
    # quotes and comments are gone.
    [ -f "$ENV_FILE" ] || return 0
    sed -n "s/^$1=//p" "$ENV_FILE" | tail -n 1 | sed 's/[[:space:]]#.*$//' | tr -d "\"' \t\r\n"
}

bind_is_loopback() {
    case "$1" in
        127.*|localhost|::1|"[::1]") return 0 ;;
        *) return 1 ;;
    esac
}

bind_is_wildcard() {
    case "$1" in
        0.0.0.0|::|"[::]"|"*") return 0 ;;
        *) return 1 ;;
    esac
}

web_bind() {
    local bind
    bind="$(compose_env_value WEB_BIND)"
    printf '%s' "${bind:-127.0.0.1}"
}

web_is_open() {
    ! bind_is_loopback "$(web_bind)"
}

web_url_at() {
    case "$1" in
        \[*) printf 'http://%s:4173' "$1" ;;
        *:*) printf 'http://[%s]:4173' "$1" ;;
        *) printf 'http://%s:4173' "$1" ;;
    esac
}

web_url() {
    # The dashboard address to show: one that works from other devices once it is open.
    local bind
    bind="$(web_bind)"
    if bind_is_loopback "$bind"; then
        printf '%s' "$WEB_URL_DEFAULT"
    elif bind_is_wildcard "$bind"; then
        web_url_at "$(detect_lan_ip)"
    else
        web_url_at "$bind"
    fi
}

web_local_url() {
    # Where this machine itself reaches the dashboard.
    local bind
    bind="$(web_bind)"
    if bind_is_loopback "$bind" || bind_is_wildcard "$bind"; then
        printf '%s' "$WEB_URL_DEFAULT"
    else
        web_url_at "$bind"
    fi
}

own_ipv4_addresses() {
    {
        case "$(uname -s)" in
            Darwin) { ifconfig 2>/dev/null || /sbin/ifconfig 2>/dev/null; } | awk '$1 == "inet" { print $2 }' ;;
            *)
                hostname -I 2>/dev/null | tr ' ' '\n'
                ip -4 -o addr show 2>/dev/null | awk '{ sub("/.*", "", $4); print $4 }'
                ;;
        esac
        detect_lan_ip
        echo
    } | grep -E '^[0-9]+(\.[0-9]+){3}$' | sort -u || true
}

ipv4_is_private() {
    # Home, link-local, carrier or Tailscale (100.64/10) and test ranges.
    case "$1" in
        0.*|10.*|127.*|169.254.*|192.168.*|198.1[89].*) return 0 ;;
        172.1[6-9].*|172.2[0-9].*|172.3[01].*) return 0 ;;
        100.6[4-9].*|100.[7-9][0-9].*|100.1[01][0-9].*|100.12[0-7].*) return 0 ;;
        *) return 1 ;;
    esac
}

public_address_for() {
    # public_address_for <bind> - the public address the dashboard would answer on, or nothing.
    local addresses="$1"
    local address
    bind_is_loopback "$1" && return 0
    bind_is_wildcard "$1" && addresses="$(own_ipv4_addresses)"
    for address in $addresses; do
        case "$address" in *:*) continue ;; esac
        if ! ipv4_is_private "$address"; then
            printf '%s' "$address"
            return 0
        fi
    done
}

explain_public_address() {
    log_warn "This machine has the public address $1. Sign-in goes over plain HTTP, so an open dashboard would show your password and your health data to the internet."
    cat >&2 <<'EOF'
       Reach it from your own devices another way:
         Tailscale:                    docs/operations/remote-access.md
         your own domain with HTTPS:   docs/operations/reverse-proxy.md
EOF
}

running_services() {
    docker compose ps --status running --services 2>/dev/null || true
}

web_sign_in_state() {
    # What Settings -> Web sign-in holds: password, off, none (WEB_PASSWORD in .env
    # decides), or unknown when the running dashboard cannot be asked.
    local said
    # shellcheck disable=SC2016
    said="$(run_with_timeout 15 docker compose exec -T web sh -c \
        'f="${WEB_AUTH_FILE:-/app/data/web-auth.json}"; if [ -e "$f" ]; then grep -Eo "\"mode\": *\"[a-z]+\"" "$f"; else echo none; fi' \
        </dev/null 2>/dev/null | tr -d ' ' || true)"
    case "$said" in
        *'"mode":"password"'*) printf 'password' ;;
        *'"mode":"off"'*) printf 'off' ;;
        none) printf 'none' ;;
        *) printf 'unknown' ;;
    esac
}

web_listens_on() {
    # The address Docker really publishes the running dashboard on, or nothing.
    local published
    published="$(docker compose port web 4173 2>/dev/null | head -n 1 || true)"
    printf '%s' "${published%:*}"
}

apply_web_bind() {
    # Restarts only the dashboard, with the address from .env, and waits until it answers.
    local attempt=0
    COMPOSE_PROGRESS=quiet docker compose up -d --no-deps web || return 1
    while [ "$attempt" -lt 30 ]; do
        curl -fsS --connect-timeout 1 --max-time 3 "$(web_local_url)/" >/dev/null 2>&1 && return 0
        attempt=$((attempt + 1))
        sleep 1
    done
    return 1
}

open_dashboard() {
    # Opens the dashboard to the home network, or says why not and returns 1.
    local before bind public
    before="$(web_bind)"
    bind="$before"
    bind_is_loopback "$bind" && bind="0.0.0.0"

    if bind_is_wildcard "$bind" && [ -z "$(own_ipv4_addresses)" ]; then
        log_error "Could not read this machine's network addresses, so the dashboard stays on this machine: it must not open on a public address."
        return 1
    fi
    public="$(public_address_for "$bind")"
    if [ -n "$public" ]; then
        explain_public_address "$public"
        return 1
    fi
    if ! running_services | grep -qx web; then
        log_error "The dashboard is not running, so its sign-in cannot be checked. Start it with '${CLI} up', then run '${CLI} lan on'."
        return 1
    fi

    local new_password=""
    case "$(web_sign_in_state)" in
        password) ;;
        none)
            if [ -z "$(compose_env_value WEB_PASSWORD)" ]; then
                new_password="$(rand_hex)"
                ensure_env_value WEB_PASSWORD "$new_password"
                [ -n "$(compose_env_value WEB_SESSION_SECRET)" ] || ensure_env_value WEB_SESSION_SECRET "$(rand_api_key)"
            fi
            ;;
        off)
            log_error "The dashboard's sign-in is turned off in its Settings, so everyone on your network could read your health data. Set a password in Settings -> Web sign-in, or go back to the one in .env with '${CLI} web-password reset'. Then run '${CLI} lan on'."
            return 1
            ;;
        *)
            log_error "Could not read whether the dashboard asks for a password, so it stays on this machine. Look at '${CLI} logs web'."
            return 1
            ;;
    esac

    [ "$bind" = "$before" ] || ensure_env_value WEB_BIND "$bind"
    if ! apply_web_bind || bind_is_loopback "$(web_listens_on)"; then
        ensure_env_value WEB_BIND "$before"
        apply_web_bind || true
        log_error "The dashboard did not come up on ${bind}, so it is back to ${before}. Look at '${CLI} logs web'."
        return 1
    fi
    log_ok "The dashboard is open to your home network: $(web_url)"
    if [ -n "$new_password" ]; then
        echo "  Sign in with this new password: ${new_password}"
    fi
    return 0
}

print_open_dashboard_notes() {
    echo "  The dashboard uses plain HTTP: fine at home, but never forward port 4173 on your router."
    if [ "$(docker_host_kind)" = "linux" ]; then
        echo "  Docker opens the port past a firewall such as ufw. '${CLI} lan off' closes it."
    else
        echo "  '${CLI} lan off' closes it again."
    fi
}

print_web_address() {
    echo "  Observatory web: $(web_url)$(closed_dashboard_hint)"
}

closed_dashboard_hint() {
    # What follows a localhost address: how to reach the dashboard from another device.
    web_is_open && return 0
    if [ -n "$(public_address_for 0.0.0.0)" ]; then
        printf ' (only on this machine; from elsewhere: docs/operations/remote-access.md)'
    else
        printf " (only on this machine; for your other devices at home run '%s lan on')" "$CLI"
    fi
}

ask_open_dashboard() {
    # Asks during setup; true when the person wants the dashboard on the home network.
    [ -t 0 ] || return 1
    web_is_open && return 1
    [ -z "$(public_address_for 0.0.0.0)" ] || return 1
    prompt_yes_no "Open the dashboard to other devices on your home network? It asks for a password" "y/N"
}

# ---------------------------------------------------------------- hardware
# Pure functions - each writes one line to stdout, reads no globals, so
# they can be sourced directly in unit tests.
detect_ram_gb() {
    local bytes kb
    case "$(uname -s)" in
        Darwin)
            bytes="$(sysctl -n hw.memsize 2>/dev/null || true)"
            if [ -n "$bytes" ] && [ "$bytes" -gt 0 ] 2>/dev/null; then
                echo $(( bytes / 1024 / 1024 / 1024 ))
                return
            fi
            ;;
        Linux)
            if [ -r /proc/meminfo ]; then
                kb="$(awk '/^MemTotal:/ {print $2; exit}' /proc/meminfo 2>/dev/null || true)"
                if [ -n "$kb" ] && [ "$kb" -gt 0 ] 2>/dev/null; then
                    echo $(( kb / 1024 / 1024 ))
                    return
                fi
            fi
            ;;
    esac
    # Fallback: conservative 16 GB assumption (D3).
    echo 16
}

detect_gpu_kind() {
    local os
    os="$(uname -s)"

    if [ "$os" = "Darwin" ]; then
        # Intel Mac → none: Ollama Metal backend is Apple-Silicon only (D8).
        if [ "$(uname -m)" = "arm64" ]; then
            echo apple_silicon
        else
            echo none
        fi
        return
    fi

    # Linux (and WSL2 which reports as Linux).
    if command -v nvidia-smi >/dev/null 2>&1; then
        if timeout 2s nvidia-smi --version >/dev/null 2>&1; then
            echo nvidia
            return
        fi
    fi
    if command -v lspci >/dev/null 2>&1; then
        if lspci 2>/dev/null | grep -iE 'vga|3d|display' | grep -iE 'amd|radeon|advanced micro' >/dev/null 2>&1; then
            echo amd
            return
        fi
    fi
    echo none
}

recommend_model() {
    local ram_gb="$1"
    local gpu_kind="$2"
    # Guard non-integer input - fall back to the safe default.
    if ! [[ "$ram_gb" =~ ^[0-9]+$ ]]; then
        echo gemma3:4b
        return
    fi

    if [ "$ram_gb" -lt 6 ]; then
        echo SKIP
        return
    fi

    # Picks default to the 2026 generations (Llama 3.3, Qwen 3, Gemma 3,
    # Llama 4 Scout). Older tags like llama3.1:8b still work; the
    # recommendation just reflects what's current and best-in-class for
    # narrative briefings.
    case "$gpu_kind" in
        nvidia)
            if   [ "$ram_gb" -lt 10 ]; then echo gemma3:4b
            elif [ "$ram_gb" -lt 18 ]; then echo qwen3:8b
            elif [ "$ram_gb" -lt 36 ]; then echo qwen3:14b
            elif [ "$ram_gb" -lt 96 ]; then echo gemma3:27b
            else                            echo llama4:scout
            fi
            ;;
        *)
            if   [ "$ram_gb" -lt 10 ]; then echo llama3.2:1b
            elif [ "$ram_gb" -lt 18 ]; then echo gemma3:4b
            elif [ "$ram_gb" -lt 36 ]; then echo qwen3:8b
            elif [ "$ram_gb" -lt 96 ]; then echo qwen3:14b
            else                            echo llama3.3:70b
            fi
            ;;
    esac
}

describe_gpu_kind() {
    case "$1" in
        apple_silicon) echo 'Apple Silicon GPU (unified memory)' ;;
        nvidia)        echo 'NVIDIA GPU (CUDA)' ;;
        amd)           echo 'AMD GPU' ;;
        *)             echo 'no dedicated GPU' ;;
    esac
}

describe_model_size() {
    case "$1" in
        # Current recommendations (2026 generation)
        llama3.2:1b)   echo '~1.3 GB resident, fast, lower quality' ;;
        gemma3:4b)     echo '~3 GB, friendly prose, fits low-RAM machines' ;;
        qwen3:8b)      echo '~5 GB, strong all-rounder, current default' ;;
        qwen3:14b)     echo '~9 GB, sharper narrative, fits 16 GB GPUs' ;;
        gemma3:27b)    echo '~17 GB, premium prose on dGPU' ;;
        llama3.3:70b)  echo '~40 GB, top-tier quality on big hardware' ;;
        llama4:scout)  echo '~40 GB active (MoE, 109 B total), reasoning + prose' ;;
        # Still supported / pre-existing pulls
        llama3.2:3b)   echo '~2 GB, prior-generation 3 B narrative model' ;;
        llama3.1:8b)   echo '~5 GB, prior-generation default, still capable' ;;
        qwen2.5:14b)   echo '~9 GB, prior-generation strong narrative on dGPU' ;;
        qwen2.5:32b)   echo '~20 GB, prior-generation 32 B model' ;;
        llama3.1:70b)  echo '~40 GB, prior-generation premium model' ;;
        *)             echo 'custom model tag' ;;
    esac
}

run_with_timeout() {
    local seconds="$1"
    shift
    if command -v timeout >/dev/null 2>&1; then
        timeout --kill-after=1s "$seconds" "$@"
    elif command -v gtimeout >/dev/null 2>&1; then
        gtimeout --kill-after=1s "$seconds" "$@"
    else
        "$@"
    fi
}

docker_available() {
    if ! command -v docker >/dev/null 2>&1; then
        return 1
    fi
    if ! run_with_timeout 2 docker info >/dev/null 2>&1; then
        return 1
    fi
    return 0
}

docker_problem() {
    # Why Docker does not answer: missing, denied, stopped, or "other <its own
    # words>". Empty when it answers after all (docker_available waits only 2 s).
    local said
    if ! command -v docker >/dev/null 2>&1; then
        printf 'missing'
        return 0
    fi
    if said="$(LC_ALL=C run_with_timeout 15 docker info 2>&1)"; then
        return 0
    fi
    case "$said" in
        *"permission denied"*) printf 'denied' ;;
        *"Is the docker daemon running"*|"") printf 'stopped' ;;
        *) printf 'other %s' "$(printf '%s\n' "$said" | awk 'NF { last = $0 } END { print last }')" ;;
    esac
}

docker_host_kind() {
    case "$(uname -s)" in
        Darwin) printf 'mac' ;;
        *)
            if [ -r /proc/version ] && grep -qiE 'microsoft|wsl' /proc/version 2>/dev/null; then
                printf 'wsl'
            else
                printf 'linux'
            fi
            ;;
    esac
}

print_join_docker_group() {
    cat >&2 <<'EOF'
         sudo usermod -aG docker "$USER"
       Then sign out and in again. For this terminal only, right now: newgrp docker
       (Members of the docker group can control this whole machine.)
EOF
}

explain_docker_problem() {
    # explain_docker_problem <docker_problem output> - what is wrong and the way out.
    # install.sh says the same before it downloads anything; keep both alike.
    local kind
    kind="$(docker_host_kind)"
    case "$1" in
        missing)
            log_error "Docker is not installed. HealthSave Observatory runs in Docker."
            case "$kind" in
                mac) echo "       Install Docker Desktop: https://docs.docker.com/desktop/setup/install/mac-install/" >&2 ;;
                wsl) echo "       Install Docker Desktop on Windows and turn on its WSL integration: https://docs.docker.com/desktop/features/wsl/" >&2 ;;
                *)
                    echo "       Install it with Docker's own script:" >&2
                    echo "         curl -fsSL https://get.docker.com | sudo sh" >&2
                    print_join_docker_group
                    echo "       Other ways to install it: https://docs.docker.com/engine/install/" >&2
                    ;;
            esac
            ;;
        denied)
            log_error "Docker is here, but your user may not use it. Add your user to the docker group:"
            print_join_docker_group
            ;;
        *)
            log_error "Docker is not running. Start it:"
            case "$kind" in
                mac) echo "         open -a Docker     (or start Docker Desktop, OrbStack or Colima yourself)" >&2 ;;
                wsl) echo "       Start Docker Desktop on Windows, with its WSL integration turned on." >&2 ;;
                *) echo "         sudo systemctl start docker     (or start Docker Desktop, if you use that)" >&2 ;;
            esac
            case "$1" in
                "other "*) echo "       Docker says: ${1#other }" >&2 ;;
            esac
            ;;
    esac
}

require_docker() {
    local problem
    docker_available && return 0
    problem="$(docker_problem)"
    [ -z "$problem" ] && return 0
    explain_docker_problem "$problem"
    exit 1
}

require_compose() {
    if ! docker compose version >/dev/null 2>&1; then
        log_error "Docker is here, but its Compose plugin is not. Install Docker Compose, then run this again: https://docs.docker.com/compose/install/linux/"
        exit 1
    fi
}

compose() {
    docker compose "$@"
}

# Files the containers read straight from this checkout. Each container runs as
# its own user, so a clone made under a strict umask (077) leaves them
# unreadable: the database cannot load its schema and Grafana its dashboards.
# They are public repository files with no secrets.
CHECKOUT_MOUNTS="db/schema.sql db/first-start-memory.sh deploy/grafana deploy/mosquitto deploy/tailscale"

make_mounted_files_readable() {
    local path
    for path in $CHECKOUT_MOUNTS; do
        [ -e "$path" ] && chmod -R go+rX "$path" 2>/dev/null
    done
    return 0
}

# Docker redraws its download progress in place on a terminal. Anywhere else it is
# thousands of lines, so there one line says what comes and one says it is done.
QUIET_DOCKER=0

image_download_mb() {
    # Compressed download in MB, measured for v1.6.14 on amd64; empty when not known.
    case "$1" in
        */healthsave-observatory-web:*) printf '85' ;;
        */healthsave-observatory:*) printf '256' ;;
        timescale/timescaledb:*) printf '730' ;;
        grafana/grafana-oss:*) printf '128' ;;
    esac
}

missing_images() {
    # missing_images [--profile NAME]... - images Compose still has to download, one per line.
    local image
    docker compose "$@" config --images 2>/dev/null | sort -u | while read -r image; do
        docker image inspect "$image" >/dev/null 2>&1 </dev/null || printf '%s\n' "$image"
    done || true
}

announce_download() {
    # announce_download <image>... - one line: how many images, how big, how long.
    local image mb
    local total=0
    local unknown=""
    for image in "$@"; do
        mb="$(image_download_mb "$image")"
        if [ -n "$mb" ]; then
            total=$((total + mb))
        else
            unknown="${unknown:+$unknown, }${image}"
        fi
    done
    local size=""
    if [ "$total" -ge 1000 ]; then
        size="about $(((total + 50) / 1000)).$(((total + 50) % 1000 / 100)) GB"
    elif [ "$total" -gt 0 ]; then
        size="about $((total / 10 * 10)) MB"
    fi
    if [ -n "$unknown" ]; then
        size="${size:+$size and }${unknown}, size not known here"
    fi
    local minutes=""
    [ -n "$unknown" ] || minutes=" At 50 Mbit/s that takes about $((total * 8 / 50 / 60 + 1)) minutes."
    log_info "Downloading $# Docker images (${size}).${minutes} Nothing more is printed until it is done."
}

compose_up() {
    # compose_up [--profile NAME]... up <arguments> - docker compose, quiet without a terminal.
    if [ "$QUIET_DOCKER" != "1" ] && [ -t 2 ]; then
        docker compose "$@"
        return
    fi

    local missing said
    local profiles=()
    local arg
    for arg in "$@"; do
        [ "$arg" = "up" ] && break
        profiles+=("$arg")
    done
    missing="$(missing_images ${profiles[@]+"${profiles[@]}"})"
    if [ -n "$missing" ]; then
        # shellcheck disable=SC2086
        announce_download $missing
    fi

    local started="$SECONDS"
    local status=0
    said="$(mktemp)"
    COMPOSE_PROGRESS=quiet docker compose "$@" >"$said" 2>&1 || status=$?
    if [ "$status" -ne 0 ]; then
        tail -n 40 "$said" >&2
    else
        grep -iE 'warn' "$said" >&2 || true
        if [ -n "$missing" ]; then
            log_ok "Downloaded and started after $((SECONDS - started)) seconds."
        fi
    fi
    rm -f "$said"
    return "$status"
}

start_compose_services() {
    local enable_ollama="${1:-0}"

    make_mounted_files_readable

    if [ "$enable_ollama" -eq 1 ]; then
        compose_up --profile local-ai up -d
    else
        compose_up up -d
    fi
}

prompt_default() {
    # prompt_default <prompt> <default> -> value
    local prompt="$1"
    local default_value="$2"
    local answer=""
    if [ -t 0 ]; then
        printf '%s [%s]: ' "$prompt" "$default_value" >&2
        read -r answer || answer=""
    fi
    if [ -z "$answer" ]; then
        printf '%s' "$default_value"
    else
        printf '%s' "$answer"
    fi
}

prompt_yes_no() {
    # prompt_yes_no <prompt> <default y|N> -> returns 0 for yes
    local prompt="$1"
    local default="$2"
    local answer=""
    if [ -t 0 ]; then
        printf '%s [%s]: ' "$prompt" "$default" >&2
        read -r answer || answer=""
    fi
    if [ -z "$answer" ]; then
        answer="$default"
    fi
    case "$answer" in
        y|Y|yes|YES|Yes) return 0 ;;
        *) return 1 ;;
    esac
}

write_env_file() {
    local db_password="$1"
    local grafana_password="$2"
    local api_key="$3"
    cat >"$ENV_FILE" <<EOF
DB_PASSWORD=${db_password}
GRAFANA_PASSWORD=${grafana_password}

# Grafana exposes the full PHI dashboard. It binds to 127.0.0.1 (loopback) by
# default; set GRAFANA_BIND=0.0.0.0 to reach it from other devices on your LAN.
GRAFANA_BIND=127.0.0.1

# The Observatory web dashboard (your friendly default surface) also exposes
# PHI; it binds to 127.0.0.1 (loopback) by default. './healthsave lan on' opens
# it to other devices on your LAN, 'lan off' closes it.
WEB_BIND=127.0.0.1
# Password for signing in to the web dashboard (show it again with
# 'healthsave pair'). Empty = no sign-in, only safe while WEB_BIND=127.0.0.1.
WEB_PASSWORD=$(rand_hex)
# Mixed into the sign-in cookie key; change it to sign out every browser.
WEB_SESSION_SECRET=$(rand_api_key)

# Access control. API_KEY gates the API via the X-API-Key header; setup
# generates one (show it again with 'healthsave pair'). Empty = open access: the
# bundled compose then serves everyone on your network and the server logs a loud
# warning at startup. ALLOW_NO_AUTH=true acknowledges open mode. ALLOW_MULTI_USER
# =true honors the X-User-Id header for per-owner data (default off = single
# owner; leave off unless you run a trusted multi-user household).
API_KEY=${api_key}
ALLOW_NO_AUTH=
ALLOW_MULTI_USER=

# Optional image pins. Override only when deliberately upgrading.
TIMESCALE_IMAGE=timescale/timescaledb:2.17.2-pg16
GRAFANA_IMAGE=grafana/grafana-oss:11.2.0

# LLM provider for the Phase 1 AI analysis engine. The local-first
# default runs fully on-device via Ollama - no data ever leaves the
# Docker network. Change these only if you explicitly want to use a
# cloud provider. Keep its key here in LLM_API_KEY and leave api_key
# empty in config.yaml, which other users on this host may be able to read.
LLM_PROVIDER=ollama
LLM_BASE_URL=http://ollama:11434
LLM_API_KEY=
OLLAMA_MODEL=llama3.1:8b

# setup.sh creates config.yaml and keeps Compose pointed at it.
# Manual docker compose users can keep .env.example's config.yaml.example.
ANALYSIS_CONFIG_FILE=./config.yaml

# Locks the passwords and tokens this server stores for you: the
# destination of your messages, an AI provider key, Whoop. Keep it: with
# another key they no longer open and have to be typed again.
HDH_TOKEN_ENC_KEY=$(rand_storage_key)

# Optional source plugins. Leave blank unless you are enabling Whoop
# or Amazfit/Zepp polling.
WHOOP_CLIENT_ID=
WHOOP_CLIENT_SECRET=
WHOOP_REDIRECT_URI=
WHOOP_POLL_CRON=
AMAZFIT_APP_TOKEN=
AMAZFIT_USER_ID=
AMAZFIT_REGION=us
AMAZFIT_POLL_CRON=

# Optional Home Assistant MQTT bridge. Leave disabled unless you want
# retained MQTT discovery + state topics for Home Assistant. Use
# --profile home-assistant, and optionally --profile mosquitto for the
# bundled broker.
HA_MQTT_ENABLED=false
HA_MQTT_BROKER=mqtt
HA_MQTT_PORT=1883
HA_MQTT_USERNAME=
HA_MQTT_PASSWORD=
HA_MQTT_DISCOVERY_PREFIX=homeassistant
HA_MQTT_STATE_TOPIC_PREFIX=observatory
HA_MQTT_DEVICE_IDENTIFIER=observatory
HA_MQTT_DEVICE_NAME=HealthSave Observatory
HA_MQTT_LEGACY_STATE_TOPIC_PREFIX=
HA_MQTT_LEGACY_DEVICE_IDENTIFIER=
HA_MQTT_LEGACY_DEVICE_NAME=
HA_MQTT_PUBLISH_INTERVAL_SECONDS=60
MOSQUITTO_PORT=1883
# Login for the bundled Mosquitto broker. Enter the same values in Home
# Assistant's MQTT integration. The bridge uses them when HA_MQTT_USERNAME
# and HA_MQTT_PASSWORD are empty.
MOSQUITTO_USERNAME=healthsave
MOSQUITTO_PASSWORD=$(rand_hex)
EOF
    chmod 600 "$ENV_FILE" 2>/dev/null || true
}

read_env_value() {
    # read_env_value <KEY> - first matching value from .env, empty if absent.
    [ -f "$ENV_FILE" ] || return 0
    grep -E "^$1=" "$ENV_FILE" 2>/dev/null | head -n 1 | cut -d= -f2 || true
}

set_env_model() {
    # Update OLLAMA_MODEL=<tag> in .env. Portable sed (BSD + GNU) via -i.bak.
    local model_tag="$1"
    [ -z "$model_tag" ] && return 0
    [ ! -f "$ENV_FILE" ] && return 0
    if grep -q '^OLLAMA_MODEL=' "$ENV_FILE" 2>/dev/null; then
        sed -i.bak "s|^OLLAMA_MODEL=.*|OLLAMA_MODEL=${model_tag}|" "$ENV_FILE"
        rm -f "${ENV_FILE}.bak"
    else
        printf 'OLLAMA_MODEL=%s\n' "$model_tag" >>"$ENV_FILE"
    fi
}

ensure_env_value() {
    # ensure_env_value <KEY> <VALUE> - add or replace KEY in .env.
    local key="$1"
    local value="$2"
    [ ! -f "$ENV_FILE" ] && return 0
    if grep -q "^${key}=" "$ENV_FILE" 2>/dev/null; then
        sed -i.bak "s|^${key}=.*|${key}=${value}|" "$ENV_FILE"
        rm -f "${ENV_FILE}.bak"
    else
        printf '%s=%s\n' "$key" "$value" >>"$ENV_FILE"
    fi
}

check_config_key() {
    [ -f "$CONFIG_FILE" ] || return 0
    if awk '
        { sub(/(^|[[:space:]])#.*/, "") }
        match($0, /(^|[{,])[[:space:]]*["\047]?api_key["\047]?[[:space:]]*:[[:space:]]*/) {
            value = substr($0, RSTART + RLENGTH)
            if (value !~ /^(""|\047\047|null|Null|NULL|~)?[[:space:]]*([,}]|$)/) found = 1
        }
        END { exit !found }
    ' "$CONFIG_FILE"; then
        log_warn "$CONFIG_FILE contains an AI key. Other users on this host may be able to read it. Move the key to LLM_API_KEY in .env (chmod 600 .env) and leave api_key empty in $CONFIG_FILE."
    elif [ "${1:-}" = "permissions" ] && [ -z "$(find "$CONFIG_FILE" -prune -perm -004 2>/dev/null)" ]; then
        log_warn "config.yaml is readable only by you, so the API and worker containers cannot read it and keep restarting. Run 'chmod 644 config.yaml', then '${CLI} up'."
    fi
}

write_config_from_example() {
    # The containers run as their own user and read config.yaml through a
    # bind mount, so it must stay readable whatever the caller's umask is.
    # Secrets belong in .env (mode 600), not here.
    cp "$CONFIG_EXAMPLE" "$CONFIG_FILE"
    chmod 644 "$CONFIG_FILE"
}

set_config_job_enabled() {
    # set_config_job_enabled <analysis-job> true|false - flips analysis.<job>.enabled
    local job="$1"
    local enabled="$2"
    [ ! -f "$CONFIG_FILE" ] && return 0
    local tmp="${CONFIG_FILE}.tmp.$$"
    awk -v job="$job" -v enabled="$enabled" '
        BEGIN { in_analysis = 0; in_job = 0 }
        /^analysis:/ { in_analysis = 1; in_job = 0; print; next }
        /^[^[:space:]][^:]*:/ {
            if ($0 !~ /^analysis:/) { in_analysis = 0; in_job = 0 }
        }
        in_analysis && /^  [A-Za-z_][A-Za-z_]*:/ { in_job = ($1 == job ":") }
        in_job && /^    enabled:/ {
            sub(/enabled:.*/, "enabled: " enabled)
            print
            next
        }
        { print }
    ' "$CONFIG_FILE" >"$tmp"
    cat "$tmp" >"$CONFIG_FILE"
    rm -f "$tmp"
}

set_config_daily_briefing_enabled() {
    # set_config_daily_briefing_enabled true|false
    set_config_job_enabled daily_briefing "$1"
}

set_config_anomaly_detection_enabled() {
    # set_config_anomaly_detection_enabled true|false
    set_config_job_enabled anomaly_detection "$1"
}

# Jobs that compute findings on this machine with no language model, so a fresh
# install shows Findings without any AI setup. Nothing leaves the box.
LOCAL_ANALYSIS_JOBS="anomaly_detection trend_analysis correlation_analysis recovery"

enable_local_analysis_jobs() {
    local job
    for job in $LOCAL_ANALYSIS_JOBS; do
        set_config_job_enabled "$job" true
    done
}

set_config_llm_model() {
    # set_config_llm_model <ollama-model-tag>
    local model_tag="$1"
    [ -z "$model_tag" ] && return 0
    [ ! -f "$CONFIG_FILE" ] && return 0
    local tmp="${CONFIG_FILE}.tmp.$$"
    awk -v model="$model_tag" '
        BEGIN { in_llm = 0 }
        /^llm:/ { in_llm = 1; print; next }
        /^[^[:space:]][^:]*:/ {
            if ($0 !~ /^llm:/) { in_llm = 0 }
        }
        in_llm && /^  model:/ {
            sub(/model:.*/, "model: \"" model "\"")
            print
            next
        }
        { print }
    ' "$CONFIG_FILE" >"$tmp"
    cat "$tmp" >"$CONFIG_FILE"
    rm -f "$tmp"
}

wait_for_ollama() {
    # Wait up to 120s for the Ollama HTTP API to accept requests.
    local max_attempts=40
    local attempt=0
    while [ "$attempt" -lt "$max_attempts" ]; do
        if curl -fsS --connect-timeout 1 --max-time 3 "${OLLAMA_URL_DEFAULT}/" >/dev/null 2>&1; then
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 3
    done
return 1
}

wait_for_api_ready() {
# Wait up 120s API /ready accept requests.
local max_attempts=60
local attempt=0
while [ "$attempt" -lt "$max_attempts" ]; do
        if curl -fsS --connect-timeout 1 --max-time 3 "${API_URL_DEFAULT}/ready" >/dev/null 2>&1; then
return 0
fi
attempt=$((attempt + 1))
sleep 2
done
return 1
}

wait_for_grafana_ready() {
    # Grafana sets up its own database on first start, which takes about a
    # minute after the API is ready; doctor checks it, so setup waits for it.
    local attempt=0
    while [ "$attempt" -lt 60 ]; do
        if curl -fsS --connect-timeout 1 --max-time 3 "${GRAFANA_URL_DEFAULT}/api/health" >/dev/null 2>&1; then
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
    done
    return 1
}

wait_for_services_ready() {
    # wait_for_services_ready [open] - with 1 the dashboard opens to the home
    # network as soon as the API answers, a minute before Grafana does.
    log_info "Waiting for API readiness on ${API_URL_DEFAULT}/ready..."
    if wait_for_api_ready; then
        log_ok "API ready."
    else
        log_warn "API did not become ready within 120 seconds. Run '${CLI} logs api' if doctor fails."
    fi
    if [ "${1:-0}" = "1" ]; then
        open_dashboard || log_warn "The dashboard stays closed to other devices."
    fi
    log_info "Waiting for Grafana on ${GRAFANA_URL_DEFAULT} (its first start takes about a minute)..."
    if wait_for_grafana_ready; then
        log_ok "Grafana ready."
    else
        log_warn "Grafana did not answer within 120 seconds. Run '${CLI} logs grafana' if doctor fails."
    fi
}

check_endpoint() {
    # check_endpoint <label> <url>
    local label="$1"
    local url="$2"
    if curl -fsS --connect-timeout 1 --max-time 3 "$url" >/dev/null 2>&1; then
        log_ok "${label}: ${url} reachable"
        return 0
    fi
    log_error "${label}: ${url} NOT reachable"
    return 1
}

# ------------------------------------------------------------------ setup
cmd_setup() {
    log_info "HealthSave Observatory bootstrap - self-hosted setup"

    require_docker
    require_compose

    # --- .env (preserve if present) -------------------------------------
    if [ -f "$ENV_FILE" ]; then
        log_warn "$ENV_FILE already exists - keeping the existing values."
    else
        if [ ! -f "$ENV_EXAMPLE" ]; then
            log_error "$ENV_EXAMPLE is missing - cannot generate $ENV_FILE."
            exit 1
        fi
        local generated_db_pw
        generated_db_pw="$(rand_hex)"
        local generated_grafana_pw
        generated_grafana_pw="$(rand_hex)"
        local api_key_default
        api_key_default="$(rand_api_key)"

        local db_pw grafana_pw api_key
        log_info "Press Enter to accept generated defaults; type a value to override."
        db_pw="$(prompt_default 'Database password' "$generated_db_pw")"
        grafana_pw="$(prompt_default 'Grafana admin password' "$generated_grafana_pw")"
        api_key="$(prompt_default "API key for the X-API-Key header (type 'open' to run without one)" "$api_key_default")"
        if [ "$api_key" = "open" ]; then
            api_key=""
            log_warn "No API key: anyone who can reach port 8000 can read and write your health data."
        fi

        write_env_file "$db_pw" "$grafana_pw" "$api_key"
        log_ok "Wrote $ENV_FILE"
    fi

    # --- config.yaml (preserve if present) ------------------------------
    if [ -f "$CONFIG_FILE" ]; then
        log_warn "$CONFIG_FILE already exists - keeping the existing values."
    else
        if [ ! -f "$CONFIG_EXAMPLE" ]; then
            log_error "$CONFIG_EXAMPLE is missing - cannot generate $CONFIG_FILE."
            exit 1
        fi
        write_config_from_example
        log_ok "Wrote $CONFIG_FILE from $CONFIG_EXAMPLE"
    fi
    check_config_key

    # --- Ollama opt-in --------------------------------------------------
    local enable_ollama=0
    if prompt_yes_no 'Enable local LLM (Ollama) for AI analysis?' 'y/N'; then
        enable_ollama=1
    fi

    local OLLAMA_MODEL_CHOICE=""
    if [ "$enable_ollama" -eq 1 ]; then
        local ram_gb gpu_kind gpu_label recommended size_hint
        ram_gb="$(detect_ram_gb)"
        gpu_kind="$(detect_gpu_kind)"
        gpu_label="$(describe_gpu_kind "$gpu_kind")"
        recommended="$(recommend_model "$ram_gb" "$gpu_kind")"

        if [ "$recommended" = "SKIP" ]; then
            log_warn "Detected: ${ram_gb} GB RAM, ${gpu_label}."
            log_warn "Your system has less than 6 GB RAM. AI features won't run reliably. Skipping Ollama setup."
            enable_ollama=0
        else
            size_hint="$(describe_model_size "$recommended")"
            log_info "Detected: ${ram_gb} GB RAM, ${gpu_label}."
            log_info "Recommended model: ${recommended} (${size_hint})"
            log_info "Press Enter to accept, or type a different tag (e.g. llama3.2:3b)."
            OLLAMA_MODEL_CHOICE="$(prompt_default 'Ollama model' "$recommended")"
            log_info "Using Ollama model: ${OLLAMA_MODEL_CHOICE}"
        fi
    fi

    if [ "$enable_ollama" -eq 1 ]; then
        if [ -f "$COMPOSE_OVERRIDE" ]; then
            log_warn "$COMPOSE_OVERRIDE already exists - leaving it as-is."
        else
            if [ ! -f "$COMPOSE_OVERRIDE_EXAMPLE" ]; then
                log_error "$COMPOSE_OVERRIDE_EXAMPLE is missing - cannot enable Ollama."
                exit 1
            fi
            cp "$COMPOSE_OVERRIDE_EXAMPLE" "$COMPOSE_OVERRIDE"
            log_ok "Copied $COMPOSE_OVERRIDE_EXAMPLE → $COMPOSE_OVERRIDE"
        fi
        # Persist the chosen model into .env so direct-compose runs and
        # pull_model below both pick it up.
        if [ -n "${OLLAMA_MODEL_CHOICE:-}" ]; then
            set_env_model "$OLLAMA_MODEL_CHOICE"
            log_ok "Set OLLAMA_MODEL=${OLLAMA_MODEL_CHOICE} in $ENV_FILE"
        fi
    else
        log_info "Skipping Ollama. The stack will run without a local LLM."
    fi

    ensure_env_value "ANALYSIS_CONFIG_FILE" "./config.yaml"
    enable_local_analysis_jobs
    if [ "$enable_ollama" -eq 1 ]; then
        set_config_daily_briefing_enabled true
        if [ -n "${OLLAMA_MODEL_CHOICE:-}" ]; then
            set_config_llm_model "$OLLAMA_MODEL_CHOICE"
        fi
    else
        set_config_daily_briefing_enabled false
    fi

    local open_web=0
    if ask_open_dashboard; then
        open_web=1
    fi

    # --- bring the stack up --------------------------------------------
    log_info "Starting Docker services (this may take a few minutes on first run)..."
    start_compose_services "$enable_ollama"
    wait_for_services_ready "$open_web"

    # --- pull the Ollama model, if opted in ----------------------------
    if [ "$enable_ollama" -eq 1 ]; then
        log_info "Waiting for Ollama to become ready on ${OLLAMA_URL_DEFAULT}..."
        if ! wait_for_ollama; then
            log_error "Ollama did not become ready within 120 seconds. Check 'docker compose logs ollama'."
            exit 1
        fi
        # Prefer the in-process choice so we don't re-parse .env right after
        # writing it; fall back to .env, then to the proven 8b default.
        local model_name="${OLLAMA_MODEL_CHOICE:-}"
        if [ -z "$model_name" ]; then
            model_name="$(read_env_value OLLAMA_MODEL)"
        fi
        if [ -z "$model_name" ]; then
            model_name="llama3.1:8b"
        fi
        log_info "Pulling Ollama model '${model_name}' (streaming progress)..."
        compose exec -T ollama ollama pull "$model_name"
        log_ok "Ollama model '${model_name}' is ready."
    fi

    # --- final summary --------------------------------------------------
    local grafana_user="admin"
    local grafana_pw
    grafana_pw="$(read_env_value GRAFANA_PASSWORD)"

    echo
    log_ok "HealthSave Observatory is up."
    echo "  ▸ Observatory:  $(web_url)   ← your dashboard$(closed_dashboard_hint)"
    echo "  API:            ${API_URL_DEFAULT}   (health: /ready)"
    echo "  Grafana:        ${GRAFANA_URL_DEFAULT}  (optional power-user view — user: ${grafana_user}, pass: ${grafana_pw})"
    if web_is_open; then
        print_open_dashboard_notes
    fi
    echo
    print_web_password
    print_pairing_block "$(default_server_url)" "$(read_env_value API_KEY)"
    echo
    log_info "Next step: ${CLI} doctor - checks that every service is healthy."
}

# ------------------------------------------------------------------ doctor
cmd_doctor() {
    check_config_key
    log_info "Running post-install health checks..."
    local failures=0

    require_docker

    # --- compose services ----------------------------------------------
    local ps_output
    ps_output="$(compose ps --format '{{.Service}} {{.State}}' 2>/dev/null || true)"
    if [ -z "$ps_output" ]; then
        log_error "docker compose ps returned no services. Did you run '${CLI} setup' first?"
        exit 1
    fi

    while IFS=' ' read -r svc state; do
        [ -z "${svc:-}" ] && continue
        if [ "${state:-}" = "running" ]; then
            log_ok "service ${svc}: running"
        else
            log_error "service ${svc}: ${state:-unknown}"
            failures=$((failures + 1))
        fi
    done <<<"$ps_output"

    # --- API endpoints --------------------------------------------------
    check_endpoint "API /health" "${API_URL_DEFAULT}/health" || failures=$((failures + 1))
    check_endpoint "API /ready"  "${API_URL_DEFAULT}/ready"  || failures=$((failures + 1))

    # --- Observatory web (the primary surface) --------------------------
    check_endpoint "Observatory web" "$(web_local_url)/" || failures=$((failures + 1))

    # --- Ollama (only if enabled) --------------------------------------
    if [ -f "$COMPOSE_OVERRIDE" ]; then
        if ! check_endpoint "Ollama /api/tags" "${OLLAMA_URL_DEFAULT}/api/tags"; then
            failures=$((failures + 1))
        fi

        # Configured model + pulled-status line. Best-effort - never fails
        # the doctor since model presence is informational, not gating.
        local configured_model pulled_marker list_output
        configured_model="$(read_env_value OLLAMA_MODEL)"
        if [ -z "$configured_model" ]; then
            configured_model="llama3.1:8b"
        fi
        pulled_marker="?"
        if list_output="$(compose exec -T ollama ollama list 2>/dev/null)"; then
            if printf '%s' "$list_output" | grep -iF "$configured_model" >/dev/null 2>&1; then
                pulled_marker="✓"
            else
                pulled_marker="✗"
            fi
        fi
        log_info "Configured model: ${configured_model}    Pulled: ${pulled_marker}"
    else
        log_info "Configured model: (Ollama disabled)"
    fi

    echo
    if [ "$failures" -gt 0 ]; then
        log_error "Doctor found ${failures} issue(s). Run 'docker compose logs' on any failing service to investigate."
        exit 1
    fi
    log_ok "All checks passed."
}

# --------------------------------------------------------------- dispatch
if [ "${HEALTHSAVE_SETUP_TEST:-0}" != "1" ]; then
    cmd="${1:-setup}"
    if [ -x "$SCRIPT_DIR/healthsave" ]; then
        case "$cmd" in
            setup|"") exec "$SCRIPT_DIR/healthsave" setup advanced ;;
            doctor) exec "$SCRIPT_DIR/healthsave" doctor ;;
            --help|-h|help) exec "$SCRIPT_DIR/healthsave" setup --help ;;
            *)
                log_error "Unknown command: ${cmd}"
                "$SCRIPT_DIR/healthsave" setup --help
                exit 2
                ;;
        esac
    fi
    case "$cmd" in
        setup|"")     cmd_setup ;;
        doctor)       cmd_doctor ;;
        --help|-h|help) print_usage ;;
        *)
            log_error "Unknown command: ${cmd}"
            print_usage
            exit 2
            ;;
    esac
fi
