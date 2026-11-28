"""Run an installed Python workflow chain through two cold worker replacements."""

import asyncio
import json
import os
import signal
import sys
from contextlib import asynccontextmanager
from datetime import datetime
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from durable_workflow import Client, Worker, activity, serializer, workflow
from durable_workflow.errors import WorkflowAlreadyStarted, WorkflowCancelled, WorkflowTerminated, WorkflowTimedOut

from activity_effects_service import EffectLedger


WORKFLOW = "sample-app.python.lifecycle"
ACTIVITY = "sample-app.python.lifecycle.effect"
ADVANCE = "advance"


@activity.defn(name=ACTIVITY)
def apply_effect(workflow_id, generation):
    ledger = EffectLedger(Path(os.environ["LIFECYCLE_LEDGER"]))
    status, receipt = ledger.apply({
        "operation_key": f"{workflow_id}:{generation}",
        "attempt_id": activity.context().info.activity_attempt_id,
        "input": {"workflow_id": workflow_id, "generation": generation},
    })
    if status != 200:
        raise RuntimeError("The downstream ledger refused the synthetic activity.")
    return receipt["effect_id"]


@workflow.defn(name=WORKFLOW)
class LifecycleWorkflow:
    def __init__(self):
        self.advance_generation = None

    @workflow.signal(ADVANCE)
    def advance(self, generation):
        self.advance_generation = generation

    def run(self, context, workflow_id, generation, carry):
        decision = yield context.side_effect(lambda: str(uuid4()))
        effect_id = yield context.schedule_activity(ACTIVITY, [workflow_id, generation])
        steps = [*carry, {"generation": generation, "decision": decision, "effect_id": effect_id}]
        yield context.wait_condition(lambda: self.advance_generation == generation, key=ADVANCE)
        if generation < 3:
            yield context.continue_as_new(workflow_id, generation + 1, steps)
        return {"workflow_id": workflow_id, "steps": steps}


def client_from_environment():
    return Client(os.environ["DURABLE_WORKFLOW_SERVER_URL"],
                  token=os.environ["DURABLE_WORKFLOW_AUTH_TOKEN"],
                  namespace=os.environ["DURABLE_WORKFLOW_NAMESPACE"])


async def serve(queue, worker_id):
    async with client_from_environment() as client:
        worker = Worker(client, task_queue=queue, worker_id=worker_id,
                        workflows=[LifecycleWorkflow], activities=[apply_effect], poll_timeout=1.0)
        await worker.run()


@asynccontextmanager
async def worker_process(client, queue, worker_id, ledger):
    process = await asyncio.create_subprocess_exec(
        sys.executable, __file__, "worker", queue, worker_id,
        env={**os.environ, "LIFECYCLE_LEDGER": str(ledger)}, stdout=sys.stderr,
    )
    try:
        async with asyncio.timeout(20):
            while True:
                if process.returncode is not None:
                    raise RuntimeError(f"Python worker exited before registration: {process.returncode}.")
                workers = await client.list_workers(task_queue=queue)
                if any(worker.worker_id == worker_id and worker.runtime == "python" for worker in workers.workers):
                    break
                await asyncio.sleep(0.15)
        yield process
    finally:
        if process.returncode is None:
            process.kill()
        await asyncio.wait_for(process.wait(), 5)
        workers = await client.list_workers(task_queue=queue)
        if any(worker.worker_id == worker_id for worker in workers.workers):
            await client.deregister_worker(worker_id)


def one(events, kind):
    matches = [event for event in events if event["event_type"] == kind]
    if len(matches) != 1:
        kinds = [event["event_type"] for event in events]
        raise RuntimeError(f"Expected one {kind}, observed {len(matches)} in {kinds!r}.")
    return matches[0]


