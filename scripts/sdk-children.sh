#!/usr/bin/env bash
set -euo pipefail

if [[ "${1:-}" == --help ]]; then
  printf '%s\n' 'Usage: scripts/sdk-children.sh' \
    'Runs all nine PHP/Python/Rust child directions for completion, typed failure and cold recovery.' \
    'Runs cooperative cancellation in all nine PHP/Python/Rust child directions.' \
    'Checks direct TRY_CANCEL and ABANDON and each normal parent-close policy.' \
    'Requires original cooperative requester attribution despite forged metadata, duplicates and cold cleanup recovery.' \
    'Also executes all three cancellation clients with operator credentials, rejecting worker and missing credentials.' \
    'Checks actual published Waterline browser cascades for every cancellation direction and access mode.' \
    'Requires Docker Compose, Node 24, npm ci, npx playwright install --with-deps chromium,' \
    'and exact assignments from scripts/resolve-current-artifacts.sh.' \
    'SDK_CHILDREN_COMPOSE_PROJECT_NAME selects an isolated project. All project resources are removed on exit.'
  exit 0
fi
[[ $# == 0 ]] || exit 2
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
"$repo_root/scripts/prepare-apt-build-source.sh"
export COMPOSE_PROJECT_NAME="${SDK_CHILDREN_COMPOSE_PROJECT_NAME:-sample-app-sdk-children-$(date -u +%Y%m%d%H%M%S)}"
[[ "$COMPOSE_PROJECT_NAME" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || exit 2
export DURABLE_WORKFLOW_CHILD_ID="$COMPOSE_PROJECT_NAME"
export CHILD_UID="$(id -u)" CHILD_GID="$(id -g)"
export CHILD_AUTH_DRIVER=token
unset CHILD_BATCH_MODE CHILD_OBSERVER_TOKEN DURABLE_WORKFLOW_CANCELLATION_RESPONSES
export CHILD_PROOF_DIR="$(mktemp -d "${TMPDIR:-/tmp}/sdk-children.XXXXXX")"
compose=(docker compose --project-directory "$repo_root/polyglot" \
  -f "$repo_root/polyglot/docker-compose.yml" -f "$repo_root/polyglot/docker-compose.children.yml")
workers=(php-same-workflow-worker python-workflow-worker rust-workflow-worker)
if [[ -n "$(docker ps -aq --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME")" ]]; then
  rmdir "$CHILD_PROOF_DIR"
  printf 'Choose a new isolated project. %s already has containers.\n' "$COMPOSE_PROJECT_NAME" >&2
  exit 2
fi

cleanup() {
  local code=$?
  if [[ "$code" != 0 ]]; then "${compose[@]}" logs --no-color --timestamps || true; fi
  if [[ -n "${SDK_CHILDREN_RESULT_DIR:-}" ]]; then
    mkdir -p "$SDK_CHILDREN_RESULT_DIR"
    cp -R "$CHILD_PROOF_DIR/." "$SDK_CHILDREN_RESULT_DIR/"
  fi
  "${compose[@]}" down --volumes --remove-orphans || return 1
  local suffix image
  for suffix in php-sdk-worker python-workflow-worker rust-workflow-worker smoke; do
    image="${COMPOSE_PROJECT_NAME}-${suffix}:latest"
    if docker image inspect "$image" >/dev/null 2>&1; then docker image rm --no-prune "$image" || return 1; fi
  done
  find "$CHILD_PROOF_DIR" -xdev -depth -delete
  return "$code"
}
trap cleanup EXIT

printf 'SDK children start: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
printf 'Disposable proof directory: %s\n' "$CHILD_PROOF_DIR"
printf 'Runner commit: %s\n' "$(git -C "$repo_root" rev-parse HEAD)"
for name in DURABLE_SERVER_IMAGE DURABLE_WORKFLOW_PHP_SDK_VERSION DURABLE_WORKFLOW_PYTHON_SDK_VERSION \
  DURABLE_WORKFLOW_RUST_SDK_VERSION DURABLE_WORKFLOW_CLI_VERSION DURABLE_WORKFLOW_WORKFLOW_VERSION DURABLE_WORKFLOW_WATERLINE_VERSION; do
  printf '%s=%s\n' "$name" "${!name:?resolve exact published artifacts first}"
done
(cd "$repo_root" && node --input-type=module -e 'await import("playwright")')
"${compose[@]}" build smoke "${workers[@]}"
"${compose[@]}" run --rm --no-deps --user "$CHILD_UID:$CHILD_GID" smoke \
  python -m unittest discover -s /app/scripts -p test_cooperative_principals.py
"${compose[@]}" run --rm --no-deps --user "$CHILD_UID:$CHILD_GID" smoke \
  python -m unittest discover -s /app/scripts -p test_principal_gateway.py
"${compose[@]}" run --rm --no-deps --user "$CHILD_UID:$CHILD_GID" smoke \
  python -m unittest discover -s /app/scripts -p test_cancellation_client.py
"${compose[@]}" pull --policy always server cancellation-waterline
"${compose[@]}" up -d --wait --wait-timeout 180 --no-build server "${workers[@]}"
"${compose[@]}" up -d --wait --no-build principal-gateway
docker image inspect "$DURABLE_SERVER_IMAGE" --format '{{json .RepoDigests}}'

observer() {
  "${compose[@]}" run --rm --no-deps --user "$CHILD_UID:$CHILD_GID" \
    -e DURABLE_WORKFLOW_CHILD_ID -e DURABLE_WORKFLOW_CHILD_RUNS \
    -e DURABLE_WORKFLOW_CANCELLATION_RESPONSES -e DURABLE_WORKFLOW_CANCELLATION_PHASE \
    -e "DURABLE_WORKFLOW_CANCELLATION_MODE=${CHILD_BATCH_MODE:-legacy}" \
    -e "DURABLE_WORKFLOW_AUTH_TOKEN=${CHILD_OBSERVER_TOKEN-test-token}" \
    -e "CHILD_PROOF_DIR=/proof${CHILD_BATCH_MODE:+/$CHILD_BATCH_MODE}" \
    smoke python /app/scripts/sdk_children.py "$@"
}

callers() {
  local phase="$1" token="$2" caller service code=0
  local proof="$CHILD_PROOF_DIR/$CHILD_BATCH_MODE"
  local -a jobs=()
  export DURABLE_WORKFLOW_CANCELLATION_PHASE="$phase"
  export DURABLE_WORKFLOW_CANCELLATION_RUNS
  DURABLE_WORKFLOW_CANCELLATION_RUNS="$(printf '%s\n' "$DURABLE_WORKFLOW_CHILD_RUNS" | jq -s .)"
  for caller in php python rust; do
    local -a command=()
    case "$caller" in
      php) service=php-same-workflow-worker; command=(php /app/cancellation_client.php) ;;
      python) service=smoke; command=(python /app/scripts/cancellation_client.py) ;;
      rust) service=rust-workflow-worker ;;
    esac
    "${compose[@]}" run --rm --no-deps --user "$CHILD_UID:$CHILD_GID" \
      -e DURABLE_WORKFLOW_CANCELLATION_RUNS -e DURABLE_WORKFLOW_CANCELLATION_PHASE \
      -e DURABLE_WORKFLOW_SERVER_URL=http://principal-gateway:8083 \
      -e "DURABLE_WORKFLOW_AUTH_TOKEN=$token" -e DURABLE_WORKFLOW_CONTROL_TOKEN= -e DURABLE_WORKFLOW_WORKER_TOKEN= \
      -e POLYGLOT_RUST_MODE=cancellation-client "$service" "${command[@]}" \
      > "$proof/$phase-$caller.jsonl" &
    jobs+=("$!")
  done
  for job in "${jobs[@]}"; do wait "$job" || code=1; done
  [[ "$code" == 0 ]] || return "$code"
  export DURABLE_WORKFLOW_CANCELLATION_RESPONSES
  DURABLE_WORKFLOW_CANCELLATION_RESPONSES="$(cat "$proof/$phase-php.jsonl" "$proof/$phase-python.jsonl" "$proof/$phase-rust.jsonl")"
}

inspect_worker() {
  docker inspect "$1" | jq '.[0] | {Id,State:{Pid:.State.Pid,StartedAt:.State.StartedAt,FinishedAt:.State.FinishedAt,ExitCode:.State.ExitCode,OOMKilled:.State.OOMKilled,Running:.State.Running}}'
}

observer matrix
observer failure
if ! DURABLE_WORKFLOW_CHILD_RUNS="$(observer park)"; then
  printf '%s\n' "$DURABLE_WORKFLOW_CHILD_RUNS" >&2
  exit 1
fi
export DURABLE_WORKFLOW_CHILD_RUNS
printf '%s\n' "$DURABLE_WORKFLOW_CHILD_RUNS"
recovery_proof="$CHILD_PROOF_DIR/recovery"
mkdir "$recovery_proof"
declare -A original_child_workers
for worker in "${workers[@]}"; do
  original_child_workers[$worker]="$("${compose[@]}" ps -q "$worker")"
  inspect_worker "${original_child_workers[$worker]}" > "$recovery_proof/$worker-before.json"
  jq -e '.State.Running == true and .State.Pid > 0' "$recovery_proof/$worker-before.json" >/dev/null
done
"${compose[@]}" kill --signal SIGKILL "${workers[@]}"
for worker in "${workers[@]}"; do
  inspect_worker "${original_child_workers[$worker]}" > "$recovery_proof/$worker-killed.json"
  jq -e '.State.ExitCode == 137 and .State.OOMKilled == false and .State.Running == false' \
    "$recovery_proof/$worker-killed.json" >/dev/null
done
if ! DURABLE_WORKFLOW_CHILD_RUNS="$(observer release)"; then
  printf '%s\n' "$DURABLE_WORKFLOW_CHILD_RUNS" >&2
  exit 1
fi
printf '%s\n' "$DURABLE_WORKFLOW_CHILD_RUNS"
"${compose[@]}" up -d --wait --no-build --no-deps --force-recreate "${workers[@]}"
for worker in "${workers[@]}"; do
  inspect_worker "$("${compose[@]}" ps -q "$worker")" > "$recovery_proof/$worker-replacement.json"
  jq -e --arg old "${original_child_workers[$worker]}" '.Id != $old and .State.Running == true and .State.Pid > 0' \
    "$recovery_proof/$worker-replacement.json" >/dev/null
done
observer recovery
export POLYGLOT_TIMER_COOPERATIVE=1
"${compose[@]}" up -d --wait --no-build --force-recreate "${workers[@]}"
observer child_lifecycle_policies
for phase in cancellation_start cancellation_request cancellation_park; do
  if ! DURABLE_WORKFLOW_CHILD_RUNS="$(observer "$phase")"; then
    printf '%s\n' "$DURABLE_WORKFLOW_CHILD_RUNS" >&2
    exit 1
  fi
  printf '%s\n' "$DURABLE_WORKFLOW_CHILD_RUNS"
done
declare -A original_cancel_workers
recover_cancellation() {
  local proof="$CHILD_PROOF_DIR${CHILD_BATCH_MODE:+/$CHILD_BATCH_MODE}"
  for worker in "${workers[@]}"; do
    original_cancel_workers[$worker]="$("${compose[@]}" ps -q "$worker")"
    inspect_worker "${original_cancel_workers[$worker]}" > "$proof/$worker-before.json"
    jq -e '.State.Running == true and .State.Pid > 0' "$proof/$worker-before.json" >/dev/null
  done
  "${compose[@]}" kill --signal SIGKILL "${workers[@]}"
  for worker in "${workers[@]}"; do
    inspect_worker "${original_cancel_workers[$worker]}" > "$proof/$worker-killed.json"
    jq -e '.State.ExitCode == 137 and .State.OOMKilled == false and .State.Running == false' \
      "$proof/$worker-killed.json" >/dev/null
  done
  if [[ -n "${CHILD_BATCH_MODE:-}" ]]; then
    # A different SDK and, in token mode, the legacy administrator retry the request.
    callers duplicate "${CHILD_OBSERVER_TOKEN-test-token}"
  fi
  observer cancellation_duplicate
  "${compose[@]}" up -d --wait --no-build --force-recreate "${workers[@]}"
  for worker in "${workers[@]}"; do
    inspect_worker "$("${compose[@]}" ps -q "$worker")" > "$proof/$worker-replacement.json"
    jq -e --arg old "${original_cancel_workers[$worker]}" '.Id != $old and .State.Running == true and .State.Pid > 0' \
      "$proof/$worker-replacement.json" >/dev/null
  done
  observer cancellation_verify
  # Capture only after convergence, so browser time cannot mask the original deadline.
  "${compose[@]}" up -d --wait --no-build --force-recreate cancellation-waterline
  local waterline_port
  waterline_port="$("${compose[@]}" port cancellation-waterline 8080)"
  docker image inspect "durableworkflow/waterline:$DURABLE_WORKFLOW_WATERLINE_VERSION" \
    --format '{{json .}}' | jq '{Id,RepoDigests,Labels:.Config.Labels}' > "$proof/waterline-image.json"
  CHILD_PROOF_DIR="$proof" DURABLE_WORKFLOW_CANCELLATION_MODE="${CHILD_BATCH_MODE:-legacy}" \
    DURABLE_WORKFLOW_WATERLINE_URL="http://$waterline_port/waterline" \
    node "$repo_root/scripts/ci/cancellation-cascade-browser.mjs"
}
recover_cancellation

observer cancellation_credentials
# Native Server 3.x refuses DW_AUTH_DRIVER=none in release images, so the
# PHP-era anonymous batch cannot run against the published native Server.
for CHILD_BATCH_MODE in runtime; do
  export CHILD_BATCH_MODE
  mkdir "$CHILD_PROOF_DIR/$CHILD_BATCH_MODE"
  export DURABLE_WORKFLOW_CHILD_ID="$COMPOSE_PROJECT_NAME-$CHILD_BATCH_MODE"
  unset DURABLE_WORKFLOW_CANCELLATION_RESPONSES
  if [[ "$CHILD_BATCH_MODE" == anonymous ]]; then
    "${compose[@]}" stop "${workers[@]}"
    export CHILD_AUTH_DRIVER=none CHILD_OBSERVER_TOKEN=""
    "${compose[@]}" up -d --wait --no-build --force-recreate server
    "${compose[@]}" up -d --wait --no-build --force-recreate "${workers[@]}"
  fi
  DURABLE_WORKFLOW_CHILD_RUNS="$(observer cancellation_start)"
  if [[ "$CHILD_BATCH_MODE" == runtime ]]; then
    for phase in deny-worker deny-anonymous; do
      token=dwr_fixture_cancellation_worker_0123456789
      [[ "$phase" != deny-anonymous ]] || token=""
      callers "$phase" "$token"
      observer cancellation_denied
    done
    token=dwr_fixture_cancellation_operator_0123456789
  else
    token=""
  fi
  callers request "$token"
  DURABLE_WORKFLOW_CHILD_RUNS="$(observer cancellation_request)"
  DURABLE_WORKFLOW_CHILD_RUNS="$(observer cancellation_park)"
  recover_cancellation
done
printf 'SDK children pass: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
