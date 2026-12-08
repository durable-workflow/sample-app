#!/usr/bin/env bash
set -euo pipefail

if [[ "${1:-}" == --help ]]; then
  printf '%s\n' 'Usage: scripts/sdk-activity-recovery.sh [--external-effects | --go-preview] [--result-dir DIR]' \
    'Runs retry, activity-worker SIGKILL, total deadline expiry, retry exhaustion and application progress heartbeats in all nine PHP/Python/Rust SDK directions.' \
    'Requires Docker Compose and exact assignments from scripts/resolve-current-artifacts.sh.' \
    '--external-effects runs all nine directions through a separate idempotent downstream service and actual activity worker SIGKILL.' \
    '--go-preview runs retry, worker loss, total deadline and retry exhaustion in both directions between Go and PHP, Python, and Rust.' \
    'SDK_ACTIVITY_RECOVERY_COMPOSE_PROJECT_NAME selects an isolated project. All task resources are removed.'
  exit 0
fi
result_dir=""
external_effects=false
go_preview=false
case "${1:-}" in
  --external-effects) external_effects=true; shift ;;
  --go-preview) go_preview=true; shift ;;
  ""|--result-dir) ;;
  *) printf 'Unknown activity recovery option: %s\n' "$1" >&2; exit 2 ;;
