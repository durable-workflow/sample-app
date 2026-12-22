#!/usr/bin/env bash
# Runs the workflow orders.small_order. Edit handle(), then start this script.
#
#   dw server:start-dev      # in another terminal, for a local Server
#   ./orders-small-order-workflow-worker.sh
#
# Needs Durable Workflow Server 3.74.0 or later, bash, curl, and jq 1.7 or later.
# Set DURABLE_WORKFLOW_SERVER_URL, DURABLE_WORKFLOW_AUTH_TOKEN and
# DURABLE_WORKFLOW_NAMESPACE to connect to a Server other than the local one.
# That Server needs its Avro JSON settings on. This script names any it misses.
#
# This worker doesn't replay workflow code as an SDK does. Each time an activity
# finishes, it calls handle() with the results so far, and handle() names the
# next step. That suits a fixed series of activities. For signals, timers,
# parallel steps, child workflows or versioned changes, use an SDK.
set -uo pipefail

TYPE='orders.small_order'
QUEUE='orders-scaffold'

# $1 is {"arguments": [...], "results": [...]}: the workflow's arguments and the
# results of its finished activities, oldest first. Print the next step as JSON:
#
#   {"activity": "name", "arguments": [...]}   run an activity
#   {"complete": value}                        finish with this result
#   {"fail": "message"}                        fail the workflow
#
# An activity gets ONE attempt unless its step allows more, for example with
#   "retry_policy": {"max_attempts": 3, "backoff_seconds": [1, 10]}
# Don't allow more for work that must not happen twice, such as a payment.
# When an activity fails for good, the workflow fails with its message.
#
# Decide only from $1, and finish within seconds. Leave the real work, such as
# HTTP requests, to activities. handle() can run again for the same step.
handle() {
  jq -c '
    .arguments[0] as $order | .results as [$reservation_id, $payment_id]
    | if $order.amount_cents >= 10000 then
        # A person has to approve these, and this worker cannot wait for a signal.
        {fail: "An order of $100 or more needs approval. Use one of the apps in apps/."}
      elif $reservation_id == null then
        {activity: "orders.reserve_inventory", arguments: [$order],
         retry_policy: {max_attempts: 3, backoff_seconds: [1, 5]}}
      elif $payment_id == null then
        {activity: "orders.charge_payment", arguments: [$order]}
      else
        {complete: {order_id: $order.order_id, stage: "completed",
                    reservation_id: $reservation_id, payment_id: $payment_id, app: "scaffold"}}
      end' <<<"$1"
}

# --- Nothing to edit below ---------------------------------------------------

# shellcheck source=avro_json.sh
. "$(dirname "$0")/avro_json.sh"

do_task() {
  local path fence events state step commands
  path=/worker/workflow-tasks/$(jq -r .task_id <<<"$task")
  fence=$(jq -c --arg token "$token" '{lease_owner, workflow_task_attempt, registration_token: $token}' <<<"$task")
  events=$(history) || { retry_task "Can't read the workflow's history: $(problem)"; return; }

  state=$(jq -cs --slurpfile task <(printf '%s' "$task") "$AVRO_JSON"'
    def named($types): map(select(.event_type | IN($types[])));
    (named(["ActivityFailed", "ActivityTimedOut", "ActivityCancelled"])) as $failed
    | named(["ActivityCompleted"]) as $completed
    | {waiting: ((named(["ActivityScheduled"]) | length) > ($completed + $failed | length)),
       failed: ($failed[0] | if . then .payload.message // .payload.exception.message // .event_type else null end),
       arguments: ($task[0].arguments | open_envelope // []),
       results: ($completed | map(.payload.result | open_envelope))}' <<<"$events") ||
    { retry_task "Can't read the workflow's history."; return; }

  if jq -e .waiting <<<"$state" >/dev/null; then
    # Something else woke the workflow while its activity runs, such as a signal.
    persist POST "$path/fail" < <(jq -nc --argjson fence "$fence" '$fence + {failure:
      {type: "WorkflowTaskWaitingForHistory", message: "Waiting for the activity to finish."}}')
    [ "$status" = 200 ] || log "Not recorded: $(problem)"
    return
  elif jq -e .failed <<<"$state" >/dev/null; then
    step=$(jq -c '{fail: .failed}' <<<"$state")
  else
    step=$(set -e; trap '' INT TERM; handle "$(jq -c '{arguments, results}' <<<"$state")") ||
      { retry_task "handle() failed with status $?."; return; }
  fi

  commands=$(jq -cse "$AVRO_JSON"'
    if length != 1 then error("handle() must print one JSON value") else .[0] end
    | if has("activity") then {type: "schedule_activity", activity_type: .activity,
          arguments: (.arguments // [] | envelope)} + del(.activity, .arguments)
      elif has("complete") then {type: "complete_workflow", result: (.complete | envelope)}
      elif has("fail") then {type: "fail_workflow", message: .fail}
      else error("handle() must name an activity, complete or fail") end
    | {commands: [.]}' <<<"$step") || { retry_task "handle() must print an activity, complete or fail step."; return; }

  persist POST "$path/complete" < <(jq -c --argjson fence "$fence" '$fence + .' <<<"$commands")
  case $status in
    200) log "$(jq -r .workflow_id <<<"$task"): $(jq -r '.commands[0] | "\(.type) \(.activity_type // "")"' <<<"$commands")" ;;
    400 | 413 | 422) retry_task "The Server refused the step: $(problem)" ;;
    *) log "The step wasn't recorded: $(problem)" ;;
  esac
}

# Prints the events that decide the next step, one per line, from every page.
history() {
  local page=$task cursor path
  path=/worker/workflow-tasks/$(jq -r .task_id <<<"$task")/history
  while :; do
    if has_binary <<<"$page"; then log "The Server sent binary Avro."; return 1; fi
    jq -c '.history_events[] | select(.event_type | IN("ActivityScheduled", "ActivityCompleted",
      "ActivityFailed", "ActivityTimedOut", "ActivityCancelled"))' <<<"$page" || return 1
    cursor=$(jq -r '.next_history_page_token // empty' <<<"$page")
    [ -n "$cursor" ] || return 0
    persist POST "$path" < <(jq -nc --argjson fence "$fence" --arg cursor "$cursor" '$fence + {next_history_page_token: $cursor}')
    [ "$status" = 200 ] || { log "$(problem)"; return 1; }
    page=$answer
  done
}

# Gives the task back. The workflow keeps its place, and the Server offers the
# task again, so a corrected script picks it up.
retry_task() {
  log "$(jq -r .workflow_id <<<"$task"): $1"
  persist POST "$path/fail" < <(jq -nc --argjson fence "$fence" --arg message "$1" '$fence + {failure: {message: $message}}')
  pause 5
}

work workflow "$TYPE" "$QUEUE"
