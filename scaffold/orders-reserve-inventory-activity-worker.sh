#!/usr/bin/env bash
# Runs the activity orders.reserve_inventory. Edit handle(), then start this script.
#
#   dw server:start-dev      # in another terminal, for a local Server
#   ./orders-reserve-inventory-activity-worker.sh
#
# Needs Durable Workflow Server 3.77.1 or later, bash, curl, and jq 1.7 or later.
# Set DURABLE_WORKFLOW_SERVER_URL, DURABLE_WORKFLOW_AUTH_TOKEN and
# DURABLE_WORKFLOW_NAMESPACE to connect to a Server other than the local one.
# That Server needs these settings, which are off by default:
#
#   DW_AVRO_JSON_ACTIVITY_ARGUMENTS_ENABLED=true
#   DW_AVRO_JSON_ACTIVITY_WORKER_INPUT_ENABLED=true
#   DW_AVRO_JSON_STRICT_ACTIVITY_WORKERS_ENABLED=true
#
# Retries: an activity is tried until it succeeds, also when this worker is killed
# halfway. So handle() can run twice: make it safe to repeat. The workflow can
# limit the attempts, and handle() can give up.
#
# Start more copies to run more activities at once. Each copy runs one.
set -uo pipefail

TYPE='orders.reserve_inventory'
QUEUE='orders-scaffold'

# $1 is a JSON array with the activity's arguments. Print the result as JSON.
# When a command here fails, stderr becomes the message and the activity is tried
# again. When that can't help, as with a declined card, give up:
#
#   give_up "The card was declined."
handle() {
  # A real worker would call the inventory service here. Repeating it for the
  # same order gives the same reservation, so another attempt is safe.
  jq -c '"res-" + .[0].order_id' <<<"$1"
}

# --- Nothing to edit below ---------------------------------------------------

# shellcheck source=avro_json.sh
. "$(dirname "$0")/avro_json.sh"

# Fails the activity for good. Ends handle().
give_up() {
  touch "$files/gave_up"
  printf '%s\n' "$1" >&2
  exit 1
}

do_task() {
  local path fence arguments files running result code message
  path=/worker/activity-tasks/$(jq -r .task_id <<<"$task")
  fence=$(jq -c --arg token "$token" '{activity_attempt_id, lease_owner, registration_token: $token}' <<<"$task")

  if has_binary <<<"$task"; then
    persist POST "$path/release" <<<"$fence"
    die "The Server sent binary Avro. The task is back in its queue."
  fi
  arguments=$(jq -c "$AVRO_JSON"'.arguments | open_envelope // []' <<<"$task") || {
    persist POST "$path/release" <<<"$fence"
    die "Can't read the arguments. The task is back in its queue."
  }

  # Before the attempt counts, because Ctrl+C stops mktemp as well.
  files=$(mktemp -d) || { persist POST "$path/release" <<<"$fence"; return; }

  # The attempt counts from here on. Never run handle() without this answer.
  persist POST "$path/admit" <<<"$fence"
  [ "$status" = 200 ] || { log "Not started: $(problem)"; rm -rf "$files"; return; }
  log "Started $(jq -r '"\(.activity_attempt_id), attempt \(.attempt_number)"' <<<"$answer")."

  # Ctrl+C stops the worker after the activity, not the activity.
  (set -e; trap '' INT TERM; handle "$arguments") >"$files/result" 2>"$files/errors" &
  running=$!
  keep_lease "$running" "$path" "$fence" "$(jq -r '.deadlines.heartbeat // empty' <<<"$answer")"
  wait "$running"
  code=$?
  message=$(tail -c 2000 "$files/errors")
  [ -z "$message" ] || log "$message"
  if [ "$code" -ne 0 ]; then
    fail "$path" "$fence" "${message:-handle() exited with status $code.}" "$([ -e "$files/gave_up" ] && echo true || echo false)"
  elif ! result=$(jq -cse "$AVRO_JSON"'if length == 1 then {result: .[0] | envelope} else error end' "$files/result" 2>/dev/null); then
    fail "$path" "$fence" "handle() must print one JSON value."
  else
    persist POST "$path/complete" < <(jq -c --argjson fence "$fence" '$fence + .' <<<"$result")
    case $status in
      200) log "Completed." ;;
      400 | 413 | 422) fail "$path" "$fence" "The Server refused the result: $(problem)" ;;
      *) log "The result wasn't recorded: $(problem)" ;;
    esac
  fi
  rm -rf "$files"
}

fail() {
  log "Failed: $3"
  persist POST "$1/fail" < <(jq -nc --argjson fence "$2" --arg message "$3" --argjson gave_up "${4:-false}" \
    '$fence + {failure: {message: $message, non_retryable: $gave_up}}')
  [ "$status" = 200 ] || log "The failure wasn't recorded: $(problem)"
}

# Keeps this worker's claim on the activity until process $1, handle(), ends.
# A killed worker stops claiming it, so the Server can give it to another one.
keep_lease() {
  local next=$((SECONDS + 5))
  while kill -0 "$1" 2>/dev/null; do
    sleep 0.1
    [ "$SECONDS" -ge "$next" ] || continue
    heartbeat
    call POST "$2/renew-lease" <<<"$3"
    # Heartbeats go into the workflow's history, so send them only when the
    # workflow set a heartbeat timeout.
    [ -z "$4" ] || call POST "$2/heartbeat" <<<"$3"
    [ "$status" = 200 ] || log "The activity's lease wasn't renewed: $(problem)"
    next=$((SECONDS + 5))
  done
}

work activity "$TYPE" "$QUEUE"