async def wait_for_generation(client, workflow_id, expected_number):
    async with asyncio.timeout(30):
        while True:
            current = await client.describe_workflow(workflow_id)
            chain = await client.list_workflow_runs(workflow_id)
            if len(chain.runs) > expected_number or current.status in {"failed", "terminated", "cancelled", "completed"}:
                raise RuntimeError(f"Unexpected lifecycle state for run {expected_number}: {current.status}.")
            if len(chain.runs) == expected_number and current.status == "waiting":
                run = chain.runs[-1]
                if run.run_id == current.run_id:
                    handle = client.get_workflow_handle(workflow_id, run_id=run.run_id)
                    events = [event async for event in handle.iter_history()]
                    if any(event["event_type"] == "ConditionWaitOpened" for event in events):
                        return handle, events
            await asyncio.sleep(0.15)


async def record_advance(handle, generation, before, worker_offline):
    await handle.signal(ADVANCE, [generation])
    if not worker_offline:
        return None
    events = [event async for event in handle.iter_history()]
    received = one(events, "SignalReceived")
    if (events[:len(before)] != before or received["payload"].get("signal_name") != ADVANCE
            or not received["payload"].get("signal_id")
            or any(event["event_type"] in {"SignalApplied", "ConditionWaitSatisfied"} for event in events)):
        raise RuntimeError("The signal did not remain queued on the original run while its worker was absent.")
    return received["payload"]["signal_id"]


def verify_signal_resolution(events, offline_signal_id):
    opened = one(events, "ConditionWaitOpened")["payload"]
    received = one(events, "SignalReceived")
    resolved = one(events, "ConditionWaitSatisfied")
    signal_id = received["payload"].get("signal_id")
    if (not signal_id or offline_signal_id not in (None, signal_id)
            or received["payload"].get("signal_name") != ADVANCE
            or resolved["payload"].get("workflow_signal_id") != signal_id
            or resolved["payload"].get("signal_name") != ADVANCE
            or opened.get("condition_key") != ADVANCE or not opened.get("condition_wait_id")
            or resolved["payload"].get("condition_wait_id") != opened["condition_wait_id"]
            or resolved["payload"].get("sequence") != opened.get("sequence")
            or received["sequence"] >= resolved["sequence"]):
        raise RuntimeError("The acknowledged signal did not resolve the original condition wait.")
    return resolved


async def verify_chain(client, workflow_id, handles, snapshots, signal_ids, ledger, result):
    chain = await client.list_workflow_runs(workflow_id)
    run_ids = [handle.run_id for handle in handles]
    if (chain.workflow_id != workflow_id or chain.run_count != 3 or len(set(run_ids)) != 3
            or [run.run_id for run in chain.runs] != run_ids or [run.run_number for run in chain.runs] != [1, 2, 3]
            or (await client.describe_workflow(workflow_id)).run_id != run_ids[-1]):
        raise RuntimeError(f"Run list did not match the original IDs and order: {chain!r}.")
    predecessors = await asyncio.gather(*(handle.describe_run() for handle in handles[:2]))
    if [(run.run_id, run.closed_reason) for run in predecessors] != [(run_id, "continued") for run_id in run_ids[:2]]:
        raise RuntimeError("Selected-run descriptions lost the original predecessor close reasons.")

    decisions, effects, histories = [], [], []
    for index, (handle, snapshot, signal_id, step) in enumerate(zip(handles, snapshots, signal_ids, result["steps"], strict=True)):
        events = [event async for event in handle.iter_history()]
        if events[:len(snapshot)] != snapshot:
            raise RuntimeError("Cold replay changed the previously recorded history prefix.")
        started = one(events, "WorkflowStarted")["payload"]
        if index > 0 and started.get("continued_from_run_id") != run_ids[index - 1]:
            raise RuntimeError("Successor history does not identify its predecessor.")
        terminal = "WorkflowCompleted" if index == 2 else "WorkflowContinuedAsNew"
        closed = one(events, terminal)
        if index < 2 and closed["payload"].get("continued_to_run_id") != run_ids[index + 1]:
            raise RuntimeError("Predecessor history does not identify its successor.")
        decision = one(events, "SideEffectRecorded")
        activity_completed = one(events, "ActivityCompleted")
        resolved = verify_signal_resolution(events, signal_id)
        if not decision["sequence"] < activity_completed["sequence"] < resolved["sequence"] < closed["sequence"]:
            raise RuntimeError("The original decision, activity or signal was lost during replay.")

        generation = index + 1
        effect = ledger.observe(f"{workflow_id}:{generation}")
        recorded_decision = serializer.decode_envelope(decision["payload"]["result"], codec="avro")
        if (len(effect["effects"]) != 1 or len(effect["deliveries"]) != 1
                or effect["effects"][0]["input"] != {"workflow_id": workflow_id, "generation": generation}
                or effect["deliveries"][0]["outcome"] != "committed"
                or step["decision"] != recorded_decision
                or step["generation"] != generation or step["effect_id"] != effect["effects"][0]["effect_id"]):
            raise RuntimeError("The completed activity was repeated or lost across its run boundary.")
        decisions.append(step["decision"])
        effects.append(effect)
        histories.append(events)
    if result["workflow_id"] != workflow_id or len(set(decisions)) != 3:
        raise RuntimeError("The successor did not return all original decisions and results.")
    return {"workflow_id": workflow_id, "run_ids": run_ids, "result": result, "histories": histories, "effects": effects}


