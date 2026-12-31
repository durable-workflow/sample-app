#!/usr/bin/env bash
# Runs the workflow orders.approval. Edit handle(), then start this script.
#
#   dw server:start-dev      # in another terminal, for a local Server
#   ./orders-approval-workflow-worker.sh
#
# Needs Durable Workflow Server 3.77.1 or later, bash, curl, and jq 1.7 or later.
# Set DURABLE_WORKFLOW_SERVER_URL, DURABLE_WORKFLOW_AUTH_TOKEN and
# DURABLE_WORKFLOW_NAMESPACE to connect to a Server other than the local one.
# That Server needs these settings, which are off by default:
#
#   DW_AVRO_JSON_WORKFLOW_WORKER_INPUT_ENABLED=true
#   DW_AVRO_JSON_WORKFLOW_TASK_RESPONSES_ENABLED=true
#   DW_AVRO_JSON_STRICT_WORKFLOW_WORKERS_ENABLED=true
#
# A workflow that waits for a signal gets it from an SDK or `dw workflow:signal`.
# The script from `dw scaffold client` can send one too, once the Server also has
# DW_AVRO_JSON_SIGNAL_INPUT_ENABLED=true.
#
# This worker doesn't replay workflow code as an SDK does. Each time a step ends,
# it calls handle() with the results so far, and handle() names the next step.
# That suits one step after another, such as activities with an approval between
# them. For updates, queries, parallel steps, child workflows, cleanup after a
# cancellation or versioned changes, use an SDK.
set -uo pipefail

TYPE='orders.approval'
QUEUE='orders-scaffold'

# $1 is {"arguments": [...], "results": [...]}: the workflow's arguments and one
# result for each finished step, oldest first. Print the next step as JSON:
#
#   {"activity": "name", "arguments": [...]}      run an activity
#   {"signal": "name", "timeout_seconds": 300}    wait for a signal
#   {"sleep_seconds": 60}                         wait for a time
#   {"complete": value}                           finish with this result
#   {"fail": "message"}                           fail the workflow
#
# The result of a signal step is the array of the signal's arguments, or null
# when the time ran out. Without timeout_seconds it waits for as long as it
# takes. A signal that arrives before its step isn't lost. The result of
# sleep_seconds is null, so count the results to see which steps are done.
#
# An activity is tried until it succeeds or gives up. When it gives up, the
# workflow fails with its message. For work that must not happen twice, add
# "retry_policy": {"max_attempts": 1} to its step. With heartbeat_timeout, a
# worker that was killed is noticed after that many seconds, and without it after
# about five minutes.
#
# Decide only from $1, and finish within seconds. Leave the real work, such as
# HTTP requests, to activities. handle() runs again for the steps that are done,
# to check that they are still the same. So don't change the steps while a run is
# open: it then stops until they are back.
handle() {
  jq -c '
    # The results come in the order of the steps. A small order skips the approval.
    .arguments[0] as $order | .results as $results | ($results | length) as $finished
    | $results[0] as $reservation_id | ($order.amount_cents >= 10000) as $needs_approval
    | {order_id: $order.order_id, reservation_id: $reservation_id, payment_id: null, app: "scaffold"} as $view
    | if $finished == 0 then
        {activity: "orders.reserve_inventory", arguments: [$order],
         retry_policy: {max_attempts: 3, backoff_seconds: [1, 5]}}
      elif $needs_approval and $finished == 1 then
        {signal: "approval", timeout_seconds: $order.approval_timeout_seconds}
      elif $needs_approval and $results[1][0].approved != true then
        # Rejected, or null when nobody decided in time.
        if $finished == 2 then
          {activity: "orders.release_inventory", arguments: [$reservation_id],
           retry_policy: {max_attempts: 3, backoff_seconds: [1, 5]}}
        else
          {complete: ($view + {stage: (if $results[1] == null then "expired" else "rejected" end)})}
        end
      elif $finished == (if $needs_approval then 2 else 1 end) then
        {activity: "orders.charge_payment", arguments: [$order]}
      else
        {complete: ($view + {stage: "completed", payment_id: $results[-1]})}
      end' <<<"$1"
}