esac
if [[ "${1:-}" == --result-dir && $# == 2 ]]; then result_dir="$2"; elif [[ $# != 0 ]]; then exit 2; fi
if [[ -z "$result_dir" ]]; then result_dir="$(mktemp -d "${TMPDIR:-/tmp}/dw-sdk-activity-recovery.XXXXXX")"; fi
mkdir -p "$result_dir/proof" "$result_dir/logs"
result_dir="$(cd "$result_dir" && pwd)"
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
"$repo_root/scripts/prepare-apt-build-source.sh"
export COMPOSE_PROJECT_NAME="${SDK_ACTIVITY_RECOVERY_COMPOSE_PROJECT_NAME:-sample-app-activity-recovery-$(date -u +%Y%m%d%H%M%S)}"
[[ "$COMPOSE_PROJECT_NAME" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || exit 2
export ACTIVITY_RECOVERY_PROOF_DIR="$result_dir/proof"
export ACTIVITY_RECOVERY_UID="$(id -u)" ACTIVITY_RECOVERY_GID="$(id -g)"
export ACTIVITY_RECOVERY_COOPERATIVE_CANCELLATION=0
export ACTIVITY_RECOVERY_SUITE=activity-recovery
directions=(php:php php:python php:rust python:php python:python python:rust rust:php rust:python rust:rust)
scenarios=(retry worker-loss total-deadline retry-exhaustion progress-heartbeat)
if $external_effects; then
  export ACTIVITY_RECOVERY_SUITE=external-effects
  scenarios=(external-effects)
elif $go_preview; then
  export ACTIVITY_RECOVERY_SUITE=go-preview
  export DURABLE_WORKFLOW_GO_SDK_VERSION
  DURABLE_WORKFLOW_GO_SDK_VERSION=$(awk '$1 == "require" && $2 == "go.durable-workflow.com/sdk" { print $3 }' \
    "$repo_root/playground/templates/go/go.mod")
  if [[ ! "$DURABLE_WORKFLOW_GO_SDK_VERSION" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    printf 'Missing released Go SDK pin in the Sample App playground module.\n' >&2
    exit 2
  fi
  directions=(go:php php:go go:python python:go go:rust rust:go)
  scenarios=(retry worker-loss total-deadline retry-exhaustion)
fi
compose=(docker compose --project-directory "$repo_root/polyglot" -f "$repo_root/polyglot/docker-compose.yml" \
  -f "$repo_root/polyglot/docker-compose.activity-recovery.yml")
if $external_effects; then compose+=(--profile external-effects); fi
workers=(recovery-workflow-php recovery-workflow-python recovery-workflow-rust \
  recovery-activity-php recovery-activity-python recovery-activity-rust)
build_services=(smoke php-same-workflow-worker rust-workflow-worker)
images=(php-sdk-worker rust-workflow-worker smoke)
if $go_preview; then
  compose+=(--profile go-preview)
  workers+=(recovery-workflow-go recovery-activity-go)
  build_services+=(recovery-workflow-go)
  images+=(go-recovery-worker)
fi
if [[ -n "$(docker ps -aq --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME")" ]]; then
  printf 'Choose a new isolated project. %s already has containers.\n' "$COMPOSE_PROJECT_NAME" >&2
  exit 2
fi
cleanup() {
  local code=$? service image
  for service in server "${workers[@]}"; do
    "${compose[@]}" logs --no-color --timestamps "$service" > "$result_dir/logs/$service.log" 2>&1 || true
  done
  if $external_effects; then "${compose[@]}" logs --no-color --timestamps recovery-effects > "$result_dir/logs/recovery-effects.log" 2>&1 || true; fi
  "${compose[@]}" down --volumes --remove-orphans || return 1
  for service in "${images[@]}"; do
    image="${COMPOSE_PROJECT_NAME}-${service}:latest"
    if docker image inspect "$image" >/dev/null 2>&1; then docker image rm --no-prune "$image" || return 1; fi
  done
  rm -f "$result_dir"/proof/*.release "$result_dir"/proof/*.first-release "$result_dir"/proof/*.progress-ready "$result_dir"/proof/*.pending
  printf 'SDK activity cleanup complete: %s\n' "$result_dir"
  return "$code"
}
trap cleanup EXIT
printf 'SDK activity recovery start: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
for name in DURABLE_SERVER_IMAGE DURABLE_SERVER_VERSION DURABLE_WORKFLOW_PHP_SDK_VERSION DURABLE_WORKFLOW_PYTHON_SDK_VERSION \
  DURABLE_WORKFLOW_RUST_SDK_VERSION DURABLE_WORKFLOW_CLI_VERSION DURABLE_WORKFLOW_WORKFLOW_VERSION DURABLE_WORKFLOW_WATERLINE_VERSION; do
  printf '%s=%s\n' "$name" "${!name:?resolve exact published artifacts first}"
done
"${compose[@]}" build "${build_services[@]}"
"${compose[@]}" run --rm --no-deps --user "$ACTIVITY_RECOVERY_UID:$ACTIVITY_RECOVERY_GID" -T smoke \
  python -m unittest discover -s /app/scripts -p test_sdk_activity_recovery.py
"${compose[@]}" pull --policy always server
"${compose[@]}" up -d --wait --wait-timeout 180 --no-build server "${workers[@]}"
if $external_effects; then "${compose[@]}" up -d --wait --no-build recovery-effects; fi
docker image inspect "$DURABLE_SERVER_IMAGE" > "$result_dir/server-image.json"
consumer_images=()
for service in "${images[@]}"; do
  consumer_images+=("${COMPOSE_PROJECT_NAME}-${service}:latest")
done
docker image inspect "${consumer_images[@]}" > "$result_dir/consumer-images.json"
# Native images carry their release tag; they embed no Workflow package.
# Releases through 3.0.2 were tagged native-X.Y.Z; later ones use plain X.Y.Z
# (durable-workflow/server#972).
server_release_tag="$(docker image inspect "$DURABLE_SERVER_IMAGE" --format '{{index .Config.Labels "dev.durable-workflow.release.tag"}}')"
if [[ "$server_release_tag" != "$DURABLE_SERVER_VERSION" && "$server_release_tag" != "native-$DURABLE_SERVER_VERSION" ]]; then
  printf 'Server image release tag %s does not match the qualified Server %s.\n' \
    "${server_release_tag:-<missing>}" "$DURABLE_SERVER_VERSION" >&2
  exit 1
fi

observer() {
  "${compose[@]}" run --rm --no-deps --user "$ACTIVITY_RECOVERY_UID:$ACTIVITY_RECOVERY_GID" -T \
    -e ACTIVITY_RECOVERY_CASE -e ACTIVITY_RECOVERY_WORKFLOW -e ACTIVITY_RECOVERY_ACTIVITY \
    -e ACTIVITY_RECOVERY_SCENARIO -e ACTIVITY_RECOVERY_RUNNER_COMMIT \
    -e ACTIVITY_RECOVERY_SUITE -e ACTIVITY_EFFECTS_URL=http://recovery-effects:8080 \
    -e DURABLE_WORKFLOW_GO_SDK_VERSION \
    smoke python /app/scripts/sdk_activity_recovery.py "$@"
}
snapshot() {
  docker inspect "$1" | jq '.[0] | {Id,State:{Pid:.State.Pid,StartedAt:.State.StartedAt,FinishedAt:.State.FinishedAt,ExitCode:.State.ExitCode,OOMKilled:.State.OOMKilled,Running:.State.Running}}'
}
for direction in "${directions[@]}"; do
  export ACTIVITY_RECOVERY_WORKFLOW="${direction%%:*}" ACTIVITY_RECOVERY_ACTIVITY="${direction##*:}"
  for scenario in "${scenarios[@]}"; do
    export ACTIVITY_RECOVERY_SCENARIO="$scenario"
    export ACTIVITY_RECOVERY_CASE="$COMPOSE_PROJECT_NAME-$scenario-${direction/:/-}"
    activity_service="recovery-activity-$ACTIVITY_RECOVERY_ACTIVITY"
    if [[ "$scenario" == progress-heartbeat ]]; then
      export ACTIVITY_RECOVERY_COOPERATIVE_CANCELLATION=1
      "${compose[@]}" up -d --wait --no-build --force-recreate "$activity_service"
    elif [[ "$ACTIVITY_RECOVERY_COOPERATIVE_CANCELLATION" == 1 ]]; then
      export ACTIVITY_RECOVERY_COOPERATIVE_CANCELLATION=0
      "${compose[@]}" up -d --wait --no-build --force-recreate "$activity_service"
    fi
    observer start
    observer first
    if [[ "$scenario" == progress-heartbeat ]]; then
      activity_service="recovery-activity-$ACTIVITY_RECOVERY_ACTIVITY"
      snapshot "$("${compose[@]}" ps -q "$activity_service")" > "$result_dir/proof/$ACTIVITY_RECOVERY_CASE.progress-container-before.json"
      observer release-first
      observer progress
    fi
    if [[ "$scenario" != worker-loss && "$scenario" != external-effects && "$scenario" != progress-heartbeat ]]; then
      observer release-first
    elif [[ "$scenario" == worker-loss || "$scenario" == external-effects ]]; then
      activity_service="recovery-activity-$ACTIVITY_RECOVERY_ACTIVITY"
      old_container="$("${compose[@]}" ps -q "$activity_service")"
      snapshot "$old_container" > "$result_dir/proof/$ACTIVITY_RECOVERY_CASE.container-before.json"
      "${compose[@]}" kill --signal SIGKILL "$activity_service"
      snapshot "$old_container" > "$result_dir/proof/$ACTIVITY_RECOVERY_CASE.container-killed.json"
      jq -e '.State.ExitCode == 137 and .State.OOMKilled == false and .State.Running == false' \
        "$result_dir/proof/$ACTIVITY_RECOVERY_CASE.container-killed.json"
      "${compose[@]}" up -d --wait --no-build --force-recreate "$activity_service"
      new_container="$("${compose[@]}" ps -q "$activity_service")"
      [[ "$old_container" != "$new_container" ]]
      snapshot "$new_container" > "$result_dir/proof/$ACTIVITY_RECOVERY_CASE.container-replacement.json"
    fi
    observer second
    if [[ "$scenario" == progress-heartbeat ]]; then
      snapshot "$("${compose[@]}" ps -q "$activity_service")" > "$result_dir/proof/$ACTIVITY_RECOVERY_CASE.progress-container-after.json"
    fi
    if ! $go_preview; then
      ACTIVITY_RECOVERY_CLAIM="$(jq -c .claim "$result_dir/proof/$ACTIVITY_RECOVERY_CASE.first.json")"
      export ACTIVITY_RECOVERY_CLAIM
      "${compose[@]}" run --rm --no-deps --user "$ACTIVITY_RECOVERY_UID:$ACTIVITY_RECOVERY_GID" -T \
        -e ACTIVITY_RECOVERY_MODE=stale -e ACTIVITY_RECOVERY_CLAIM recovery-workflow-rust \
        > "$result_dir/proof/$ACTIVITY_RECOVERY_CASE.stale.json"
      observer stale
      if [[ "$scenario" == progress-heartbeat ]]; then
        "${compose[@]}" run --rm --no-deps --user "$ACTIVITY_RECOVERY_UID:$ACTIVITY_RECOVERY_GID" -T \
          -e ACTIVITY_RECOVERY_MODE=stale-heartbeat -e ACTIVITY_RECOVERY_CLAIM recovery-workflow-rust \
          > "$result_dir/proof/$ACTIVITY_RECOVERY_CASE.late-heartbeat.json"
        observer late-heartbeat
      fi
    fi
    if [[ "$scenario" == total-deadline || "$scenario" == retry-exhaustion ]]; then
      if [[ "$scenario" == retry-exhaustion ]]; then observer release; fi
      observer terminal
      if ! $go_preview; then
        ACTIVITY_RECOVERY_CLAIM="$(jq -c .claim "$result_dir/proof/$ACTIVITY_RECOVERY_CASE.second.json")"
        export ACTIVITY_RECOVERY_CLAIM
        "${compose[@]}" run --rm --no-deps --user "$ACTIVITY_RECOVERY_UID:$ACTIVITY_RECOVERY_GID" -T \
          -e ACTIVITY_RECOVERY_MODE=stale -e ACTIVITY_RECOVERY_CLAIM recovery-workflow-rust \
          > "$result_dir/proof/$ACTIVITY_RECOVERY_CASE.terminal-stale.json"
        observer terminal-stale
      fi
      observer release
    else
      observer release
      observer verify
    fi
  done
done
observer summary
printf 'SDK activity recovery pass: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
