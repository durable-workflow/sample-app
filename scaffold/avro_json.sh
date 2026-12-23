# shellcheck shell=bash
# Shared by the scripts that `dw scaffold` writes. You don't need to edit this file.
#
# Needs Durable Workflow Server 3.74.0 or later, bash, curl, and jq 1.7 or later.
#
# Payloads travel as Avro JSON, which records a type for every value:
#   7 and 7.0       a whole number and a decimal one. jq drops the ".0" when it
#                   calculates, so 14 / 2 becomes the whole number 7. To keep it
#                   decimal, use the `double` function below:
#                   jq "$AVRO_JSON .[0] / 2 | double"
#   {"$type": "bytes", "base64": "AP8="}
#                   bytes, not text. `base64 -d` reads the base64 member.

: "${DURABLE_WORKFLOW_SERVER_URL:=http://localhost:8080}"
: "${DURABLE_WORKFLOW_NAMESPACE:=default}"
: "${DURABLE_WORKFLOW_AUTH_TOKEN:=dev-token}"

log() { printf '%s %s\n' "$(date +%H:%M:%S)" "$*" >&2; }
die() { log "$*"; exit 1; }

command -v curl >/dev/null || die "This script needs curl."
command -v jq >/dev/null || die "This script needs jq 1.7 or later, and jq isn't installed."
[ "$(jq -c . <<<'[7.0,9007199254740993]')" = '[7.0,9007199254740993]' ] ||
  die "This script needs jq 1.7 or later. Earlier versions change large and decimal numbers."

# --- Avro JSON ---------------------------------------------------------------

