#!/usr/bin/env bash
# Runs once when the Codespace is created: checks the toolchains and waits for
# the Server and Waterline that run beside the workspace.

set -euo pipefail

/usr/local/bin/wait-for-devcontainer-identity

server_url="${DURABLE_WORKFLOW_SERVER_URL:-http://localhost:8080}"
waterline_url="${DURABLE_WORKFLOW_WATERLINE_URL:-http://localhost:8090}"

timestamp_ms() {
    date +%s%3N
}

run_step() {
    local label="$1" started_ms status
    shift

    started_ms="$(timestamp_ms)"
    printf '==> %s\n' "$label"
    if "$@"; then
        printf '<== %s (%sms)\n' "$label" "$(( $(timestamp_ms) - started_ms ))"
        return 0
    else
        status=$?
    fi
    printf 'Codespace setup failed while %s. Check the output above and the server or waterline container logs, then rebuild the container.\n' "$label" >&2
    return "$status"
}

check_tools() {
    local tool
    for tool in go php composer python3 cargo rustc node npm laravel dw docker; do
        command -v "$tool" >/dev/null || { printf 'Missing %s\n' "$tool" >&2; return 1; }
    done
    printf '%s\n' \
        "$(go version)" \
        "$(php -r 'echo "PHP ", PHP_VERSION;')" \
        "$(python3 --version)" \
        "$(rustc --version)" \
        "Node $(node --version)"
}

wait_until_ready() {
    local url="$1"
    local seconds="$2"
    curl --fail --silent --show-error --output /dev/null \
        --retry "$seconds" --retry-all-errors --retry-delay 1 --retry-max-time "$seconds" \
        --connect-timeout 2 --max-time 5 "$url"
}

setup_started_ms="$(timestamp_ms)"
run_step 'checking the Go, PHP, Python, Rust and Node toolchains' check_tools
run_step "waiting for the Server at ${server_url}" wait_until_ready "${server_url}/api/ready" 180
run_step "waiting for Waterline at ${waterline_url}" wait_until_ready "${waterline_url}/up" 120

printf 'Codespace ready in %sms. Server %s, Waterline %s.\n' \
    "$(( $(timestamp_ms) - setup_started_ms ))" "$server_url" "$waterline_url"
printf 'Next: scripts/dev list, then scripts/dev <app>.\n'
