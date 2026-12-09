"""Observe published SDK child results, typed failures and cold recovery."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from durable_workflow import Client, serializer
from principal_gateway import BODY_FIELDS, HEADERS

RUNTIMES = ("php", "python", "rust")
DIRECTIONS = tuple((parent, child) for parent in RUNTIMES for child in RUNTIMES)
PARENT_EVENTS = {"WorkflowStarted", "ChildWorkflowScheduled", "ChildRunStarted",
                 "ChildRunCompleted", "ChildRunFailed", "ChildRunCancelled", "ChildRunTerminated",
                 "WorkflowCompleted", "WorkflowFailed", "WorkflowCancelled", "WorkflowTerminated"}
TERMINAL_EVENTS = {"WorkflowCompleted", "WorkflowFailed", "WorkflowCancelled", "WorkflowTerminated", "WorkflowTimedOut"}
CLOSED_STATUSES = {"completed", "failed", "cancelled", "terminated", "timed_out"}
CANCELLATION_ACTOR = {"id": "legacy-token", "label": "Admin", "type": "auth:token"}
CANCELLATION_OBSERVATION_SECONDS = 30


def required(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Set {name} before running SDK children.")
    return value


def emit(**record):
    print(json.dumps(record, sort_keys=True), flush=True)
    if os.environ.get("CHILD_PROOF_DIR") and all(record.get(key) for key in ("scenario", "parent", "child")):
        path = Path(os.environ["CHILD_PROOF_DIR"]) / f"{record['scenario']}-{record['parent']}-{record['child']}.json"
        path.write_text(json.dumps(record, sort_keys=True, indent=2) + "\n")


def records():
    pending = [json.loads(line) for line in required("DURABLE_WORKFLOW_CHILD_RUNS").splitlines()]
    if (len(pending) != len(DIRECTIONS)
            or {(record["parent"], record["child"]) for record in pending} != set(DIRECTIONS)):
        raise RuntimeError("Missing or repeated child workflow directions.")
    for record in pending:
        record.pop("scenario", None)
    return pending


def same_result(actual, expected):
    return json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True)


def one(history, kind):
    events = [event for event in history["events"] if event["event_type"] == kind]
    if len(events) != 1:
        raise RuntimeError(f"Expected one {kind}, got {len(events)}.")
    return events[0]


def child_identity(history, child_type):
    scheduled = one(history, "ChildWorkflowScheduled")["payload"]
    started = one(history, "ChildRunStarted")["payload"]
    keys = ("child_workflow_instance_id", "child_workflow_run_id", "workflow_link_id", "child_call_id")
    if any(not scheduled.get(key) or scheduled[key] != started.get(key) for key in keys):
        raise RuntimeError("Child schedule and start do not retain one relationship identity.")
    if scheduled.get("child_workflow_type") != child_type or started.get("child_workflow_type") != child_type:
        raise RuntimeError("The original parent started the wrong child workflow type.")
    return {key: started[key] for key in keys}


def wait_identity(history, runtime):
    signal_wait = runtime == "rust"
    opened = one(history, "SignalWaitOpened" if signal_wait else "ConditionWaitOpened")["payload"]
    wait_id = opened.get("signal_wait_id" if signal_wait else "condition_wait_id")
    if (not wait_id or opened.get("signal_name" if signal_wait else "condition_key") != "child-finish"
            or not isinstance(opened.get("sequence"), int)):
        raise RuntimeError("Child did not retain its declared durable completion wait.")
    return {"wait_id": wait_id, "wait_sequence": opened["sequence"]}


def verify_resume(history, record):
    if wait_identity(history, record["child"]) != {key: record[key] for key in ("wait_id", "wait_sequence")}:
        raise RuntimeError("Recovery replaced the original child wait.")
    signal_wait = record["child"] == "rust"
    received = one(history, "SignalReceived")["payload"]
    resolved_kind = "SignalApplied" if signal_wait else "ConditionWaitSatisfied"
    resolved = one(history, resolved_kind)["payload"]
    if (received.get("signal_name") != "child-finish" or not received.get("signal_id")
            or received["signal_id"] != record.get("signal_id")
            or received["signal_id"] != resolved.get("signal_id" if signal_wait else "workflow_signal_id")
            or resolved.get("signal_name") != "child-finish"
            or resolved.get("signal_wait_id" if signal_wait else "condition_wait_id") != record["wait_id"]
            or resolved.get("sequence") != record["wait_sequence"]):
        raise RuntimeError("Recovery did not resolve the original wait with its acknowledged signal once.")
    kinds = [event["event_type"] for event in history["events"]]
    if not kinds.index("SignalReceived") < kinds.index(resolved_kind) < kinds.index("WorkflowCompleted"):
        raise RuntimeError("Child completion did not follow its acknowledged signal and durable wait resolution.")


def expected_result(record, failed=False):
    if failed:
        prefix = "codec error: " if record["child"] == "rust" else ""
        return {"parent_runtime": record["parent"], "child_failure": {
            "type": "ChildWorkflowFailed", "message": f"{prefix}child-probe-failure: {record['value']}",
            "child_type": record["child_type"],
        }}
    return {"parent_runtime": record["parent"], "child_result": {
        "runtime": record["child"], "value": record["value"],
    }}


def verify_pair(parent_history, child_history, record, result, failed=False):
    linked = child_identity(parent_history, record["child_type"])
    if any(linked[key] != record[key] for key in linked):
        raise RuntimeError("Recovery replaced the original child or relationship identity.")
    outcome = "ChildRunFailed" if failed else "ChildRunCompleted"
    kinds = [event["event_type"] for event in parent_history["events"] if event["event_type"] in PARENT_EVENTS]
    if kinds != ["WorkflowStarted", "ChildWorkflowScheduled", "ChildRunStarted", outcome, "WorkflowCompleted"]:
        raise RuntimeError(f"Original parent lifecycle is incomplete or out of order: {kinds!r}")
    settled = one(parent_history, outcome)["payload"]
    if any(settled.get(key) != record[key] for key in linked):
        raise RuntimeError("Parent settled a different child or relationship identity.")
    child_start = one(child_history, "WorkflowStarted")["payload"]
    if (child_start.get("workflow_run_id") != record["child_workflow_run_id"]
            or child_start.get("parent_workflow_run_id") != record["parent_run_id"]):
        raise RuntimeError("Child start does not belong to the original parent and child runs.")
    child_terminal = [event for event in child_history["events"] if event["event_type"] in TERMINAL_EVENTS]
    expected_terminal = "WorkflowFailed" if failed else "WorkflowCompleted"
    if len(child_terminal) != 1 or child_terminal[0]["event_type"] != expected_terminal:
        raise RuntimeError("Original child did not reach its expected terminal outcome once.")
    expected = expected_result(record, failed)
    parent_output = one(parent_history, "WorkflowCompleted")["payload"]["output"]
    if not same_result(result, expected) or not same_result(serializer.decode_envelope(parent_output, codec="avro"), expected):
        raise RuntimeError(f"SDK and persisted parent result differ: expected={expected!r}, actual={result!r}")
    if failed:
        failure = child_terminal[0]["payload"]
        if (not settled.get("failure_id") or settled["failure_id"] != failure.get("failure_id")
                or settled.get("message") != expected["child_failure"]["message"]
                or failure.get("message") != expected["child_failure"]["message"]):
            raise RuntimeError("Typed child failure does not match one durable original failure.")
    else:
        child_output = serializer.decode_envelope(child_terminal[0]["payload"]["output"], codec="avro")
        if not same_result(child_output, expected["child_result"]):
            raise RuntimeError("Persisted child result lost its original input or runtime.")


async def observe(client, workflow_id, run_id):
    execution = await client.describe_workflow(workflow_id)
    if execution.run_id != run_id:
        raise RuntimeError("The original workflow run was replaced.")
    events, token, seen = [], None, set()
    while True:
        page = await client.get_history(workflow_id, run_id=run_id, next_page_token=token)
        events.extend(page["events"])
        token = page.get("next_page_token")
        if not token:
            return execution, {"events": events}
        if token in seen:
            raise RuntimeError("History pagination repeated a page token.")
        seen.add(token)


async def start(client, parent, child, behavior):
    value = f"{required('DURABLE_WORKFLOW_CHILD_ID')}-{behavior}-{parent}-{child}"
    handle = await client.start_workflow(
        workflow_type=f"sample-app.child-matrix.{parent}.parent-{child}",
        workflow_id=value, task_queue=f"polyglot-{parent}", input=[value, behavior],
    )
    if not handle.run_id:
        raise RuntimeError("Parent start returned no original run identity.")
    return handle, {"parent": parent, "child": child, "value": value,
                    "parent_workflow_id": value, "parent_run_id": handle.run_id,
                    "child_type": f"sample-app.child-matrix.{child}.child"}


async def verify(client, handle, record, failed=False, recovered=False):
    result = await handle.result(timeout=90, poll_interval=.25)
    parent_execution, parent_history = await observe(client, record["parent_workflow_id"], record["parent_run_id"])
    if "child_workflow_run_id" not in record:
        record.update(child_identity(parent_history, record["child_type"]))
    child_execution, child_history = await observe(client, record["child_workflow_instance_id"], record["child_workflow_run_id"])
    if parent_execution.status != "completed" or child_execution.status != ("failed" if failed else "completed"):
        raise RuntimeError("Public status differs from the expected parent/child outcome.")
    verify_pair(parent_history, child_history, record, result, failed)
    if recovered:
        verify_resume(child_history, record)
    emit(scenario="typed-child-failure" if failed else ("child-worker-recovery" if recovered else "child-completion"),
         **record, result=result,
         parent_events=[event for event in parent_history["events"] if event["event_type"] in PARENT_EVENTS],
         child_events=child_history["events"])


async def matrix(client):
    for parent, child in DIRECTIONS:
        handle, record = await start(client, parent, child, "complete")
        await verify(client, handle, record)


async def failure(client):
    for parent, child in DIRECTIONS:
        handle, record = await start(client, parent, child, "fail")
        await verify(client, handle, record, failed=True)


async def park(client, behavior="wait"):
    for parent, child in DIRECTIONS:
        emit(scenario="child-parked", **await park_pair(client, parent, child, behavior))


async def park_pair(client, parent, child, behavior):
    _, record = await start(client, parent, child, behavior)
    deadline = asyncio.get_running_loop().time() + 90
    while asyncio.get_running_loop().time() < deadline:
        parent_execution, history = await observe(client, record["parent_workflow_id"], record["parent_run_id"])
        if parent_execution.status in CLOSED_STATUSES:
            raise RuntimeError(f"Parent closed before its child wait: {parent}/{child} {behavior}: {history['events']!r}")
        if any(event["event_type"] == "ChildRunStarted" for event in history["events"]):
            record.update(child_identity(history, record["child_type"]))
            child_execution, child_history = await observe(client, record["child_workflow_instance_id"], record["child_workflow_run_id"])
            if any(event["event_type"] in TERMINAL_EVENTS for event in child_history["events"]):
                terminal = [event for event in child_history["events"] if event["event_type"] in TERMINAL_EVENTS]
                emit(scenario="child-closed-before-wait", **record, parent_status=parent_execution.status,
                     child_status=child_execution.status, terminal_events=terminal)
                raise RuntimeError("Recovery child closed before reaching its signal wait.")
            if parent_execution.status == "waiting" and child_execution.status == "waiting":
                record.update(wait_identity(child_history, child))
                return record
        await asyncio.sleep(.25)
    parent_kinds = [event["event_type"] for event in history["events"]]
    raise RuntimeError(f"Child did not reach its signal wait: {record!r}; parent was {parent_execution.status} with {parent_kinds!r}.")


async def release(client):
    for record in records():
        handle = client.get_workflow_handle(record["child_workflow_instance_id"], run_id=record["child_workflow_run_id"])
        await handle.signal("child-finish")
        _, parent_history = await observe(client, record["parent_workflow_id"], record["parent_run_id"])
        _, child_history = await observe(client, record["child_workflow_instance_id"], record["child_workflow_run_id"])
        if (any(event["event_type"] in TERMINAL_EVENTS | {"SignalApplied", "ConditionWaitSatisfied", "ConditionWaitTimedOut"}
                for event in child_history["events"])
                or any(event["event_type"] in TERMINAL_EVENTS | {"ChildRunCompleted"} for event in parent_history["events"])):
            raise RuntimeError("An absent worker unexpectedly applied or completed child work.")
        received = one(child_history, "SignalReceived")["payload"]
        if received.get("signal_name") != "child-finish" or not received.get("signal_id"):
            raise RuntimeError("The original child did not record its acknowledged completion signal.")
        emit(scenario="child-signal-without-workers", **record, signal_id=received["signal_id"])


async def recovery(client):
    for record in records():
        handle = client.get_workflow_handle(record["parent_workflow_id"], run_id=record["parent_run_id"])
        await verify(client, handle, record, recovered=True)


def instant(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def markers(history, role, runtime):
    values = [serializer.decode_envelope(event["payload"]["result"], codec="avro")
              for event in history["events"] if event["event_type"] == "SideEffectRecorded"]
    if (not values or len(values) > 2
            or [value.get("stage") for value in values] != ["entry", "finished"][:len(values)]
            or any(value.get("role") != role or value.get("runtime") != runtime for value in values)):
        raise RuntimeError("Cleanup did not retain its ordered, original side-effect markers.")
    return values


def cancellation_actor(history, role, expected=CANCELLATION_ACTOR):
    event = one(history, "CooperativeCancellationRequested")
    context = event["payload"]["cancellation"]
    if ("principal" not in event or event["principal"] != (expected if role == "parent" else None)
            or context.get("requester") != expected or context.get("source") != "control_plane"):
        raise RuntimeError("Cooperative cancellation lost its authenticated requester or internal propagation classification.")
    return context


def cancellation_context(history, record, role):
    context = cancellation_actor(history, role, record.get("cancellation_actor", CANCELLATION_ACTOR))
    root = record["root_request"]
    expected_run = record["parent_run_id"] if role == "parent" else record["child_workflow_run_id"]
    expected_workflow = record["parent_workflow_id"] if role == "parent" else record["child_workflow_instance_id"]
    if (context.get("schema") != "durable-workflow.cancellation-context/v1"
            or context.get("root_request_id") != root["request_id"]
            or context.get("root_workflow_run_id") != record["parent_run_id"]
            or context.get("root_workflow_instance_id") != record["parent_workflow_id"]
            or context.get("requested_at") != root["requested_at"]
            or context.get("cleanup_deadline_at") != root["cleanup_deadline_at"]
            or context.get("reason") != "SDK child cancellation conformance"):
        raise RuntimeError("Cancellation lost its root identity, reason or original deadline.")
    lineage = context.get("lineage", [])
    if (len(lineage) != (1 if role == "parent" else 2)
            or lineage[0] != {"request_id": root["request_id"],
                "workflow_instance_id": record["parent_workflow_id"], "workflow_run_id": record["parent_run_id"]}
            or lineage[-1] != {"request_id": context["request_id"],
                "workflow_instance_id": expected_workflow, "workflow_run_id": expected_run}
            or context.get("parent_request_id") != (None if role == "parent" else root["request_id"])):
        raise RuntimeError("Cancellation did not retain one parent-child lineage.")
    if role == "child":
        parent = record["root_context"]
        if context["request_id"] == root["request_id"] or any(context[key] != parent[key] for key in ("requester", "source")):
            raise RuntimeError("Child cancellation lost its propagated requester or source.")
    return context


async def cancellation_start(client):
    await park(client, "cancel")


async def cancellation_credentials(client):
    import httpx
    async with httpx.AsyncClient(base_url="http://server:8080/api", timeout=15,
            headers={"Authorization": "Bearer test-token", "X-Namespace": "default",
                     "X-Durable-Workflow-Control-Plane-Version": "2"}) as transport:
        for role in ("operator", "worker"):
            subject = f"fixture-cancellation-{role}"
            response = await transport.put(f"/runtime-credentials/{subject}", json={
                "token": f"dwr_fixture_cancellation_{role}_0123456789", "subject": subject,
                "roles": [role], "tenant": "default"})
            if response.status_code != 201 or any(response.json().get(key) != value
                    for key, value in {"subject": subject, "roles": [role], "tenant": "default"}.items()):
                raise RuntimeError("Cancellation role credential did not retain its authority and namespace.")
    emit(scenario="child-cancellation-role-credentials-provisioned", roles=["operator", "worker"])


def caller_responses(pending, phase):
    responses = [json.loads(line) for line in required("DURABLE_WORKFLOW_CANCELLATION_RESPONSES").splitlines()]
    expected = {(row["parent_workflow_id"], row["parent_run_id"]):
                row["child" if phase == "duplicate" else "parent"] for row in pending}
    found = {}
    for response in responses:
        key = (response.get("workflow_id"), response.get("run_id"))
        if key in found or key not in expected or response.get("caller") != expected[key] or response.get("phase") != phase:
            raise RuntimeError("Cancellation caller responses omit, duplicate or replace an original run or SDK.")
        found[key] = response
    if found.keys() != expected.keys() or {row["caller"] for row in responses} != set(RUNTIMES):
        raise RuntimeError("Cancellation did not execute all three published SDK clients.")
    return found


async def cancellation_denied(client):
    pending = records()
    phase = required("DURABLE_WORKFLOW_CANCELLATION_PHASE")
    expected_status, expected_reason = {"deny-worker": (403, "forbidden"), "deny-anonymous": (401, "unauthorized")}[phase]
    responses = caller_responses(pending, phase)
    receipts = [json.loads(line) for line in (Path(required("CHILD_PROOF_DIR")).parent / "gateway.jsonl").read_text().splitlines()]
    if phase == "deny-anonymous":
        discovery = [row for row in receipts if row["kind"] == "discovery" and row["status"] == 401]
        if (len(discovery) != len(pending) or any(row["authorization_present"] or row["headers"] != HEADERS
                or row.get("response_reason") != expected_reason
                or row["body_fields"] != {} for row in discovery)):
            raise RuntimeError("Unauthenticated SDK requests lack actual refused capability-discovery receipts.")
    for record in pending:
        response = responses[(record["parent_workflow_id"], record["parent_run_id"])]
        if "response" in response or response.get("refusal") != {"status": expected_status, "reason": expected_reason}:
            raise RuntimeError("An unauthorized SDK cancellation was accepted or lost its diagnostic.")
        if phase == "deny-anonymous" and response["caller"] == "python" and (
                response.get("sdk_exception") != "RuntimeDiscoveryUnavailable" or response.get("discovery_cause") != "Unauthorized"):
            raise RuntimeError("Python lost its typed discovery authorization cause.")
        _, history = await observe(client, record["parent_workflow_id"], record["parent_run_id"])
        if any(row["event_type"].startswith("CooperativeCancellation") or row["event_type"] in TERMINAL_EVENTS
               for row in history["events"]):
            raise RuntimeError("A denied cancellation changed the durable workflow.")
        path = f"/api/workflows/{quote(record['parent_workflow_id'], safe='')}/runs/{quote(record['parent_run_id'], safe='')}/request-cancellation"
        selected = [row for row in receipts if row["path"] == path and row["status"] == expected_status]
        if phase == "deny-anonymous":
            if selected:
                raise RuntimeError("SDK cancellation proceeded past refused capability discovery.")
        elif (len(selected) != 1 or selected[0]["authorization_present"] is not True
                or selected[0].get("response_reason") != expected_reason
                or selected[0]["body_fields"] != BODY_FIELDS or selected[0]["headers"] != HEADERS):
            raise RuntimeError("SDK refusal lacks its actual forged-metadata HTTP request receipt.")
    emit(scenario=f"child-cancellation-{phase}-pass", clients=list(RUNTIMES), requests=list(responses.values()),
         durable_cancellation_events=0)


async def cancellation_request(client):
    pending = records()
    responses = caller_responses(pending, "request") if os.environ.get("DURABLE_WORKFLOW_CANCELLATION_RESPONSES") else None
    for record in pending:
        handle = client.get_workflow_handle(record["parent_workflow_id"], run_id=record["parent_run_id"])
        response = (responses[(record["parent_workflow_id"], record["parent_run_id"])]["response"] if responses else
                    await handle.request_cancellation(reason="SDK child cancellation conformance", cleanup_timeout_seconds=30))
        root = response["cancellation_request"]
        if response.get("duplicate") or not root.get("request_id") or (instant(root["cleanup_deadline_at"]) - instant(root["requested_at"])).total_seconds() != 30:
            raise RuntimeError("Cancellation did not accept one original 30-second cleanup budget.")
        record["root_request"] = root
        if responses:
            record["cancellation_client"] = record["parent"]
            record["cancellation_mode"] = required("DURABLE_WORKFLOW_CANCELLATION_MODE")
            record["cancellation_actor"] = ({"type": "server", "id": "anonymous", "label": "Admin"}
                if record["cancellation_mode"] == "anonymous" else
                {"type": "auth:runtime-token", "id": "fixture-cancellation-operator", "label": "Operator"})
        emit(scenario="child-cancellation-requested", **record)


# Time the workers need to be killed after parking, before any cleanup timer fires.
CLEANUP_KILL_MARGIN_SECONDS = 4


async def cancellation_park(client):
    async def parked(record):
        while datetime.now(timezone.utc) < instant(record["root_request"]["cleanup_deadline_at"]):
            _, parent = await observe(client, record["parent_workflow_id"], record["parent_run_id"])
            _, child = await observe(client, record["child_workflow_instance_id"], record["child_workflow_run_id"])
            if any(event["event_type"] in TERMINAL_EVENTS for event in child["events"]):
                emit(scenario="child-closed-before-cleanup-restart", **record, child_events=child["events"])
                raise RuntimeError("Child closed before worker loss during cleanup.")
            if (any(event["event_type"] == "SideEffectRecorded" for event in child["events"])
                    and any(event["event_type"] == "TimerScheduled" for event in child["events"])):
                if any(event["event_type"] == "CooperativeCancellationDelivered" for event in parent["events"]):
                    raise RuntimeError("WAIT_CANCELLATION_COMPLETED delivered before the child finished cleanup.")
                record["root_context"] = cancellation_context(parent, record, "parent")
                context = cancellation_context(child, record, "child")
                entry = markers(child, "child", record["child"])
                delivery = one(child, "CooperativeCancellationDelivered")
                if len(entry) != 1 or entry[0]["context"] != context or delivery["payload"]["cancellation"] != context:
                    raise RuntimeError("Child cleanup did not use its committed cancellation delivery.")
                record.update(child_delivery=delivery, child_cleanup_entry=entry[0], child_cleanup_timer=one(child, "TimerScheduled"))
                return record
            await asyncio.sleep(.1)
        raise RuntimeError("Child cleanup did not start within its original cancellation deadline.")


    # Every child must reach its original cleanup timer before any worker is killed.
    # Check the nine children concurrently so an earlier direction cannot spend
    # another direction's cleanup time while waiting for its first observation.
    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(parked(record)) for record in records()]
    # The workers are killed right after this phase. If any cleanup timer would
    # fire first, a live worker could finish that child's cleanup, and the
    # duplicate check would wrongly blame an absent worker. Refuse that run.
    earliest = min(instant(task.result()["child_cleanup_timer"]["payload"]["fire_at"]) for task in tasks)
    margin = (earliest - datetime.now(timezone.utc)).total_seconds()
    if margin < CLEANUP_KILL_MARGIN_SECONDS:
        raise RuntimeError(
            f"Child cleanup timers fire {margin:.1f}s after parking; workers cannot be killed "
            f"inside the {CLEANUP_KILL_MARGIN_SECONDS}s margin on this runner.")
    for task in tasks:
        emit(scenario="child-cleanup-before-worker-loss", **task.result(), cleanup_timer_margin_seconds=round(margin, 3))

async def cancellation_duplicate(client):
    pending = records()
    responses = caller_responses(pending, "duplicate") if os.environ.get("DURABLE_WORKFLOW_CANCELLATION_RESPONSES") else None
    for record in pending:
        handle = client.get_workflow_handle(record["parent_workflow_id"], run_id=record["parent_run_id"])
        response = (responses[(record["parent_workflow_id"], record["parent_run_id"])]["response"] if responses else
                    await handle.request_cancellation(reason="duplicate must not replace original", cleanup_timeout_seconds=60))
        root = response["cancellation_request"]
        if not response.get("duplicate") or any(root.get(key) != record["root_request"][key] for key in ("request_id", "requested_at", "cleanup_deadline_at")):
            raise RuntimeError("Duplicate cancellation replaced the original identity or deadline.")
        _, parent = await observe(client, record["parent_workflow_id"], record["parent_run_id"])
        if cancellation_context(parent, record, "parent") != record["root_context"]:
            raise RuntimeError("Duplicate cancellation replaced its original authenticated requester or context.")
        _, child = await observe(client, record["child_workflow_instance_id"], record["child_workflow_run_id"])
        if (one(child, "CooperativeCancellationDelivered") != record["child_delivery"]
                or markers(child, "child", record["child"]) != [record["child_cleanup_entry"]]
                or any(event["event_type"] in TERMINAL_EVENTS for event in child["events"])):
            raise RuntimeError("An absent worker unexpectedly changed or finished child cleanup.")
        emit(scenario="child-cancellation-duplicate-without-workers", **record)


def verify_cancelled(parent, child, record):
    if child_identity(parent, record["child_type"]) != {key: record[key] for key in child_identity(parent, record["child_type"])}:
        raise RuntimeError("Cancellation replaced the original child relationship.")
    if wait_identity(child, record["child"]) != {key: record[key] for key in ("wait_id", "wait_sequence")}:
        raise RuntimeError("Cancellation replaced the original child wait.")
    if (one(child, "CooperativeCancellationDelivered") != record["child_delivery"]
            or one(child, "TimerScheduled") != record["child_cleanup_timer"]):
        raise RuntimeError("Replacement changed the committed cancellation boundary or cleanup timer.")
    for role, history, runtime in (("parent", parent, record["parent"]), ("child", child, record["child"])):
        terminal = [event for event in history["events"] if event["event_type"] in TERMINAL_EVENTS]
        if len(terminal) != 1 or terminal[0]["event_type"] != "WorkflowCancelled":
            raise RuntimeError("Original run did not terminate as Cancelled exactly once.")
        context = cancellation_context(history, record, role)
        delivery = one(history, "CooperativeCancellationDelivered")
        if ("principal" not in delivery or delivery["principal"] is not None
                or "principal" not in terminal[0] or terminal[0]["principal"] is not None
                or delivery["payload"]["cancellation"] != context):
            raise RuntimeError("Cleanup changed its committed requester or internal event classification.")
        values = markers(history, role, runtime)
        if (len(values) != 2 or any(value["context"] != context for value in values)
                or not 0 < values[1]["remaining"] < values[0]["remaining"] <= 30
                or (role == "child" and values[0] != record["child_cleanup_entry"])):
            raise RuntimeError("Cleanup did not replay its context and decreasing original budget.")
        scheduled, fired = one(history, "TimerScheduled"), one(history, "TimerFired")
        if scheduled["payload"]["timer_id"] != fired["payload"]["timer_id"]:
            raise RuntimeError("Cleanup fired a replacement timer.")
        cleanup = terminal[0]["payload"].get("cancellation_cleanup", {})
        if (cleanup.get("outcome") != "completed" or cleanup.get("request_id") != context["request_id"]
                or cleanup.get("cleanup_deadline_at") != context["cleanup_deadline_at"]
                or cleanup.get("delivery_sequence") != delivery["payload"]["sequence"]
                or not cleanup.get("delivery_history_event_id")
                or instant(cleanup["finished_at"]) >= instant(context["cleanup_deadline_at"])
                or instant(terminal[0]["timestamp"]) >= instant(context["cleanup_deadline_at"])):
            raise RuntimeError("Cleanup did not complete under its original delivery and deadline.")
    if instant(one(parent, "CooperativeCancellationDelivered")["timestamp"]) < instant(one(child, "WorkflowCancelled")["timestamp"]):
        raise RuntimeError("Parent resumed before its WAIT_CANCELLATION_COMPLETED child settled.")
    settled = one(parent, "ChildRunCancelled")["payload"]
    if any(settled.get(key) != record[key] for key in ("child_workflow_instance_id", "child_workflow_run_id", "workflow_link_id", "child_call_id")):
        raise RuntimeError("Cancellation settled a different child relationship.")


def verify_cascade_request(actual, context):
    # Published cascade metadata uses graph edges for lineage.
    expected = {key: value for key, value in context.items() if key != "lineage"}
    if actual != expected:
        raise RuntimeError("Cascade request metadata changed its original requester, identity or budget.")


async def inspect_cascade(record, parent, child):
    import httpx
    base = required("DURABLE_WORKFLOW_SERVER_URL").rstrip("/")
    api = base if base.endswith("/api") else base + "/api"
    path = f"/workflows/{quote(record['parent_workflow_id'], safe='')}/runs/{quote(record['parent_run_id'], safe='')}/debug"
    headers = {"X-Namespace": required("DURABLE_WORKFLOW_NAMESPACE"), "Accept": "application/json",
               "X-Durable-Workflow-Control-Plane-Version": "2"}
    if os.environ.get("DURABLE_WORKFLOW_AUTH_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["DURABLE_WORKFLOW_AUTH_TOKEN"]
    async with httpx.AsyncClient(timeout=15, headers=headers) as client:
        response = await client.get(api + path)
        response.raise_for_status()
        view = response.json()["cancellation_cascade"]
    process = await asyncio.create_subprocess_exec("dw", "debug", "workflow", record["parent_workflow_id"],
        "--run-id=" + record["parent_run_id"], "--server=" + base.removesuffix("/api"),
        "--namespace=" + required("DURABLE_WORKFLOW_NAMESPACE"), "--output=json", "--no-ansi",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        output, errors = await asyncio.wait_for(process.communicate(), 15)
    except BaseException:
        process.kill()
        await process.wait()
        raise
    if process.returncode or json.loads(output)["cancellation_cascade"] != view:
        raise RuntimeError(f"Published CLI differs from the Server cancellation cascade: {errors.decode()}")
    emit(scenario="child-cancellation-cascade-observed", parent=record["parent"], child=record["child"],
         cancellation_cascade=view)
    verify_cascade_request(view["root"], record["root_context"])
    if (view.get("schema") != "durable-workflow.cancellation-cascade/v1"
            or view.get("selected_run_id") != record["parent_run_id"]
            or view.get("inspection_complete") is not True or view.get("truncated") is not False
            or view.get("findings") != [] or len(view.get("runs", [])) != 2 or len(view.get("edges", [])) != 1
            or view["root"]["root_request_id"] != record["root_request"]["request_id"]
            or view["root"]["cleanup_deadline_at"] != record["root_request"]["cleanup_deadline_at"]):
        raise RuntimeError("Operator view does not explain the complete original cancellation cascade.")
    nodes = {node["run_id"]: node for node in view["runs"]}
    for role, run_id, history in (("parent", record["parent_run_id"], parent), ("child", record["child_workflow_run_id"], child)):
        node = nodes[run_id]
        delivery = one(history, "CooperativeCancellationDelivered")["payload"]
        cleanup = one(history, "WorkflowCancelled")["payload"]["cancellation_cleanup"]
        verify_cascade_request(node["request"], cancellation_context(history, record, role))
        if (node["lifecycle"] != "cancelled" or node["same_root_budget"] is not True
                or node["cleanup"] != cleanup or node["delivery"]["sequence"] != delivery["sequence"]
                or node["delivery"]["history_event_id"] != cleanup["delivery_history_event_id"]):
            raise RuntimeError("Operator view contradicts a durable cancellation outcome or delivery.")
    edge = view["edges"][0]
    if edge["parent_run_id"] != record["parent_run_id"] or edge["child_run_id"] != record["child_workflow_run_id"]:
        raise RuntimeError("Operator view links different original runs.")
    return view


def verify_cancellation_transport(pending, receipts):
    expected_paths = {f"/api/workflows/{quote(row['parent_workflow_id'], safe='')}/runs/{quote(row['parent_run_id'], safe='')}/request-cancellation"
                      for row in pending}
    selected = [row for row in receipts if row["kind"] == "cooperative-cancel" and row["path"] in expected_paths
                and row["status"] in (200, 202)]
    anonymous = all(row.get("cancellation_mode") == "anonymous" for row in pending)
    if (len(selected) != len(pending) * 2 or {row["path"] for row in selected} != expected_paths
            or any(sum(row["path"] == path for row in selected) != 2 for path in expected_paths)
            or any(row["namespace"] != "default" or row["authorization_present"] != (not anonymous)
                   or row["body_fields"] != BODY_FIELDS or row["headers"] != HEADERS for row in selected)):
        raise RuntimeError("Original and duplicate cancellation lack actual successful forged-metadata request receipts.")
    for record in pending:
        path = f"/api/workflows/{quote(record['parent_workflow_id'], safe='')}/runs/{quote(record['parent_run_id'], safe='')}/request-cancellation"
        pair = [row for row in selected if row["path"] == path]
        statuses = [row["status"] for row in receipts if row["kind"] == "cooperative-cancel" and row["path"] == path]
        if (statuses != ([403, 202, 200] if record.get("cancellation_mode") == "runtime" else [202, 200])
                or [(row["status"], row.get("response_duplicate")) for row in pair] != [(202, False), (200, True)]
                or any(any(row.get("response_cancellation_request", {}).get(key) != record["root_request"][key]
                           for key in ("request_id", "requested_at", "cleanup_deadline_at")) for row in pair)):
            raise RuntimeError("Transport responses replaced the original cooperative identity or deadline.")
    return {"directions": len(pending), "original_and_duplicate_requests": len(selected),
            "body_fields": len(BODY_FIELDS), "headers": len(HEADERS),
            "authenticated_requester": pending[0].get("cancellation_actor", CANCELLATION_ACTOR)}


async def observe_cancellation(client, record):
    # Observation may begin after another direction's CLI inspection. Durable
    # timestamps in verify_cancelled still enforce the original cleanup budget.
    try:
        async with asyncio.timeout(CANCELLATION_OBSERVATION_SECONDS):
            while True:
                parent_execution, parent = await observe(client, record["parent_workflow_id"], record["parent_run_id"])
                child_execution, child = await observe(client, record["child_workflow_instance_id"], record["child_workflow_run_id"])
                if parent_execution.status == "cancelled" and child_execution.status == "cancelled":
                    return parent, child
                if parent_execution.status in ("failed", "terminated", "completed") or child_execution.status in ("failed", "terminated", "completed"):
                    emit(scenario="child-cancellation-unexpected-outcome", **record, parent_events=parent["events"], child_events=child["events"])
                    raise RuntimeError("Cancellation reached an unexpected terminal outcome.")
                await asyncio.sleep(.1)
    except TimeoutError as error:
        raise RuntimeError("Cancellation observation budget expired before both original runs could be observed as Cancelled.") from error


async def cancellation_verify(client):
    for record in records():
        parent, child = await observe_cancellation(client, record)
        verify_cancelled(parent, child, record)
        view = await inspect_cascade(record, parent, child)
        emit(scenario="child-cancellation-worker-recovery", **record, parent_events=parent["events"], child_events=child["events"],
             cancellation_cascade=view, elapsed_seconds=(instant(one(parent, "WorkflowCancelled")["timestamp"])
                 - instant(record["root_request"]["requested_at"])).total_seconds())
    proof = Path(required("CHILD_PROOF_DIR"))
    receipt_path = proof / "gateway.jsonl"
    if not receipt_path.exists():
        receipt_path = proof.parent / "gateway.jsonl"
    receipts = [json.loads(line) for line in receipt_path.read_text().splitlines()]
    emit(scenario="child-cooperative-principal-transport-pass", **verify_cancellation_transport(records(), receipts))


async def closed_history(client, workflow_id, run_id, expected, seconds=45):
    async with asyncio.timeout(seconds):
        while True:
            execution, history = await observe(client, workflow_id, run_id)
            if execution.status in CLOSED_STATUSES:
                if execution.status != expected:
                    raise RuntimeError(f"Expected {expected} for {run_id}, got {execution.status}: {history['events']!r}")
                return history
            await asyncio.sleep(.1)


def terminal(history, kind):
    events = [event for event in history["events"] if event["event_type"] in TERMINAL_EVENTS]
    if len(events) != 1 or events[0]["event_type"] != kind:
        raise RuntimeError(f"Expected exactly one {kind}, got {events!r}.")
    return events[0]


def verify_policy(record, parent, cancellation, parent_close):
    scheduled = one(parent, "ChildWorkflowScheduled")["payload"]
    if (scheduled.get("cancellation_policy") != cancellation or scheduled.get("parent_close_policy") != parent_close
            or any(record[key] != value for key, value in child_identity(parent, record["child_type"]).items())):
        raise RuntimeError("Child policy or relationship differs from the original schedule.")


def verify_policy_cleanup(history, role, runtime, context):
    cancelled = terminal(history, "WorkflowCancelled")
    delivery = one(history, "CooperativeCancellationDelivered")["payload"]
    cleanup = cancelled["payload"].get("cancellation_cleanup", {})
    values = markers(history, role, runtime)
    if (delivery.get("cancellation") != context or cleanup.get("outcome") != "completed"
            or cleanup.get("request_id") != context["request_id"]
            or cleanup.get("cleanup_deadline_at") != context["cleanup_deadline_at"]
            or cleanup.get("delivery_sequence") != delivery.get("sequence")
            or len(values) != 2 or any(value["context"] != context for value in values)
            or not 0 < values[1]["remaining"] <= values[0]["remaining"]
            or instant(cancelled["timestamp"]) >= instant(context["cleanup_deadline_at"])):
        raise RuntimeError("Policy cancellation did not finish the original recorded cleanup under its deadline.")
    return cancelled


async def finish_original_child(client, record):
    child = client.get_workflow_handle(record["child_workflow_instance_id"], run_id=record["child_workflow_run_id"])
    await child.signal("child-finish")
    history = await closed_history(client, record["child_workflow_instance_id"], record["child_workflow_run_id"], "completed")
    closed = terminal(history, "WorkflowCompleted")
    value = serializer.decode_envelope(closed["payload"]["output"], codec="avro")
    if not same_result(value, {"runtime": record["child"], "value": record["value"]}):
        raise RuntimeError("Independent child lost the original input or result.")
    verify_resume(history, {**record, "signal_id": one(history, "SignalReceived")["payload"]["signal_id"]})
    return history


async def direct_child_policy(client, record, policy):
    parent_handle = client.get_workflow_handle(record["parent_workflow_id"], run_id=record["parent_run_id"])
    reply = await parent_handle.request_cancellation(reason="SDK child cancellation conformance", cleanup_timeout_seconds=30)
    record["root_request"] = reply["cancellation_request"]
    if reply.get("duplicate") or (instant(record["root_request"]["cleanup_deadline_at"])
            - instant(record["root_request"]["requested_at"])).total_seconds() != 30:
        raise RuntimeError("Direct policy lost the original 30-second cleanup budget.")
    parent = await closed_history(client, record["parent_workflow_id"], record["parent_run_id"], "cancelled", seconds=20)
    verify_policy(record, parent, policy, "abandon")
    record["root_context"] = cancellation_context(parent, record, "parent")
    parent_terminal = verify_policy_cleanup(parent, "parent", record["parent"], record["root_context"])

    if policy == "abandon":
        execution, child = await observe(client, record["child_workflow_instance_id"], record["child_workflow_run_id"])
        if (execution.status != "waiting" or any(event["event_type"] == "ChildCancellationRequested" for event in parent["events"])
                or any(event["event_type"].startswith("CooperativeCancellation") for event in child["events"])):
            raise RuntimeError("ABANDON reached the child instead of leaving its original wait active.")
        child = await finish_original_child(client, record)
        if any(event["event_type"].startswith("CooperativeCancellation") for event in child["events"]):
            raise RuntimeError("An abandoned child acquired a cancellation request.")
    else:
        requested = one(parent, "ChildCancellationRequested")["payload"]
        if (requested.get("policy") != "try_cancel" or requested.get("request_outcome") != "accepted"
                or requested.get("child_workflow_run_id") != record["child_workflow_run_id"]
                or requested.get("root_request_id") != record["root_request"]["request_id"]
                or any(event["event_type"] == "ChildCancellationResolved" for event in parent["events"])):
            raise RuntimeError("TRY_CANCEL did not request its original child without awaiting a resolution.")
        async with asyncio.timeout(7):
            while True:
                execution, child = await observe(client, record["child_workflow_instance_id"], record["child_workflow_run_id"])
                kinds = {event["event_type"] for event in child["events"]}
                if execution.status in CLOSED_STATUSES or "TimerFired" in kinds:
                    raise RuntimeError("TRY_CANCEL parent did not leave the original child cleanup timer open.")
                if {"TimerScheduled", "SideEffectRecorded"} <= kinds:
                    break
                await asyncio.sleep(.1)
        child_context = cancellation_context(child, record, "child")
        scheduled = one(child, "TimerScheduled")
        if markers(child, "child", record["child"])[0]["context"] != child_context:
            raise RuntimeError("The child did not enter its original cleanup context.")
        child = await closed_history(client, record["child_workflow_instance_id"], record["child_workflow_run_id"], "cancelled", seconds=20)
        child_terminal = verify_policy_cleanup(child, "child", record["child"], child_context)
        fired = one(child, "TimerFired")
        if (one(child, "TimerScheduled") != scheduled or fired["payload"].get("timer_id") != scheduled["payload"].get("timer_id")
                or not instant(parent_terminal["timestamp"]) < instant(fired["timestamp"]) <= instant(child_terminal["timestamp"])):
            raise RuntimeError("TRY_CANCEL waited for the child's cleanup or lost the original timer.")
    _, final_parent = await observe(client, record["parent_workflow_id"], record["parent_run_id"])
    if final_parent != parent:
        raise RuntimeError("A late child outcome changed the closed parent history.")
    return parent, child


async def normal_parent_close(client, record, policy):
    parent_handle = client.get_workflow_handle(record["parent_workflow_id"], run_id=record["parent_run_id"])
    await parent_handle.signal("parent-finish")
    parent = await closed_history(client, record["parent_workflow_id"], record["parent_run_id"], "completed")
    verify_policy(record, parent, "abandon", policy)
    parent_terminal = terminal(parent, "WorkflowCompleted")
    received = one(parent, "SignalReceived")
    applied_signal = one(parent, "SignalApplied")
    output = serializer.decode_envelope(parent_terminal["payload"]["output"], codec="avro")
    if (not same_result(output, {"parent_runtime": record["parent"], "closed_with_open_child": True})
            or received["payload"].get("signal_name") != "parent-finish"
            or not received["payload"].get("signal_id")
            or applied_signal["payload"].get("signal_id") != received["payload"]["signal_id"]
            or not received["sequence"] < applied_signal["sequence"] < parent_terminal["sequence"]
            or any(event["event_type"] == "ParentClosePolicyFailed" for event in parent["events"])):
        raise RuntimeError("Parent did not complete normally with the original child still open.")
    if policy == "abandon":
        execution, child = await observe(client, record["child_workflow_instance_id"], record["child_workflow_run_id"])
        if execution.status != "waiting" or any(event["event_type"] == "ParentClosePolicyApplied" for event in parent["events"]):
            raise RuntimeError("Normal ABANDON parent close changed the original child's wait.")
        child = await finish_original_child(client, record)
    else:
        applied = one(parent, "ParentClosePolicyApplied")["payload"]
        if applied.get("policy") != policy or applied.get("child_run_id") != record["child_workflow_run_id"]:
            raise RuntimeError("Normal parent-close policy applied to a different child.")
        status = "terminated" if policy == "terminate" else "cancelled"
        child = await closed_history(client, record["child_workflow_instance_id"], record["child_workflow_run_id"], status)
        if policy == "request_cancellation":
            origin_event = one(parent, "ParentCloseCancellationRequested")
            origin = origin_event["payload"]
            root = origin["cancellation"]
            context = one(child, "CooperativeCancellationRequested")["payload"]["cancellation"]
            if (origin_event["sequence"] <= parent_terminal["sequence"]
                    or not origin.get("parent_terminal_history_event_id")
                    or origin.get("parent_terminal_event_type") != "WorkflowCompleted"
                    or instant(root["requested_at"]) != instant(parent_terminal["timestamp"])
                    or (instant(root["cleanup_deadline_at"]) - instant(root["requested_at"])).total_seconds() != 600
                    or root.get("source") != "parent_close_policy" or root.get("root_workflow_run_id") != record["parent_run_id"]
                    or context != applied.get("cancellation") or context.get("parent_request_id") != root.get("request_id")
                    or any(context.get(key) != root.get(key) for key in ("root_request_id", "requester", "source", "cleanup_deadline_at"))):
                raise RuntimeError("Cooperative parent close lost its completed-parent origin or child lineage.")
            verify_policy_cleanup(child, "child", record["child"], context)
        else:
            terminal(child, "WorkflowTerminated" if policy == "terminate" else "WorkflowCancelled")
            if any(event["event_type"].startswith("CooperativeCancellation") for event in child["events"]):
                raise RuntimeError("A terminal parent-close policy unexpectedly started cooperative cleanup.")
    _, final_parent = await observe(client, record["parent_workflow_id"], record["parent_run_id"])
    if final_parent != parent:
        raise RuntimeError("A child outcome changed the completed parent history.")
    return parent, child


async def child_lifecycle_policies(client):
    async def verify_direction(parent, child, behavior):
        record = await park_pair(client, parent, child, behavior)
        close = behavior.startswith("close-")
        policy = behavior.removeprefix("close-")
        verifier = normal_parent_close if close else direct_child_policy
        parent_history, child_history = await verifier(client, record, policy)
        emit(scenario=f"child-policy-{behavior}", **record,
             parent_events=parent_history["events"], child_events=child_history["events"])

    for behavior in ("try_cancel", "abandon", "close-abandon", "close-request_cancel", "close-request_cancellation", "close-terminate"):
        async with asyncio.TaskGroup() as group:
            for parent, child in DIRECTIONS:
                group.create_task(verify_direction(parent, child, behavior))


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["matrix", "failure", "park", "release", "recovery", "cancellation_start",
        "cancellation_credentials", "cancellation_denied", "cancellation_request", "cancellation_park",
        "cancellation_duplicate", "cancellation_verify", "child_lifecycle_policies"])
    args = parser.parse_args()
    token = (None if os.environ.get("DURABLE_WORKFLOW_CANCELLATION_MODE") == "anonymous" else
             required("DURABLE_WORKFLOW_AUTH_TOKEN"))
    async with Client(required("DURABLE_WORKFLOW_SERVER_URL"), token=token,
                      namespace=required("DURABLE_WORKFLOW_NAMESPACE"), timeout=60) as client:
        await globals()[args.phase](client)


if __name__ == "__main__":
    asyncio.run(main())
