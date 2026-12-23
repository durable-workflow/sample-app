#!/usr/bin/env bash
# Starts a workflow, sends to it, and reads its result.
#
#   ./client.sh start   <workflow-id> '["Ada"]'
#   ./client.sh result  <workflow-id>
#   ./client.sh signal  <workflow-id> <name> '[true]'
#   ./client.sh update  <workflow-id> <name> '[5]'
#   ./client.sh message <workflow-id> <stream> '{"text": "hi"}'
#
# start, signal and update take a JSON array of arguments. message takes one value.
#
# Needs Durable Workflow Server 3.77.0 or later, bash, curl, and jq 1.7 or later.
# Set DURABLE_WORKFLOW_SERVER_URL, DURABLE_WORKFLOW_AUTH_TOKEN and
# DURABLE_WORKFLOW_NAMESPACE to connect to a Server other than the local one.
# start and result work on any such Server. The other commands each need a setting,
# which is off by default:
#
#   signal    DW_AVRO_JSON_SIGNAL_INPUT_ENABLED=true
#   update    DW_AVRO_JSON_UPDATE_INPUT_ENABLED=true
#   message   DW_AVRO_JSON_MESSAGE_STREAM_INPUT_ENABLED=true
#
# shellcheck disable=SC2016 # The $ signs in single quotes belong to jq.
set -uo pipefail

TYPE='orders.approval'
QUEUE='orders-scaffold'

# shellcheck source=avro_json.sh
. "$(dirname "$0")/avro_json.sh"

usage() { sed -n '/^#   \.\//s/^# *//p' "$0" >&2; exit 2; }

# The Server applies a signal, update or message only once for each ID.
: "${REQUEST_ID:=$(new_id)}"

start() {
  # The start input is plain JSON. It can't carry bytes, and an empty object, {},
  # reaches the workflow as an empty array.
  body=$(jq -c --arg id "$1" --arg type "$TYPE" --arg queue "$QUEUE" "$AVRO_JSON"'
    if type != "array" then error("the arguments must be a JSON array")
    elif any(..; type == "object" and .["$type"] == "bytes") then error("a start can not carry bytes")
    else {workflow_id: $id, workflow_type: $type, task_queue: $queue, input: .} end' <<<"${2:-[]}") || exit 2
  persist POST /workflows <<<"$body"
  accepted '"Started \(.workflow_id), run \(.run_id)."' "the same workflow ID"
}

# send PATH CAPABILITY SETTING JQ-BODY VALUE JQ-REPLY sends VALUE as Avro JSON.
send() {
  local body
  body=$(jq -c --arg id "$REQUEST_ID" "$AVRO_JSON$4" <<<"$5") || exit 2
  persist POST "$1" <<<"$body"
  if [ "$status" != 000 ] && [ "$status" -ge 400 ]; then
    refused=$(problem)
    call GET /cluster/info </dev/null
    jq -e --arg capability "$2" '.capabilities | has($capability)' <<<"$answer" >/dev/null ||
      die "$refused. The Server doesn't accept Avro JSON here. Start it with $3=true.$instead"
    die "$refused"
  fi
  accepted "$6" "REQUEST_ID=$REQUEST_ID"
}

# accepted JQ-REPLY HOW-TO-REPEAT
accepted() {
  case $status in
    2??) jq -r "$1" <<<"$answer" ;;
    000 | 5??) die "$(problem). It may have arrived. To repeat it safely, run the same command with $2." ;;
    *) die "$(problem)" ;;
  esac
}

arguments='if type == "array" then {request_id: $id, input: envelope} else error("the arguments must be a JSON array") end'

# Waits for the workflow to close and prints its result. The Server shows map
# keys sorted here, whatever order the workflow wrote them in.
result() {
  local waited=0
  while :; do
    persist GET "/workflows/$1" </dev/null
    [ "$status" = 200 ] || die "$(problem)"
    jq -e .is_terminal <<<"$answer" >/dev/null && break
    waited=$((waited + 1))
    [ "$waited" != 5 ] || log "The workflow is still open. Do its workers run? This says what it waits for: dw debug workflow $1"
    sleep 1
  done
  jq -e '.status == "completed"' <<<"$answer" >/dev/null ||
    die "$(jq -r '"\(.workflow_id) \(.status): \(.failure.message // .closed_reason)"' <<<"$answer")"
  # A large result can live in external storage, as binary Avro.
  jq -e '.output_envelope | type != "object" or has("blob")' <<<"$answer" >/dev/null ||
    die "The result is in external payload storage. Read it with an SDK."
  jq 'def plain: if type == "array" then map(plain)
        elif type != "object" then .
        elif .["$type"] == "map" then reduce .entries[] as $e ({}; .[$e.key] = ($e.value | plain))
        else map_values(plain) end;
      .output | plain' <<<"$answer"
}

[ $# -ge 2 ] || usage
command=$1 instead=''
workflow=$(jq -rn --arg id "$2" '$id | @uri')
name=$(jq -rn --arg name "${3:-}" '$name | @uri')
case $command:$# in
  start:[23]) start "$2" "${3:-}" ;;
  result:2) result "$workflow" ;;
  signal:[34])
    instead=" Or send this signal with: dw workflow:signal WORKFLOW_ID NAME --input='[true]'"
    send "/workflows/$workflow/signal/$name" avro_json_signal_input_v1 \
    DW_AVRO_JSON_SIGNAL_INPUT_ENABLED "$arguments" "${4:-[]}" '"Signal \(.outcome)."' ;;
  update:[34]) send "/workflows/$workflow/update/$name" avro_json_update_input_v1 \
    DW_AVRO_JSON_UPDATE_INPUT_ENABLED "$arguments" "${4:-[]}" '"Update \(.update_id) \(.update_status)."' ;;
  message:4) send "/workflows/$workflow/message-streams/$name/messages" avro_json_message_stream_input_v1 \
    DW_AVRO_JSON_MESSAGE_STREAM_INPUT_ENABLED '{message_id: $id, input: envelope}' "$4" '"Message \(.position)."' ;;
  *) usage ;;
esac