async def verify_start_policy(client, options, original_run_id, closed=False):
    if not closed:
        existing = await client.start_workflow(**options, duplicate_policy="use-existing")
        if existing.run_id != original_run_id:
            raise RuntimeError("Active duplicate start returned a different run.")
    for policy in ("fail", "use-existing") if closed else ("fail",):
        try:
            await client.start_workflow(**options, duplicate_policy=policy)
        except WorkflowAlreadyStarted:
            continue
        raise RuntimeError(f"Duplicate workflow start was accepted under {policy}.")


async def verify_terminal(client, queue, case):
    workflow_id = f"{queue}-{case}"
    timeout = 12 if case == "deadline" else 60
    started = await client.start_workflow(workflow_type=WORKFLOW, task_queue=queue, workflow_id=workflow_id,
                                          input=[workflow_id, 1, []], execution_timeout_seconds=120,
                                          run_timeout_seconds=timeout)
    handle, waiting = await wait_for_generation(client, workflow_id, 1)
    pending = await handle.describe_run()
    if handle.run_id != started.run_id:
        raise RuntimeError("The terminal operation lost its original workflow run.")
    reason = f"Python lifecycle {case}"
    if case == "cancel":
        expected, event_type, status = WorkflowCancelled, "WorkflowCancelled", "cancelled"
        await handle.cancel(reason=reason)
    elif case == "terminate":
        expected, event_type, status = WorkflowTerminated, "WorkflowTerminated", "terminated"
        await handle.terminate(reason=reason)
    else:
        expected, event_type, status = WorkflowTimedOut, "WorkflowTimedOut", "failed"
    try:
        await handle.result(timeout=30, poll_interval=0.2)
    except expected as error:
        outcome = str(error)
    else:
        raise RuntimeError(f"Expected the Python client to raise {expected.__name__}.")

    events = [event async for event in handle.iter_history()]
    terminal = one(events, event_type)
    detailed = await handle.describe_run()
    chain = await handle.list_runs()
    if (events[:len(waiting)] != waiting or detailed.status != status or chain.run_count != 1
            or chain.runs[0].run_id != handle.run_id):
        raise RuntimeError("The terminal operation changed the run identity or durable wait history.")
    if case == "deadline":
        verify_deadline(pending, detailed, terminal, timeout)
    elif terminal["payload"].get("reason") != reason or outcome != reason:
        raise RuntimeError("The terminal event or typed Python error lost the operation reason.")
    return {"run_id": handle.run_id, "status": status, "closed_reason": detailed.closed_reason,
            "typed_outcome": expected.__name__, "history": events}