# The $ signs belong to jq, and the scripts that read this file use the variable.
# shellcheck disable=SC2016,SC2034
AVRO_JSON='
  def double: if tojson | test("[.eE]") then . else tojson + ".0" | fromjson end;

  def base64_chars: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/" | explode;
  # Avro JSON writes bytes as one character, U+0000 to U+00FF, for each byte.
  def to_base64:
    explode as $b | base64_chars as $c | ((3 - ($b | length) % 3) % 3) as $pad
    | [range(0; $b | length; 3) as $i
       | ($b[$i] * 65536 + ($b[$i + 1] // 0) * 256 + ($b[$i + 2] // 0)) as $n
       | $c[$n / 262144 | floor], $c[$n / 4096 | floor % 64], $c[$n / 64 | floor % 64], $c[$n % 64]]
    | implode | .[:length - $pad] + "=="[:$pad];
  def from_base64:
    (reduce (base64_chars | to_entries[]) as {key: $value, value: $char} ([]; .[$char] = $value)) as $v
    | rtrimstr("=") | rtrimstr("=") | explode | map($v[.] // error("not base64")) as $c
    | [range(0; $c | length; 4) as $i
       | ($c[$i] * 262144 + ($c[$i + 1] // 0) * 4096 + ($c[$i + 2] // 0) * 64 + ($c[$i + 3] // 0)) as $n
       | ($n / 65536 | floor), ($n / 256 | floor % 256), $n % 256]
    | .[:($c | length) * 3 / 4 | floor] | implode;

  def typed($name; $field): {value: {("durable_workflow.protocol." + $name): {($field): .}}};
  def encode:
    if . == null then {value: null}
    elif type == "boolean" then typed("BooleanValue"; "boolean")
    elif type == "string" then typed("StringValue"; "string")
    elif type == "number" and (tojson | test("[.eE]")) then typed("DoubleValue"; "double")
    elif type == "number" then typed("LongValue"; "long")
    elif type == "array" then map(encode) | typed("ArrayValue"; "items")
    elif .["$type"] == "bytes" and (.base64 | type) == "string" then .base64 | from_base64 | typed("BytesValue"; "bytes")
    else map_values(encode) | typed("MapValue"; "entries") end;

  def decode:
    .value | if . == null then null else
      to_entries[0] | (.key | ltrimstr("durable_workflow.protocol.")) as $name | .value
      | if $name == "BooleanValue" then .boolean
        elif $name == "StringValue" then .string
        elif $name == "DoubleValue" then .double | double
        elif $name == "LongValue" then .long
        elif $name == "ArrayValue" then .items | map(decode)
        elif $name == "BytesValue" then {"$type": "bytes", base64: (.bytes | to_base64)}
        elif $name == "MapValue" then .entries | map_values(decode)
        else error("unknown Avro JSON type " + $name) end
    end;

  def envelope: {codec: "avro-json", value: encode};
  def open_envelope:
    if . == null then null
    elif .codec == "avro-json" then .value | decode
    else error("expected Avro JSON, not \(.codec)") end;
'

# --- Talking to the Server ---------------------------------------------------

# call METHOD PATH reads a JSON body on stdin and sets $status and $answer.
# $status is 000 when no complete answer arrived.
call() {
  answer=$(curl -sS -X "$1" --connect-timeout 5 --max-time 60 -w '%{http_code}' --data-binary @- \
    -H @<(headers) "${DURABLE_WORKFLOW_SERVER_URL%/}/api$2") || answer=000
  status=${answer:$((${#answer} - 3))}
  answer=${answer:0:$((${#answer} - 3))}
}

# curl reads these from a pipe, so the token never shows in the process list.
headers() {
  printf '%s\n' "Authorization: Bearer $DURABLE_WORKFLOW_AUTH_TOKEN" \
    "X-Namespace: $DURABLE_WORKFLOW_NAMESPACE" 'Content-Type: application/json' \
    'X-Durable-Workflow-Protocol-Version: 1.20' 'X-Durable-Workflow-Control-Plane-Version: 2'
}

# True when it's worth sending the same request again.
unavailable() { case $status in 000 | 429 | 5??) true ;; *) false ;; esac; }

# persist METHOD PATH is call, repeated for about a minute while the Server is
# unavailable. The body never changes, so the Server recognises a repeat.
persist() {
  local body wait=1
  body=$(cat)
  while call "$1" "$2" < <(printf %s "$body") && unavailable && [ "$wait" -le 32 ]; do
    log "$1 $2: $(problem). Trying again in ${wait}s."
    pause "$wait"
    wait=$((wait * 2))
  done
}

# The Server's reason for refusing the last call.
problem() {
  [ "$status" = 000 ] && echo "no answer from $DURABLE_WORKFLOW_SERVER_URL" && return
  jq -r --arg status "$status" \
    '"HTTP \($status) " + ([.reason, .detail, .message // .error | strings]
      | if .[0] == .[-1] then .[0] else join(": ") end)' \
    <<<"$answer" 2>/dev/null || echo "HTTP $status"
}

# A sleep that Ctrl+C and `kill` can interrupt.
pause() { sleep "$1" >/dev/null 2>&1 & wait $!; }

new_id() { od -An -N16 -tx1 /dev/urandom | tr -d ' \n'; }

# --- Workers -----------------------------------------------------------------

# work KIND TYPE QUEUE serves tasks until the script is stopped. It passes each
# one to do_task, which reads $task and $token.
work() {
  kind=$1 type=$2 queue=$3 info='' token='' poll_id='' task='' stopping=''
  # One ID per process. Two processes that share an ID take each other's work.
  worker_id="$(hostname)-$$-$(new_id)"
  # A task in progress is finished and reported before the worker stops.
  trap 'stopping=yes; [ -n "$task" ] || exit 0' INT TERM
  trap 'log "Stopping."; deregister' EXIT

  local wait=1 since
  while :; do
    if register; then
      since=$SECONDS
      while poll; do
        [ -z "$task" ] || do_task
        [ -z "$stopping" ] || exit 0
      done
      # Only a registration that lasted makes the next wait short again.
      [ $((SECONDS - since)) -lt 600 ] || wait=1
    fi
    log "Registering again in ${wait}s: $(problem)"
    pause "$wait"
    wait=$((wait < 32 ? wait * 2 : 60))
  done
}

register() {
  call GET /cluster/info </dev/null
  case $status in
    200) ;;
    401 | 403) die "The Server refused DURABLE_WORKFLOW_AUTH_TOKEN: $(problem)" ;;
    *) return 1 ;;
  esac
  jq -e '.worker_protocol.worker_runtimes.neutral == "other"' <<<"$answer" >/dev/null ||
    die "This worker needs Durable Workflow Server 3.74.0 or later. $DURABLE_WORKFLOW_SERVER_URL runs $(
      jq -r '.version // "an earlier version"' <<<"$answer")."

  info=$answer

  # The strict flag asks the Server never to send binary Avro, which jq can't read.
  call POST /worker/register < <(jq -nc --arg id "$worker_id" --arg queue "$queue" \
    --arg type "$type" --arg kind "$kind" --arg pid "$$" --arg host "$(hostname)" \
    --arg detail "bash ${BASH_VERSION%%[!0-9.]*}, curl, $(jq --version | tr - ' ')" '
      {worker_id: $id, task_queue: $queue, runtime: "other", runtime_detail: $detail,
       process_metrics: {host: $host, process_id: ($pid | tonumber)},
       capability_manifest: ({supported: false, minimum_protocol_version: "1.18"}
         | {local_activities: ., worker_sessions: ., sticky_execution: .})}
      + if $kind == "activity" then
          {supported_activity_types: [$type], supported_workflow_types: [], capabilities:
            ["avro_json_strict_v1", "avro_json_activity_arguments_v2", "activity_delivery_release_v1"]}
        else
          {supported_activity_types: [], supported_workflow_types: [$type], capabilities:
            ["avro_json_strict_v1", "avro_json_workflow_task_responses_v2", "cooperative_cancellation"]}
        end')
  if [ "$status" = 409 ] && jq -e '.reason == "avro_json_strict_unavailable"' <<<"$answer" >/dev/null; then
    die "$(strict_refusal)"
  fi
  ! unavailable || return 1
  [ "$status" = 201 ] || die "The Server refused this worker: $(problem)"

  # Poll only with this confirmation. Without it, binary Avro could arrive.
  jq -e --arg kind "$kind" '.avro_json_strict | .capability == "avro_json_strict_v1" and .phase == $kind' \
    <<<"$answer" >/dev/null || die "The Server didn't confirm strict Avro JSON, so this worker won't poll."
  token=$(jq -r .registration_token <<<"$answer")
  log "Registered $worker_id for $kind $type on queue $queue."
}

# Why the Server refused strict Avro JSON, from its answer to the registration.
strict_refusal() {
  local missing
  if ! jq -e '.detail | IN("strict_switch_off", "workflow_phase_reserved")' <<<"$answer" >/dev/null; then
    echo "The Server doesn't offer strict Avro JSON to this worker: $(problem)"
    return
  fi
  # The Server lists the settings that are on, except the strict one.
  missing=$(jq -r --arg kind "$kind" '.capabilities as $inputs | .worker_protocol.server_capabilities as $answers
    | {activity: {ACTIVITY_ARGUMENTS: $answers.avro_json_activity_arguments_v2,
                  ACTIVITY_WORKER_INPUT: $inputs.avro_json_activity_worker_input_v1, STRICT_ACTIVITY_WORKERS: null},
       workflow: {WORKFLOW_WORKER_INPUT: $inputs.avro_json_workflow_worker_input_v1,
                  WORKFLOW_TASK_RESPONSES: $answers.avro_json_workflow_task_responses_v2,
                  STRICT_WORKFLOW_WORKERS: null}}[$kind]
    | to_entries | map(select(.value == null) | "DW_AVRO_JSON_\(.key)_ENABLED=true") | join(" ")' <<<"$info")
  echo "The Server's Avro JSON settings for $kind workers aren't all on. Restart the Server with: $missing"
}

# Sets $task, or leaves it empty when there is no work. Fails when the worker
# has to register again.
poll() {
  task=''
  heartbeat || return 1
  # A repeated poll keeps its ID, and gets the task that a lost answer carried.
  : "${poll_id:=$(new_id)}"
  # Eight seconds, so that a stopped container leaves in time.
  call POST /worker/"$kind"-tasks/poll < <(jq -nc --arg id "$worker_id" --arg queue "$queue" \
    --arg token "$token" --arg poll "$poll_id" '{worker_id: $id, task_queue: $queue,
      registration_token: $token, poll_request_id: $poll, timeout_seconds: 8}')
  if unavailable; then
    log "No poll answer: $(problem)"
    pause 5
    return 0
  fi
  poll_id=''
  [ "$status" = 200 ] || return 1
  jq -e '.poll_status != "stale_worker_registration"' <<<"$answer" >/dev/null || return 1
  task=$(jq -c '.task // empty' <<<"$answer")
}

# Keeps the registration. An unavailable Server is no reason to register again.
heartbeat() {
  call POST /worker/heartbeat < <(jq -nc --arg id "$worker_id" --arg token "$token" \
    '{worker_id: $id, registration_token: $token}')
  [ "$status" = 200 ] || unavailable
}

deregister() {
  [ -z "$token" ] || call POST /worker/registrations/"$worker_id"/deregister < <(
    jq -nc --arg token "$token" '{registration_token: $token}')
}

# True when a payload on stdin is binary Avro. A strict worker never gets one.
has_binary() { jq -e 'any(.. | objects; .codec == "avro")' >/dev/null; }
