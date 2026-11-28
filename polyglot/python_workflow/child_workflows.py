"""Shared child workflow examples for the manual and published Compose matrix."""

import os

from durable_workflow import CancellationPolicy, ParentClosePolicy, workflow
from durable_workflow.errors import ChildWorkflowFailed, WorkflowCancelled


def cleanup(context, cancelled, role, release=None):
    cancellation = context.cancellation_context
    if cancellation is None or cancellation is not cancelled.context:
        raise RuntimeError("Child cancellation lacks its committed workflow context.")
    with context.cancellation_shield():
        entry = {"role": role, "stage": "entry", "runtime": "python",
                 "context": cancellation.to_dict(), "remaining": cancellation.remaining()}
        yield context.side_effect(lambda: entry)
        if release is None:
            yield context.start_timer(10 if role == "child" else 1)
        else:
            yield context.wait_condition(release, key="child-cleanup-finish")
        finished = {"role": role, "stage": "finished", "runtime": "python",
                    "context": cancellation.to_dict(), "remaining": cancellation.remaining()}
        yield context.side_effect(lambda: finished)


def child_queue(runtime):
    return os.environ.get("DURABLE_WORKFLOW_TASK_QUEUE") or f"polyglot-{runtime}"


def child_result(context, runtime, value, behavior, should_close):
    try:
        workflow_type = f"sample-app.child-matrix.{runtime}.child"
        options = {"task_queue": child_queue(runtime)}
        if behavior.startswith("close-"):
            policy = ParentClosePolicy(behavior.removeprefix("close-"))
            child_behavior = "cancel" if policy == ParentClosePolicy.REQUEST_CANCELLATION else "wait"
            selection = yield context.select({
                "child": context.start_child_workflow(workflow_type, [value, child_behavior],
                                                      parent_close_policy=policy, **options),
                "close": context.wait_condition(should_close, key="parent-finish"),
            })
            if selection.key != "close" or selection.failure is not None:
                raise RuntimeError("The original parent-close signal must win the selection.")
            return {"parent_runtime": "python", "closed_with_open_child": True}
        if behavior == "cancel":
            options.update(cancellation_policy=CancellationPolicy.WAIT_CANCELLATION_COMPLETED,
                           parent_close_policy=ParentClosePolicy.REQUEST_CANCELLATION)
        elif behavior in ("try_cancel", "abandon"):
            options.update(cancellation_policy=CancellationPolicy(behavior), parent_close_policy=ParentClosePolicy.ABANDON)
        result = yield context.start_child_workflow(workflow_type, [value, behavior], **options)
        return {"parent_runtime": "python", "child_result": result}
    except WorkflowCancelled as cancelled:
        yield from cleanup(context, cancelled, "parent")
        return {"cleanup": "finished"}
    except ChildWorkflowFailed as failure:
        return {"parent_runtime": "python", "child_failure": {
            "type": "ChildWorkflowFailed", "message": str(failure),
            "child_type": failure.child_workflow_type,
        }}


@workflow.defn(name="sample-app.child-matrix.python.child")
class PythonChildWorkflow:
    def __init__(self):
        self.finished = False

    @workflow.signal("child-finish")
    def finish(self):
        self.finished = True

    def run(self, context, value, behavior="complete"):
        if behavior == "fail":
            raise ValueError(f"child-probe-failure: {value}")
        if behavior in ("wait", "cancel", "try_cancel", "abandon"):
            try:
                yield context.wait_condition(lambda: self.finished, key="child-finish")
            except WorkflowCancelled as cancelled:
                release = (lambda: self.finished) if behavior == "try_cancel" else None
                yield from cleanup(context, cancelled, "child", release)
        elif behavior != "complete":
            raise ValueError("Unknown child behavior.")
        return {"value": value, "runtime": "python"}


class ParentCloseSignal:
    finished = False

    @workflow.signal("parent-finish")
    def finish(self):
        self.finished = True


@workflow.defn(name="sample-app.child-matrix.python.parent-php")
class PythonParentPhpWorkflow(ParentCloseSignal):
    def run(self, context, value, behavior="complete"):
        return (yield from child_result(context, "php", value, behavior, lambda: self.finished))


@workflow.defn(name="sample-app.child-matrix.python.parent-python")
class PythonParentPythonWorkflow(ParentCloseSignal):
    def run(self, context, value, behavior="complete"):
        return (yield from child_result(context, "python", value, behavior, lambda: self.finished))


@workflow.defn(name="sample-app.child-matrix.python.parent-rust")
class PythonParentRustWorkflow(ParentCloseSignal):
    def run(self, context, value, behavior="complete"):
        return (yield from child_result(context, "rust", value, behavior, lambda: self.finished))


CHILD_WORKFLOWS = (PythonChildWorkflow, PythonParentPhpWorkflow,
                   PythonParentPythonWorkflow, PythonParentRustWorkflow)