def verify_deadline(pending, detailed, terminal, timeout):
    payload = terminal["payload"]
    if (detailed.closed_reason != "timed_out" or payload.get("timeout_kind") != "run_timeout"
            or pending.run_timeout_seconds != timeout or not pending.run_deadline_at
            or not pending.execution_deadline_at or not payload.get("run_deadline_at")):
        raise RuntimeError(f"The typed run timeout disagreed with its run description and event: {terminal!r}.")
    run_deadline = datetime.fromisoformat(pending.run_deadline_at)
    execution_deadline = datetime.fromisoformat(pending.execution_deadline_at)
    recorded_at = datetime.fromisoformat(terminal["timestamp"])
    if (datetime.fromisoformat(payload["run_deadline_at"]) != run_deadline
            or not run_deadline <= recorded_at < execution_deadline):
        raise RuntimeError(f"Timeout event at {recorded_at!s} missed the recorded deadline {run_deadline!s}.")


async def qualify(ledger_path):
    installed = version("durable-workflow")
    if installed != os.environ["DURABLE_WORKFLOW_PYTHON_SDK_VERSION"]:
        raise RuntimeError("The process did not load the selected published Python SDK.")
    workflow_id = f"python-lifecycle-{uuid4().hex}"
    queue = workflow_id
    options = {"workflow_id": workflow_id, "task_queue": queue,
               "workflow_type": WORKFLOW, "input": [workflow_id, 1, []]}
    handles, snapshots, signal_ids, workers = [], [], [], []
    ledger = EffectLedger(ledger_path)
    async with client_from_environment() as client:
        for index in range(3):
            worker_id = f"{workflow_id}-worker-{index + 1}"
            async with worker_process(client, queue, worker_id, ledger_path) as process:
                workers.append({"worker_id": worker_id, "pid": process.pid})
                if index == 0:
                    first = await client.start_workflow(**options)
                handle, waiting = await wait_for_generation(client, workflow_id, index + 1)
                handles.append(handle)
                snapshots.append(waiting)
                one(waiting, "SideEffectRecorded")
                one(waiting, "ActivityCompleted")
                if index == 0:
                    if handle.run_id != first.run_id:
                        raise RuntimeError("The first worker replaced the acknowledged original run.")
                    await verify_start_policy(client, options, first.run_id)
                if index < 2:
                    process.kill()
                    if await asyncio.wait_for(process.wait(), 10) != -signal.SIGKILL:
                        raise RuntimeError("The original Python worker did not exit by SIGKILL.")
                signal_ids.append(await record_advance(handle, index + 1, waiting, worker_offline=index < 2))
                if index == 2:
                    result = await handle.result(timeout=20, poll_interval=0.15)
                    cases = ("cancel", "terminate", "deadline")
                    async with asyncio.TaskGroup() as group:
                        terminal_results = {case: group.create_task(verify_terminal(client, queue, case)) for case in cases}
        if len({worker["pid"] for worker in workers}) != 3:
            raise RuntimeError("The successor workers did not start as distinct processes.")
        await verify_start_policy(client, options, handles[-1].run_id, closed=True)
        evidence = await verify_chain(client, workflow_id, handles, snapshots, signal_ids, ledger, result)
        print(json.dumps({"status": "pass", "server_image": os.environ["DURABLE_SERVER_IMAGE"],
                          "python_sdk": installed, "workers": workers,
                          "terminal_cases": {case: task.result() for case, task in terminal_results.items()},
                          "signals_while_offline": signal_ids[:2], **evidence}, sort_keys=True))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        if len(sys.argv) != 4 or sys.argv[1] != "worker":
            raise SystemExit("Use the Sample App lifecycle command.")
        asyncio.run(serve(*sys.argv[2:]))
    else:
        with TemporaryDirectory(prefix="sample-app-lifecycle-") as directory:
            asyncio.run(qualify(Path(directory) / "effects.sqlite"))