# --- Nothing to edit below ---------------------------------------------------

CHANGED="A run keeps the steps it started with. Put the old steps back and restart this script. \
For new steps, wait until the open runs have finished, or use another workflow type."

# shellcheck source=avro_json.sh
. "$(dirname "$0")/avro_json.sh"

# Says once how a signal can arrive when the Server refuses it from the client script.
signal_hint() {
  [ -z "${hinted:-}" ] && ! jq -e '.capabilities | has("avro_json_signal_input_v1")' <<<"$info" >/dev/null || return 0
  hinted=yes
  log "Send the signal with an SDK or: dw workflow:signal WORKFLOW_ID NAME --input='[true]'"
  log "The script from dw scaffold client can't. For that, start the Server with DW_AVRO_JSON_SIGNAL_INPUT_ENABLED=true."
}

do_task() {
  local path fence events state step commands number was now
  path=/worker/workflow-tasks/$(jq -r .task_id <<<"$task")
  fence=$(jq -c --arg token "$token" '{lease_owner, workflow_task_attempt, registration_token: $token}' <<<"$task")
  events=$(history) || { retry_task "Can't read the workflow's history: $(problem)"; return; }

  state=$(jq -cs --slurpfile task <(printf '%s' "$task") "$AVRO_JSON"'
    # A signal, or the timeout of its wait, carries the ID of the wait. Other steps have a number.
    def step_id: .payload.signal_wait_id // .payload.sequence | tostring;
    {ActivityScheduled: "activity", SignalWaitOpened: "signal", TimerScheduled: "timer"} as $kinds
    | map(select($kinds[.event_type] and .payload.timer_kind != "signal_timeout")) as $steps
    # Only the first event that ends a step counts.
    | (reduce (.[] | select(.event_type | IN("ActivityCompleted", "ActivityFailed", "ActivityTimedOut",
         "ActivityCancelled", "SignalReceived", "TimerFired"))) as $e ({}; .[$e | step_id] //= $e)) as $ends
    | ($steps | map($ends[step_id])) as $ended
    | (if $steps == [] or $ended[-1] then null
       else $steps[-1] | {sequence: .payload.sequence, call_kind: $kinds[.event_type]} end) as $waiting
    | {$waiting,
       steps: ($steps | map(if .event_type == "ActivityScheduled" then "activity \(.payload.activity_type)"
         elif .event_type == "SignalWaitOpened" then "signal \(.payload.signal_name)" else "sleep_seconds" end)),
       cancelled: (map(select(.event_type == "CooperativeCancellationRequested"))[0].payload.cancellation.request_id),
       # The place of the request in the workflow: the step that waits, or else the next one.
       delivery: ($waiting // {sequence: (($steps[-1].payload.sequence // 0) + 1), call_kind: "timer"}),
       delivered: any(.event_type == "CooperativeCancellationDelivered"),
       failed: ([$ended[] | select(.event_type | . and IN("ActivityFailed", "ActivityTimedOut", "ActivityCancelled"))][0]
         | if . then .payload.message // .payload.exception.message // .event_type else null end),
       arguments: ($task[0].arguments | open_envelope // []),
       results: [$ended[] | select(.) | if .event_type == "SignalReceived" then .payload.arguments | open_envelope // []
         else .payload.result | open_envelope end]}' <<<"$events") ||
    { retry_task "Can't read the workflow's history."; return; }

  if jq -e .cancelled <<<"$state" >/dev/null; then
    deliver_cancellation || return
    step='{"cancelled": "The run was cancelled."}'
  elif jq -e .waiting <<<"$state" >/dev/null; then
    # Something else woke the workflow while its step runs.
    persist POST "$path/fail" < <(jq -nc --argjson fence "$fence" '$fence + {failure:
      {type: "WorkflowTaskWaitingForHistory", message: "Waiting for the step to finish."}}')
    [ "$status" = 200 ] || log "Not recorded: $(problem)"
    return
  elif jq -e .failed <<<"$state" >/dev/null; then
    step=$(jq -c '{fail: .failed}' <<<"$state")
  else
    # A run that started with other steps stops here. Going on would give a result
    # to the wrong step, and could do work twice.
    for ((number = 0; ; number++)); do
      step=$(set -e; trap '' INT TERM; handle "$(jq -c --argjson n "$number" '{arguments, results: .results[:$n]}' <<<"$state")") ||
        { retry_task "handle() failed with status $?."; return; }
      was=$(jq -r --argjson n "$number" '.steps[$n] // empty' <<<"$state")
      [ -n "$was" ] || break
      now=$(jq -r 'if has("activity") then "activity \(.activity)" elif has("signal") then "signal \(.signal)"
        elif has("sleep_seconds") then "sleep_seconds" else keys[0] end' <<<"$step")
      [ "$was" = "$now" ] || { retry_task "Step $((number + 1)) of this run was $was, and handle() now gives ${now:-nothing}. $CHANGED"; return; }
    done
  fi

  commands=$(jq -cse "$AVRO_JSON"'
    if length != 1 then error("handle() must print one JSON value") else .[0] end
    | if has("activity") then {type: "schedule_activity", activity_type: .activity,
          arguments: (.arguments // [] | envelope)} + del(.activity, .arguments)
      elif has("signal") then {type: "open_signal_wait", signal_name: .signal} + del(.signal)
      elif has("sleep_seconds") then {type: "start_timer", delay_seconds: .sleep_seconds}
      elif has("complete") then {type: "complete_workflow", result: (.complete | envelope)}
      elif has("fail") then {type: "fail_workflow", message: .fail}
      # The mark says that nothing went wrong while the run ended.
      elif has("cancelled") then {type: "fail_workflow", message: .cancelled, failure: {interruption: "cancellation"}}
      else error("not a step") end
    | {commands: [.]}' <<<"$step") || { retry_task "handle() must print one step: activity, signal, sleep_seconds, complete or fail."; return; }

  persist POST "$path/complete" < <(jq -c --argjson fence "$fence" '$fence + .' <<<"$commands")
  case $status in
    200) log "$(jq -r .workflow_id <<<"$task"): $(jq -r '.commands[0] | "\(.type) \(.activity_type // .signal_name // "")"' <<<"$commands")"
      ! jq -e '.commands[0].type == "open_signal_wait"' <<<"$commands" >/dev/null || signal_hint ;;
    400 | 413 | 422) retry_task "The Server refused the step: $(problem)" ;;
    *) log "The step wasn't recorded: $(problem)" ;;
  esac
}

# Someone asked for the run to end. The Server closes it as cancelled once the
# request has a place in the workflow and the workflow has ended.
deliver_cancellation() {
  if jq -e .delivered <<<"$state" >/dev/null; then return; fi
  persist POST "$path/deliver-cancellation" < <(jq -c --argjson fence "$fence" '$fence + {request_id: .cancelled} + .delivery' <<<"$state")
  [ "$status" != 200 ] || ! jq -e .delivered <<<"$answer" >/dev/null || return 0
  # An activity can ask to be waited for. The Server then took the task back.
  jq -e .claim_released <<<"$answer" >/dev/null || retry_task "The cancellation wasn't delivered: $(problem)"
  return 1
}

# Prints the events that decide the next step, one per line, from every page.
history() {
  local page=$task cursor path
  path=/worker/workflow-tasks/$(jq -r .task_id <<<"$task")/history
  while :; do
    if jq .history_events <<<"$page" | has_binary; then log "The Server sent binary Avro."; return 1; fi
    jq -c '.history_events[] | select(.event_type | IN("ActivityScheduled", "ActivityCompleted",
      "ActivityFailed", "ActivityTimedOut", "ActivityCancelled", "SignalWaitOpened", "SignalReceived", "TimerScheduled",
      "TimerFired", "CooperativeCancellationRequested", "CooperativeCancellationDelivered"))' <<<"$page" || return 1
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
