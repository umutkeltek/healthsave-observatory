#!/usr/bin/env bash
url_encode() {
    # Percent-encode everything outside RFC 3986 unreserved characters.
    local LC_ALL=C
    local input="$1"
    local out=""
    local i ch
    for ((i = 0; i < ${#input}; i++)); do
        ch="${input:i:1}"
        case "$ch" in
            [a-zA-Z0-9.~_-]) out+="$ch" ;;
            *) out+="$(printf '%%%02X' "'$ch")" ;;
        esac
    done
    printf '%s' "$out"
}

pairing_payload() {
    # pairing_payload <server_url> <api_key> - the payload the HealthSave app
    # scans to fill its server URL and API key. The app shows the host and asks
    # before saving, so a stranger's QR cannot silently redirect anyone's data.
    local server_url="$1"
    local api_key="$2"
    local url
    url="healthsave://pair?url=$(url_encode "$server_url")"
    if [ -n "$api_key" ]; then
        url="${url}&key=$(url_encode "$api_key")"
    fi
    printf '%s' "$url"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    pairing_payload "$PAIR_SERVER_URL" "$API_KEY"
fi
